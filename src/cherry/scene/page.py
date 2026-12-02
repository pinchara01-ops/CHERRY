"""The 3D viewer page. It draws with the bundled three.js; nothing comes from the internet."""

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CHERRY 3D</title>
<style>
:root{--page:#fff9f5;--ink:#2a111d;--muted:#7a5563;--accent:#dc3f68;--soft:#ffe3ea}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:14px system-ui,"Segoe UI",sans-serif;
height:100vh;display:grid;grid-template-rows:auto 1fr;overflow:hidden}
header{display:flex;gap:12px;align-items:center;padding:10px 16px;
border-bottom:2px solid var(--accent)}
h1{font-size:18px;margin:0;flex:1}
button{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:7px 14px;
font:600 13px system-ui;cursor:pointer}
button:hover{background:#a82346}
main{position:relative;display:grid;grid-template-columns:1fr 260px;min-height:0}
#view{position:relative;min-height:0;cursor:grab;touch-action:none}
#view.drag{cursor:grabbing}
#view canvas{display:block;width:100%;height:100%}
#tags{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.tag{position:absolute;transform:translate(-50%,-100%);background:#fff;
border:1px solid var(--accent);border-radius:6px;padding:2px 7px;
font-size:12px;font-weight:600;white-space:nowrap}
aside{border-left:1px solid var(--soft);padding:12px 14px;overflow:auto;background:#fff}
aside h2{font-size:13px;margin:0 0 8px;color:var(--muted);font-weight:600}
aside li{list-style:none;margin:0 0 10px;padding:0}
aside ul{padding:0;margin:0}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:7px}
.detail{color:var(--muted);font-size:12px;margin-left:17px}
#hint{position:absolute;left:12px;bottom:10px;color:var(--muted);font-size:12px}
@media(max-width:700px){main{grid-template-columns:1fr}aside{display:none}}
</style></head><body>
<header><h1 id="title">CHERRY 3D</h1>
<button id="spin">Pause rotation</button><button id="reset">Reset view</button></header>
<main><div id="view"><div id="tags"></div>
<div id="hint">Drag to turn · scroll to zoom</div></div>
<aside><h2>In this scene</h2><ul id="legend"></ul></aside></main>
<script src="three.min.js"></script>
<script>
const byId = (id) => document.getElementById(id);
const view = byId("view"), tags = byId("tags");
const renderer = new THREE.WebGLRenderer({antialias:true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setClearColor(0xfff9f5);
view.prepend(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 400);
scene.add(new THREE.AmbientLight(0xffffff, 0.75));
const sun = new THREE.DirectionalLight(0xffffff, 0.9); sun.position.set(6, 12, 8); scene.add(sun);
const grid = new THREE.GridHelper(40, 40, 0xdc3f68, 0xf0cfd8); grid.position.y = -0.001;
scene.add(grid);
let meshes = [], labels = [], world = new THREE.Group(), version = -1;
scene.add(world);
let yaw = 0.7, pitch = 0.45, distance = 12, target = new THREE.Vector3(), turning = true;
let initial = {yaw, pitch, distance};

function geometryFor(shape){
  switch(shape){
    case "sphere": return new THREE.SphereGeometry(0.5, 32, 20);
    case "cylinder": return new THREE.CylinderGeometry(0.5, 0.5, 1, 32);
    case "cone": return new THREE.ConeGeometry(0.5, 1, 32);
    case "torus": return new THREE.TorusGeometry(0.4, 0.12, 16, 48);
    case "plane": return new THREE.PlaneGeometry(1, 1);
    default: return new THREE.BoxGeometry(1, 1, 1);
  }
}
function clear(){
  for(const child of [...world.children]){
    world.remove(child);
    if(child.geometry) child.geometry.dispose();
    if(child.material) child.material.dispose();
  }
  tags.replaceChildren(); byId("legend").replaceChildren();
  meshes = []; labels = [];
}
function build(data){
  clear();
  byId("title").textContent = data.title;
  document.title = data.title + " · CHERRY 3D";
  const bounds = new THREE.Box3(), byName = {};
  for(const solid of data.solids){
    const mesh = new THREE.Mesh(geometryFor(solid.shape),
      new THREE.MeshStandardMaterial({color: solid.colour, roughness: 0.5, metalness: 0.1,
        side: THREE.DoubleSide}));
    mesh.scale.set(...solid.size);
    mesh.position.set(...solid.position);
    if(solid.shape === "plane") mesh.rotation.x = -Math.PI / 2;
    if(solid.shape === "torus") mesh.rotation.x = Math.PI / 2;  // rings lie flat
    mesh.userData.spin = solid.spin;
    world.add(mesh); meshes.push(mesh); byName[solid.id] = mesh;
    bounds.expandByObject(mesh);
    if(solid.label){
      const tag = document.createElement("div");
      tag.className = "tag"; tag.textContent = solid.label; tags.append(tag);
      labels.push({tag, mesh, lift: Math.max(solid.size[1], solid.size[0]) / 2 + 0.15});
    }
    const item = document.createElement("li");
    const dot = document.createElement("span");
    dot.className = "dot"; dot.style.background = solid.colour;
    const name = document.createElement("strong");
    name.textContent = solid.label || solid.shape;
    item.append(dot, name);
    if(solid.detail){
      const detail = document.createElement("div");
      detail.className = "detail"; detail.textContent = solid.detail; item.append(detail);
    }
    byId("legend").append(item);
  }
  for(const edge of data.edges){
    const a = byName[edge.source], b = byName[edge.target];
    if(!a || !b) continue;
    const line = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([a.position, b.position]),
      new THREE.LineBasicMaterial({color: 0x2a111d}));
    world.add(line);
  }
  const centre = bounds.getCenter(new THREE.Vector3());
  const radius = Math.max(1.5, bounds.getSize(new THREE.Vector3()).length() / 2);
  target.copy(centre);
  distance = radius * 2.6; initial = {yaw, pitch, distance};
}
function place(){
  const x = Math.cos(pitch) * Math.sin(yaw), y = Math.sin(pitch);
  const z = Math.cos(pitch) * Math.cos(yaw);
  camera.position.set(target.x + x * distance, target.y + y * distance, target.z + z * distance);
  camera.lookAt(target);
}
function resize(){
  const w = view.clientWidth, h = view.clientHeight;
  renderer.setSize(w, h, false); camera.aspect = w / Math.max(1, h);
  camera.updateProjectionMatrix();
}
addEventListener("resize", resize);
let last = performance.now(), dragging = null;
function frame(now){
  const dt = Math.min(0.05, (now - last) / 1000); last = now;
  if(turning && !dragging) yaw += dt * 0.35;
  for(const mesh of meshes) if(mesh.userData.spin) mesh.rotation.y += dt * 1.2;
  place(); renderer.render(scene, camera);
  const w = view.clientWidth, h = view.clientHeight, point = new THREE.Vector3();
  for(const {tag, mesh, lift} of labels){
    point.copy(mesh.position); point.y += lift; point.project(camera);
    const visible = point.z < 1;
    tag.style.display = visible ? "block" : "none";
    tag.style.left = ((point.x + 1) / 2 * w) + "px";
    tag.style.top = ((1 - point.y) / 2 * h) + "px";
  }
  requestAnimationFrame(frame);
}
view.addEventListener("pointerdown", (e) => { dragging = {x: e.clientX, y: e.clientY};
  view.classList.add("drag"); view.setPointerCapture(e.pointerId); });
view.addEventListener("pointermove", (e) => {
  if(!dragging) return;
  yaw -= (e.clientX - dragging.x) * 0.008;
  pitch = Math.max(-1.45, Math.min(1.45, pitch + (e.clientY - dragging.y) * 0.008));
  dragging = {x: e.clientX, y: e.clientY};
});
const stop = () => { dragging = null; view.classList.remove("drag"); };
view.addEventListener("pointerup", stop); view.addEventListener("pointercancel", stop);
view.addEventListener("wheel", (e) => { e.preventDefault();
  distance = Math.max(1.5, Math.min(120, distance * (1 + Math.sign(e.deltaY) * 0.1))); },
  {passive: false});
byId("spin").onclick = () => { turning = !turning;
  byId("spin").textContent = turning ? "Pause rotation" : "Resume rotation"; };
byId("reset").onclick = () => { ({yaw, pitch, distance} = initial); };
async function poll(){
  try{
    const reply = await fetch("scene.json", {cache: "no-store"});
    if(reply.ok){
      const data = await reply.json();
      if(data.version !== version){ version = data.version; build(data); }
    }
  }catch(error){ byId("title").textContent = "CHERRY is not reachable"; }
  setTimeout(poll, 2000);
}
resize(); poll(); requestAnimationFrame(frame);
</script></body></html>"""
