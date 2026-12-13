"use strict";
let csrf = "", role = "", pending = null, nextId = null;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "—").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const kv = (rows) => rows.map(([k, v, cls]) => `<div><div class="k">${esc(k)}</div><div class="v ${cls || ""}">${esc(v)}</div></div>`).join("");

async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF": csrf }, body: JSON.stringify(body) };
  const r = await fetch(path, { credentials: "same-origin", ...opt });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.error || r.status), { status: r.status });
  return d;
}

function show(logged) {
  $("login").hidden = logged; $("app").hidden = !logged;
  document.querySelectorAll("[data-a], #propose").forEach((b) => (b.hidden = role === "viewer"));   // 見るだけの権限には操作を出さない
}

async function me() {
  try { const d = await api("/api/me"); csrf = d.csrf; role = d.role; $("me").textContent = `${d.who}（${d.role}）`; show(true); refresh(); }
  catch { show(false); }
}

function ageCls(s) { return s == null ? "bad" : s < 30 ? "ok" : s < 120 ? "warn" : "bad"; }

async function refresh() {
  try {
    const d = await api("/api/status");
    const w = d.world, f = w.fresh || {}, s = d.system, l = d.live, c = d.cost, ctl = d.control;
    $("world").innerHTML = kv([["期", w.season], ["段階", w.phase], ["期の経過", `${w.season_h} / ${w.season_plan_h} 時間`], ["年", w.year],
      ["人口", w.pop], ["国", w.nations], ["富士の出生", w.births_fuji], ["自然の出生", w.births_natural],
      ["状態の新しさ", f.state_age_s == null ? "—" : `${f.state_age_s} 秒前`, ageCls(f.state_age_s)], ["一時停止", ctl.paused ? "停止中" : "動いている", ctl.paused ? "warn" : "ok"]]);
    $("sys").innerHTML = kv([["本体", l ? `CPU ${l.cpu}% / ${l.rss_mb} MB` : "見つからない", l ? "ok" : "bad"], ["負荷", s.load.join(" / ")],
      ["メモリの空き", `${s.mem_avail_mb} / ${s.mem_total_mb} MB`], ["ディスクの空き", `${s.disk_free_gb} GB`, s.disk_free_gb < 5 ? "bad" : s.disk_free_gb < 15 ? "warn" : "ok"],
      ["データ", `${d.data_mb ?? "—"} MB`], ["手動保存", `${ctl.save_done}/${ctl.save_req}`], ["手動の控え", ctl.backup_file || "—"], ["ひまり", d.himari_proc ? "動いている" : "見つからない", d.himari_proc ? "ok" : "warn"]]);
    $("cost").innerHTML = kv([["月", c.month], ["使った額", c.spent_yen == null ? "—" : `${Number(c.spent_yen).toFixed(2)} 円`], ["上限", `${c.cap_yen} 円（${c.stop_at_yen} 円で定型へ）`],
      ["接続", c.mode], ["記録", c.broken ? "壊れている（有料停止）" : "正常", c.broken ? "bad" : "ok"]]);
    $("errs").textContent = `${d.errors.count} 件\n` + d.errors.last.join("\n");
    $("alerts").textContent = (d.alerts || []).map((r) => `${new Date(r.t * 1000).toLocaleString("ja-JP")} ${r.msg}`).join("\n") || "なし";
    const n = d.next_season; nextId = n && n.status === "提案中" ? n.id : null;
    $("next").textContent = n ? `${n.status}: ${JSON.stringify(n.settings)}（提案 ${n.by}${n.decided_by ? "・判断 " + n.decided_by : ""}）` : "提案なし";
    $("approve").hidden = $("reject").hidden = role !== "producer" || !nextId;
    if (role !== "viewer") {
      const a = await api("/api/audit");
      $("audit").textContent = a.map((r) => `${new Date(r.t * 1000).toLocaleString("ja-JP")} ${r.who} ${r.what} ${r.action || ""}`).join("\n");
    }
  } catch (e) { if (e.status === 401) show(false); }
}

async function ask(action, args) {
  try { const d = await api("/api/action", { action, args }); pending = d.confirm; $("cSum").textContent = d.summary; $("confirm").hidden = false; }
  catch (e) { $("actMsg").textContent = `できない: ${e.message}`; }
}

$("loginBtn").onclick = async () => {
  try { const d = await api("/api/login", { token: $("token").value }); $("token").value = ""; csrf = d.csrf; role = d.role; $("me").textContent = `${d.who}（${d.role}）`; $("loginErr").textContent = ""; show(true); refresh(); }
  catch (e) { $("loginErr").textContent = e.message; }
};
document.querySelectorAll("[data-a]").forEach((b) => (b.onclick = () => ask(b.dataset.a, {})));
$("propose").onclick = () => { const st = {}; if ($("nTitle").value.trim()) st.title = $("nTitle").value; if ($("nNote").value.trim()) st.note = $("nNote").value; ask("propose_next", { settings: st }); };
$("approve").onclick = () => ask("approve_next", { id: nextId });
$("reject").onclick = () => ask("reject_next", { id: nextId });
$("cNo").onclick = () => { pending = null; $("confirm").hidden = true; };
$("cYes").onclick = async () => {
  $("confirm").hidden = true;
  try { const d = await api("/api/confirm", { confirm: pending }); $("actMsg").textContent = `実行した: ${d.action} ${JSON.stringify(d.result)}`; }
  catch (e) { $("actMsg").textContent = `失敗: ${e.message}`; }
  pending = null; refresh();
};
$("logout").onclick = async () => { await api("/api/logout", {}).catch(() => {}); show(false); };
me();
setInterval(() => { if (!$("app").hidden) refresh(); }, 15000);
