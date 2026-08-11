"""SQLite persistence for scans and the deliberately simple paper account."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


STARTING_CASH = 100.0
MAX_POSITION = 10.0
MAX_EXPOSURE = 25.0


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = threading.RLock()
        self._init()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    event_count INTEGER NOT NULL,
                    market_count INTEGER NOT NULL,
                    opportunity_count INTEGER NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS paper_positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    opportunity_id TEXT NOT NULL,
                    event_ticker TEXT NOT NULL,
                    title TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    stake REAL NOT NULL,
                    units REAL NOT NULL,
                    cost REAL NOT NULL,
                    projected_payout REAL,
                    projected_edge REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    payload TEXT NOT NULL
                );
            """)

    def save_scan(self, events: list[dict[str, Any]], opportunities: list[dict[str, Any]]) -> dict[str, Any]:
        created = now_iso()
        payload = json.dumps(opportunities, separators=(",", ":"))
        market_count = sum(len(event.get("markets") or []) for event in events)
        with self.lock, self.connect() as db:
            cur = db.execute(
                "INSERT INTO scans(created_at,event_count,market_count,opportunity_count,payload) VALUES(?,?,?,?,?)",
                (created, len(events), market_count, len(opportunities), payload),
            )
            scan_id = cur.lastrowid
        return {"id": scan_id, "created_at": created, "event_count": len(events), "market_count": market_count, "opportunity_count": len(opportunities)}

    def latest_scan(self) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM scans ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return None
        result = dict(row)
        result["opportunities"] = json.loads(result.pop("payload"))
        return result

    def portfolio(self) -> dict[str, Any]:
        with self.connect() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM paper_positions ORDER BY id DESC")]
        for row in rows:
            row["payload"] = json.loads(row["payload"])
        spent = sum(row["cost"] for row in rows if row["status"] == "open")
        projected = sum(row["projected_edge"] for row in rows if row["status"] == "open")
        return {
            "starting_cash": STARTING_CASH,
            "cash": round(STARTING_CASH - spent, 4),
            "exposure": round(spent, 4),
            "projected_edge": round(projected, 4),
            "projected_equity": round(STARTING_CASH + projected, 4),
            "max_position": MAX_POSITION,
            "max_exposure": MAX_EXPOSURE,
            "positions": rows,
        }

    def open_paper(self, opportunity: dict[str, Any], stake: float) -> dict[str, Any]:
        if opportunity.get("tier") != "executable" or opportunity.get("kind") != "no_basket":
            raise ValueError("Only executable structural baskets can be paper-traded in this build.")
        unit_cost = float(opportunity.get("all_in_cost") or 0)
        payout = float(opportunity.get("payout_floor") or 0)
        if unit_cost <= 0 or payout <= unit_cost:
            raise ValueError("Candidate has no positive fee-adjusted payout floor.")
        stake = round(float(stake), 2)
        if stake <= 0 or stake > MAX_POSITION:
            raise ValueError(f"Stake must be between $0.01 and ${MAX_POSITION:.2f}.")
        portfolio = self.portfolio()
        if portfolio["exposure"] + stake > MAX_EXPOSURE + 1e-9:
            raise ValueError(f"Paper exposure cap is ${MAX_EXPOSURE:.2f}.")
        if stake > portfolio["cash"] + 1e-9:
            raise ValueError("Not enough paper cash.")
        units = stake / unit_cost
        projected_payout = units * payout
        projected_edge = projected_payout - stake
        created = now_iso()
        with self.lock, self.connect() as db:
            cur = db.execute(
                """INSERT INTO paper_positions
                   (created_at,opportunity_id,event_ticker,title,kind,stake,units,cost,projected_payout,projected_edge,status,payload)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (created, opportunity["id"], opportunity["event_ticker"], opportunity["event_title"], opportunity["kind"], stake, units, stake, projected_payout, projected_edge, "open", json.dumps(opportunity)),
            )
            position_id = cur.lastrowid
        return {"id": position_id, "stake": stake, "units": units, "projected_payout": projected_payout, "projected_edge": projected_edge}

    def reset_paper(self) -> None:
        with self.lock, self.connect() as db:
            db.execute("DELETE FROM paper_positions")

