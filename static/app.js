const state = { opportunities: [], portfolio: null };
const $ = (id) => document.getElementById(id);
const money = (n) => `$${Number(n || 0).toFixed(2)}`;
const pct = (n) => `${(Number(n || 0) * 100).toFixed(2)}%`;
const escapeHtml = (s) => String(s ?? "").replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
  return body;
}

function toast(message, error = false) {
  const el = $("toast"); el.textContent = message; el.className = `toast show${error ? " error" : ""}`;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => el.className = "toast", 3500);
}

function kindLabel(item) {
  return item.kind === "no_basket" ? "NO BASKET" : item.kind === "yes_gap" ? "YES GAP" : "WIDE SPREAD";
}

function renderOpportunities() {
  const q = $("searchInput").value.trim().toLowerCase();
  const filter = $("filterSelect").value;
  const items = state.opportunities.filter(x => (filter === "all" || x.tier === filter) && (!q || `${x.event_title} ${x.event_ticker} ${x.category}`.toLowerCase().includes(q)));
  if (!items.length) {
    $("opportunities").innerHTML = `<div class="empty-state"><div class="radar"></div><h3>No matching signals</h3><p>Absence of an edge is a valid result.</p></div>`;
    return;
  }
  $("opportunities").innerHTML = items.map(item => {
    const edgeText = item.kind === "wide_spread" ? `${(item.gross_edge * 100).toFixed(1)}¢` : item.tier === "executable" ? money(item.net_edge) : money(item.net_edge);
    const edgeLabel = item.kind === "wide_spread" ? "DISPLAYED SPREAD" : item.tier === "executable" ? `NET / BASKET · ${pct(item.roi)} ROI` : "GAP · NOT GUARANTEED";
    return `<article class="opportunity" data-id="${escapeHtml(item.id)}" tabindex="0">
      <div><div class="op-title"><span class="tag ${item.tier}">${item.tier.toUpperCase()}</span><h3>${escapeHtml(item.event_title)}</h3></div>
      <div class="op-meta"><span>${kindLabel(item)}</span><span>${item.legs} LEG${item.legs === 1 ? "" : "S"}</span><span>${escapeHtml(item.category)}</span><span>${Number(item.volume).toLocaleString()} VOL/24H</span></div></div>
      <div class="edge ${item.tier === "research" ? "research-edge" : ""}"><strong>${edgeText}</strong><span>${edgeLabel}</span></div>
    </article>`;
  }).join("");
  document.querySelectorAll(".opportunity").forEach(el => {
    el.addEventListener("click", () => openDetail(el.dataset.id));
    el.addEventListener("keydown", e => { if (e.key === "Enter") openDetail(el.dataset.id); });
  });
}

function updateStats(scan) {
  if (!scan) return;
  $("eventsCount").textContent = Number(scan.event_count).toLocaleString();
  $("marketsCount").textContent = Number(scan.market_count).toLocaleString();
  $("executableCount").textContent = state.opportunities.filter(x => x.tier === "executable").length;
  $("researchCount").textContent = state.opportunities.filter(x => x.tier === "research").length;
  $("scanTime").textContent = new Date(scan.created_at).toLocaleString();
}

function openDetail(id) {
  const item = state.opportunities.find(x => x.id === id); if (!item) return;
  const canPaper = item.tier === "executable" && item.kind === "no_basket";
  $("dialogContent").innerHTML = `
    <p class="eyebrow">${item.tier.toUpperCase()} · ${kindLabel(item)}</p><h2 class="dialog-title">${escapeHtml(item.event_title)}</h2>
    <p class="dialog-copy">${escapeHtml(item.explanation)}</p>
    <div class="numbers"><div class="number"><span>QUOTED COST</span><b>${money(item.quoted_cost)}</b></div><div class="number"><span>EST. FEES</span><b>${money(item.estimated_fees)}</b></div><div class="number"><span>PAYOUT FLOOR</span><b>${item.payout_floor == null ? "Unproven" : money(item.payout_floor)}</b></div><div class="number"><span>NET EDGE</span><b>${money(item.net_edge)}</b></div></div>
    <p class="dialog-copy"><strong>Caveat:</strong> ${escapeHtml(item.caveat)}</p>
    <div class="legs">${item.markets.map(leg => `<div class="leg"><div><b>${escapeHtml(leg.side)} · ${escapeHtml(leg.label || leg.title)}</b><br><span>${escapeHtml(leg.ticker)}</span></div><div>${money(leg.price)} <span>+ ${money(leg.fee)} fee</span></div></div>`).join("")}</div>
    ${canPaper ? `<div class="paper-action"><input id="stakeInput" type="number" min="0.01" max="10" step="0.01" value="5" aria-label="Paper stake"><button id="paperButton" class="primary">OPEN PAPER BASKET</button></div>` : `<p class="dialog-copy"><br>This signal is research-only, so the paper engine will not treat it as proven expected value.</p>`}`;
  const dialog = $("detailDialog"); dialog.showModal();
  if (canPaper) $("paperButton").addEventListener("click", () => openPaper(item.id));
}

async function openPaper(id) {
  try {
    const stake = Number($("stakeInput").value);
    const body = await api("/api/paper/open", { method: "POST", body: JSON.stringify({ opportunity_id: id, stake }) });
    state.portfolio = body.portfolio; renderPortfolio(); $("detailDialog").close(); toast(`Paper basket opened with ${money(stake)}.`);
  } catch (e) { toast(e.message, true); }
}

function renderPortfolio() {
  const p = state.portfolio; if (!p) return;
  $("equity").textContent = money(p.projected_equity);
  $("projectedEdge").textContent = `+${money(p.projected_edge)} structural edge`;
  $("cash").textContent = money(p.cash); $("exposure").textContent = `${money(p.exposure)} / ${money(p.max_exposure)}`;
  $("exposureMeter").style.width = `${Math.min(100, p.exposure / p.max_exposure * 100)}%`;
  $("positions").innerHTML = p.positions.length ? p.positions.map(x => `<div class="position"><b>${escapeHtml(x.title)}</b><span>${money(x.stake)} STAKE · +${money(x.projected_edge)} PROJECTED</span></div>`).join("") : "<p>No paper positions yet.</p>";
}

async function scan() {
  const button = $("scanButton"); button.disabled = true; $("scanSub").textContent = "reading live feed…"; $("feedStatus").textContent = "SCANNING";
  try {
    const body = await api("/api/scan", { method: "POST", body: JSON.stringify({ pages: 2, limit: 200 }) });
    state.opportunities = body.opportunities; updateStats(body.scan); renderOpportunities();
    toast(`Scanned ${body.scan.market_count.toLocaleString()} markets. ${state.opportunities.filter(x => x.tier === "executable").length} fee-adjusted structural signals.`);
    $("feedStatus").textContent = "LIVE DATA";
  } catch (e) { toast(e.message, true); $("feedStatus").textContent = "FEED ERROR"; }
  finally { button.disabled = false; $("scanSub").textContent = "400 events max"; }
}

async function init() {
  $("scanButton").addEventListener("click", scan); $("searchInput").addEventListener("input", renderOpportunities); $("filterSelect").addEventListener("change", renderOpportunities);
  $("resetButton").addEventListener("click", async () => { if (!confirm("Reset all paper positions?")) return; state.portfolio = await api("/api/paper/reset", { method: "POST", body: "{}" }); renderPortfolio(); toast("Paper account reset."); });
  $("detailDialog").querySelector(".dialog-close").addEventListener("click", () => $("detailDialog").close());
  try {
    const [ops, portfolio] = await Promise.all([api("/api/opportunities"), api("/api/paper/portfolio")]);
    state.opportunities = ops.opportunities; state.portfolio = portfolio; updateStats(ops.scan); renderOpportunities(); renderPortfolio();
    if (!ops.scan) scan(); else $("feedStatus").textContent = "CACHED LIVE DATA";
  } catch (e) { toast(e.message, true); }
}
document.addEventListener("DOMContentLoaded", init);

