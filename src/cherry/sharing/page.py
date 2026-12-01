"""The page a classmate opens. It needs no software beyond a browser."""

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><title>CHERRY study room</title>
<style>
body{margin:0;background:#1b0b13;color:#fff4ec;font:15px "Segoe UI",sans-serif}
header{padding:12px 18px;display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px}
main{display:grid;gap:14px;padding:0 18px 24px;align-items:start;
grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr))}
img{max-width:100%;border-radius:10px;border:2px solid #4d2133;display:block;
user-select:none}
.stage{position:relative;display:inline-block;max-width:100%}
.stage img{cursor:crosshair;touch-action:none}
.stage svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.stage polyline{fill:none;stroke:#3dd6ff;stroke-width:3;vector-effect:non-scaling-stroke}
figure{margin:0}figcaption{color:#ffb3c4;margin-bottom:6px;font-size:13px}
#caption{white-space:pre-wrap;grid-column:1/-1}
#ghosts{color:#7dff6b}
input{background:#351221;color:#fff4ec;border:1px solid #7c1f3c;border-radius:6px;padding:4px 8px}
[hidden]{display:none!important}
.empty{color:#d3a9b6}</style></head><body>
<header><strong>CHERRY study room</strong>
<label>Your name <input id="name" maxlength="20" placeholder="Classmate"></label>
<span id="ghosts" hidden>Ghost hands on: move to point, drag to draw</span>
<span id="status">Connecting...</span></header>
<main>
<figure id="portal-box" hidden><figcaption>Live portal</figcaption>
<div class="stage" data-on="portal"><img id="portal" alt="The host's live portal"
draggable="false"><svg viewBox="0 0 1 1" preserveAspectRatio="none"><polyline/></svg></div>
</figure>
<figure id="screen-box" hidden><figcaption>Highlighted screen (tap to point)</figcaption>
<div class="stage" data-on="screen"><img id="screen" alt="The host's highlighted screen"
draggable="false"><svg viewBox="0 0 1 1" preserveAspectRatio="none"><polyline/></svg></div>
</figure>
<figure id="board-box" hidden><figcaption>Whiteboard</figcaption>
<img id="board" alt="The host's whiteboard"></figure>
<p class="empty" id="nothing">Nothing shared yet.</p>
<p id="caption"></p></main>
<script>
const base = location.pathname.replace(/\/$/, "");
const me = Math.random().toString(36).slice(2, 10).padEnd(8, "0");
const byId = (id) => document.getElementById(id);
let version = -1, portalVersion = -1, ghosts = false, lastMove = 0;
function post(route, body){
  return fetch(base + "/" + route, {method:"POST",
    headers:{"Content-Type":"application/json"}, body: JSON.stringify(body)}).catch(() => {});
}
function show(){
  byId("nothing").hidden = ["portal-box","screen-box","board-box"].some((id) => !byId(id).hidden);
}
async function poll(){
  try{
    const response = await fetch(base + "/state", {cache:"no-store"});
    if(!response.ok) throw new Error();
    const state = await response.json();
    byId("status").textContent = "Live";
    ghosts = state.ghosts; byId("ghosts").hidden = !ghosts;
    if(state.version !== version){
      version = state.version;
      for(const name of ["screen","board"]){
        byId(name + "-box").hidden = !state[name];
        if(state[name]) byId(name).src = "data:image/png;base64," + state[name];
      }
      byId("caption").textContent = state.caption || "";
    }
    if(state.portal_version !== portalVersion){
      const reply = await fetch(base + "/portal?after=" + portalVersion, {cache:"no-store"});
      const portal = await reply.json();
      portalVersion = portal.version;
      byId("portal-box").hidden = !portal.image;
      if(portal.image) byId("portal").src = "data:image/jpeg;base64," + portal.image;
    }
    show();
  }catch(error){ byId("status").textContent = "Room closed or unreachable"; }
  setTimeout(poll, 800);
}
for(const stage of document.querySelectorAll(".stage")){
  const image = stage.querySelector("img"), line = stage.querySelector("polyline");
  const on = stage.dataset.on;
  let stroke = null;
  const where = (event) => {
    const box = image.getBoundingClientRect();
    const clamp = (value) => Math.min(1, Math.max(0, value));
    return [clamp((event.clientX - box.left) / box.width),
            clamp((event.clientY - box.top) / box.height)];
  };
  image.addEventListener("pointerdown", (event) => {
    image.setPointerCapture(event.pointerId); stroke = [where(event)];
  });
  image.addEventListener("pointermove", (event) => {
    const [x, y] = where(event);
    if(stroke && ghosts){
      const [px, py] = stroke[stroke.length - 1];
      if(Math.hypot(x - px, y - py) > 0.006 && stroke.length < 200) stroke.push([x, y]);
      line.setAttribute("points", stroke.map((p) => p.join(",")).join(" "));
    }
    if(ghosts && Date.now() - lastMove > 100){
      lastMove = Date.now();
      post("pointer", {id: me, name: byId("name").value, on, x, y});
    }
  });
  image.addEventListener("pointerup", (event) => {
    const drawn = stroke; stroke = null;
    if(!drawn) return;
    if(ghosts && drawn.length > 2){
      post("stroke", {id: me, name: byId("name").value, on, points: drawn});
      setTimeout(() => line.setAttribute("points", ""), 4000);
    }else if(on === "screen"){
      const [x, y] = where(event); post("point", {x, y});
    }
  });
}
poll();
</script></body></html>"""
