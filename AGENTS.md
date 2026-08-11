# Edge Harvester contributor guide

## Mission

Build a research system for prediction-market hypotheses that rejects weak or
leaky strategies before they reach any execution environment.

## Non-negotiable safeguards

- Never add real-order placement, exchange credentials, or authenticated
  Robinhood/Kalshi/Polymarket calls without explicit human approval.
- Treat a positive backtest as a research observation, never a guaranteed
  return.
- Preserve chronological splits, label-availability purges, conservative fees,
  fill haircuts, and an untouched blind test.
- Any change to a locked protocol must use a new protocol file and a fresh blind
  holdout. Do not tune on a previously inspected blind period.
- Preserve the distinction between structural arithmetic, research signals,
  paper simulation, and demonstrated executable edge.

## Before committing

Run:

```bash
python3 -m unittest discover -s tests -v
```

Keep raw market downloads, SQLite state, diagnostics, and `research/runs/`
out of version control. Record research outcomes in `RESEARCH_STATUS.md` with
the dataset hash/configuration and whether the promotion gate passed.
