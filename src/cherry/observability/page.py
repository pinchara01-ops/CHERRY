"""The dashboard page: self-contained, no outside scripts."""

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CHERRY observability</title>
<style>
:root{--page:#0d0d0d;--surface:#1a1a19;--ink:#fff;--ink2:#c3c2b7;--muted:#898781;
--grid:#2c2c2a;--series:#3987e5;--critical:#d03b3b;--warning:#fab219;--good:#0ca30c}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);
font:14px system-ui,"Segoe UI",sans-serif;padding:20px}
header{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px}
h1{font-size:20px;margin:0}h2{font-size:14px;margin:0 0 2px;font-weight:600}
#status{color:var(--ink2)}
.tiles{display:grid;gap:12px;margin:16px 0;
grid-template-columns:repeat(auto-fit,minmax(170px,1fr))}
.card{background:var(--surface);border:1px solid var(--grid);border-radius:10px;padding:14px}
.label{color:var(--ink2);font-size:13px}.value{font-size:34px;font-weight:600;margin:4px 0}
.note{color:var(--muted);font-size:12px}
.charts{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr))}
svg{display:block;width:100%;height:150px;margin-top:8px}
svg text{fill:var(--muted);font-size:11px}
.cols{display:grid;gap:12px;margin-top:12px;grid-template-columns:minmax(0,3fr) minmax(0,1fr)}
@media(max-width:820px){.cols{grid-template-columns:1fr}}
.scroll{overflow:auto;max-height:420px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--grid);white-space:nowrap}
th{color:var(--muted);font-weight:500;position:sticky;top:0;background:var(--surface)}
td.num{text-align:right}
.mark{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}
ul{list-style:none;padding:0;margin:8px 0 0}li{padding:5px 0}
#tip{position:fixed;pointer-events:none;background:#000;border:1px solid var(--grid);
border-radius:6px;padding:6px 9px;font-size:12px;display:none;z-index:2}
</style></head><body>
<header><h1>CHERRY observability</h1><span id="status">Connecting...</span></header>
<section class="tiles">
<div class="card"><div class="label">Requests per minute</div><div class="value" id="rpm">-</div>
<div class="note" id="rpm-note"></div></div>
<div class="card"><div class="label">Failed requests, last hour</div>
<div class="value" id="errors">-</div><div class="note" id="errors-note"></div></div>
<div class="card"><div class="label">Error rate, last hour</div>
<div class="value" id="rate">-</div><div class="note" id="rate-note"></div></div>
<div class="card"><div class="label">Average latency</div>
<div class="value" id="average">-</div><div class="note" id="average-note"></div></div>
<div class="card"><div class="label">Typical latency (median)</div>
<div class="value" id="median">-</div><div class="note" id="median-note"></div></div>
<div class="card"><div class="label">Slow latency (95th percentile)</div>
<div class="value" id="p95">-</div><div class="note" id="p95-note"></div></div>
<div class="card"><div class="label">Active users and devices</div>
<div class="value" id="devices">-</div><div class="note">seen in the last 30 seconds</div></div>
</section>
<section class="charts">
<div class="card"><h2>Actions</h2><div class="note">per 10 seconds, last 5 minutes</div>
<svg id="c-actions" role="img" aria-label="Actions per 10 seconds"></svg></div>
<div class="card"><h2>Errors</h2><div class="note">per 10 seconds, last 5 minutes</div>
<svg id="c-errors" role="img" aria-label="Errors per 10 seconds"></svg></div>
<div class="card"><h2>Latency</h2><div class="note">last 30 timed actions</div>
<svg id="c-latency" role="img" aria-label="Latency of recent actions"></svg></div>
</section>
<section class="cols">
<div class="card"><h2>Live log</h2><div class="note">newest first; no request or reply text
is recorded</div><div class="scroll"><table><thead><tr><th>Time</th><th>Kind</th>
<th>Action</th><th>Outcome</th><th>Latency</th></tr></thead><tbody id="log"></tbody></table>
</div></div>
<div class="card"><h2>Connected now</h2><ul id="who"></ul></div>
</section>
<div id="tip"></div>
<script>
const byId = (id) => document.getElementById(id);
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], {hour12:false});
const duration = (ms) => ms == null ? "-" :
  ms < 1000 ? Math.round(ms) + " ms" : (ms / 1000).toFixed(1) + " s";
const NS = "http://www.w3.org/2000/svg";
function node(tag, attributes, text){
  const element = document.createElementNS(NS, tag);
  for(const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if(text !== undefined) element.textContent = text;
  return element;
}
const tip = byId("tip");
function bars(id, values, labels, colour, format, empty){
  const svg = byId(id), width = svg.clientWidth, height = 150;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.replaceChildren();
  const left = 44, bottom = 130, top = 8;
  const peak = Math.max(1, ...values);
  for(const share of [0, 0.5, 1]){
    const y = bottom - share * (bottom - top);
    svg.append(node("line", {x1:left, x2:width, y1:y, y2:y, stroke:"#2c2c2a"}));
    if(share !== 0.5 || peak > 1)
      svg.append(node("text", {x:left - 6, y:y + 4, "text-anchor":"end"},
        format(share * peak)));
  }
  if(!values.some((v) => v > 0)){
    svg.append(node("text", {x:(width + left) / 2, y:70, "text-anchor":"middle"}, empty));
  }
  const slot = (width - left) / Math.max(30, values.length);
  values.forEach((value, i) => {
    // newest at the right edge, next to "now"
    const place = Math.max(30, values.length) - values.length + i;
    const x = left + place * slot + 1, w = Math.max(2, slot - 2);
    if(value > 0){
      const h = Math.max(2, value / peak * (bottom - top)), r = Math.min(4, w / 2, h);
      svg.append(node("path", {fill:colour, d:`M${x},${bottom} v${-(h - r)} ` +
        `q0,${-r} ${r},${-r} h${w - 2 * r} q${r},0 ${r},${r} v${h - r} z`}));
    }
    const hit = node("rect", {x:x - 1, y:top, width:slot, height:bottom - top,
      fill:"transparent"});
    hit.addEventListener("pointermove", (event) => {
      tip.textContent = labels[i] + ": " + format(value);
      tip.style.display = "block";
      tip.style.left = Math.min(event.clientX + 12, innerWidth - 190) + "px";
      tip.style.top = (event.clientY + 14) + "px";
    });
    hit.addEventListener("pointerleave", () => { tip.style.display = "none"; });
    svg.append(hit);
  });
  svg.append(node("text", {x:width, y:145, "text-anchor":"end"}, "now"));
}
const COLOURS = {ok:"var(--good)", error:"var(--critical)", blocked:"var(--warning)"};
const WORDS = {ok:"✓ ok", error:"✕ error", blocked:"! blocked"};
function cell(row, text, className){
  const td = row.insertCell(); td.textContent = text;
  if(className) td.className = className; return td;
}
async function poll(){
  try{
    const response = await fetch("/data", {cache:"no-store"});
    if(!response.ok) throw new Error();
    const d = await response.json();
    byId("status").textContent = "Live · updated " + clock(d.now);
    byId("rpm").textContent = d.actions_last_minute;
    byId("rpm-note").textContent = d.requests_last_minute + " model request(s) in that minute";
    byId("errors").textContent = d.errors_last_hour;
    byId("errors-note").textContent = "of " + d.actions_last_hour + " action(s)";
    byId("rate").textContent = d.error_rate_hour + "%";
    byId("rate-note").textContent = d.error_rate_minute + "% in the last minute";
    byId("average").textContent = duration(d.latency_ms.average);
    byId("average-note").textContent = "model requests: " +
      duration(d.latency_ms.request_average);
    byId("median").textContent = duration(d.latency_ms.median);
    byId("median-note").textContent = "model requests: " +
      duration(d.latency_ms.request_median);
    byId("p95").textContent = duration(d.latency_ms.p95);
    byId("p95-note").textContent = "model requests: " + duration(d.latency_ms.request_p95);
    byId("devices").textContent = d.devices.length;
    const times = d.buckets.map(clock);
    const whole = (v) => String(Math.round(v * 10) / 10);
    bars("c-actions", d.actions, times, "var(--series)", whole, "No actions yet");
    bars("c-errors", d.errors, times, "var(--critical)", whole, "No errors");
    bars("c-latency", d.recent_latency.map((e) => e.milliseconds),
      d.recent_latency.map((e) => clock(e.at) + " " + e.name), "var(--series)", duration,
      "Nothing timed yet");
    const body = byId("log"); body.replaceChildren();
    for(const e of d.events){
      const row = body.insertRow();
      cell(row, clock(e.at)); cell(row, e.kind);
      cell(row, e.error ? e.name + " (" + e.error + ")" : e.name);
      const outcome = cell(row, "");
      const dot = document.createElement("span");
      dot.className = "mark"; dot.style.background = COLOURS[e.outcome];
      outcome.append(dot, WORDS[e.outcome]);
      cell(row, duration(e.milliseconds), "num");
    }
    const who = byId("who"); who.replaceChildren();
    for(const device of d.devices){
      const item = document.createElement("li");
      const dot = document.createElement("span");
      dot.className = "mark"; dot.style.background = "var(--good)";
      item.append(dot, device.name + " · " + device.role); who.append(item);
    }
  }catch(error){ byId("status").textContent = "CHERRY is not reachable"; }
  setTimeout(poll, 1000);
}
poll();
</script></body></html>"""
