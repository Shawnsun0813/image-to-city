"""Review desk: one object, four views (painting overlay · top plan · section · Godot capture).

Usage (project root):  python tools/review_desk.py
Writes reports/review/index.html (self-contained data, opens from disk).
"""
import hashlib, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "reports", "review")


def load(rel, default=None):
    p = os.path.join(ROOT, rel)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(ROOT, "config", "masterplan.json"), "rb") as f:
        source_sha = hashlib.sha256(f.read()).hexdigest()
    compiled = load("reports/masterplan/compiled.json", {})
    checks = load("reports/masterplan/checks.json", {})
    build = load("whitebox/build.json", {})
    walk = load("verification/whitebox/walk.json", {})
    capture = load("verification/whitebox/v1/capture.json", {})
    bench = load("verification/whitebox/bench-720p.json", {})
    reviews_dir = os.path.join(ROOT, "verification", "reviews")
    reviews = sorted(os.listdir(reviews_dir)) if os.path.isdir(reviews_dir) else []
    versions = [
        dict(label="总图源文件", sha=source_sha, note="config/masterplan.json"),
        dict(label="编译总图", sha=compiled.get("source_sha256", ""), note="reports/masterplan/compiled.json"),
        dict(label="Godot 场景", sha=build.get("masterplan_sha256", ""), note="whitebox/City.scn"),
        dict(label="实走测试", sha=walk.get("masterplan_sha256", ""), note="verification/whitebox/walk.json"),
        dict(label="截图", sha=capture.get("masterplan_sha256", ""), note="verification/whitebox/v1/"),
    ]
    with open(os.path.join(ROOT, "config", "art_direction.json"), "rb") as f:
        art_sha = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(ROOT, "tools", "whitebox.gd"), "rb") as f:
        gen_sha = hashlib.sha256(f.read()).hexdigest()
    art_versions = [
        dict(label="生成器代码", sha=gen_sha, note="tools/whitebox.gd（当前）", ref="gen"),
        dict(label="场景生成器", sha=build.get("generator_sha256", ""), note="whitebox/build.json", ref="gen"),
        dict(label="截图生成器", sha=capture.get("scene_generator_sha256", ""), note="capture.json", ref="gen"),
        dict(label="美术方向", sha=art_sha, note="config/art_direction.json"),
        dict(label="场景美术", sha=build.get("art_sha256", ""), note="whitebox/build.json"),
        dict(label="截图美术", sha=capture.get("scene_art_sha256", ""), note="verification/whitebox/v1/capture.json"),
    ]
    data = dict(plan=compiled, anchors=checks.get("camera", {}).get("anchors", []), versions=versions, source_sha=source_sha,
                art_versions=art_versions, art_sha=art_sha, gen_sha=gen_sha,
                walk=dict(ok=walk.get("ok"), distance=walk.get("distance"), problems=walk.get("problems", []), districts=walk.get("districts", [])),
                capture=capture, bench=bench.get("views", {}), reviews=reviews[-5:])
    html = TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False))
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    stale = [v["label"] for v in versions if v["sha"] != source_sha] + [v["label"] for v in art_versions if v["sha"] != (gen_sha if v.get("ref") == "gen" else art_sha)]
    sys.stdout.reconfigure(encoding="utf-8")
    print("review desk -> reports/review/index.html" + (f"  (版本不一致: {', '.join(stale)})" if stale else "  (所有产物与总图一致)"))


TEMPLATE = r"""<!doctype html><html lang="zh"><meta charset="utf-8"><title>审阅台 · 同一对象四种看法</title>
<style>
body{margin:0;font-family:'Microsoft YaHei',sans-serif;background:#f6f2ea;color:#2f2a26;font-size:13px}
header{display:flex;gap:10px;align-items:center;padding:8px 12px;background:#fffaf2;border-bottom:1px solid #ddd3c2;flex-wrap:wrap}
.chip{padding:3px 8px;border-radius:10px;font-size:12px}.ok{background:#dcefd9;color:#24572a}.bad{background:#f7d6d2;color:#8a1f12}
main{display:grid;grid-template-columns:1fr 1fr;grid-template-rows:calc(50vh - 30px) calc(50vh - 30px);gap:6px;padding:6px}
section{background:#fffdf8;border:1px solid #ddd3c2;position:relative;overflow:hidden;display:flex;flex-direction:column}
section h3{margin:0;padding:4px 8px;font-size:13px;background:#f0e9dc;display:flex;gap:8px;align-items:center}
.pane{flex:1;position:relative;overflow:hidden}
.stack{position:absolute;inset:0}.stack img,.stack svg{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
button,select{font:inherit;padding:1px 6px}
#info{position:absolute;right:6px;top:30px;background:rgba(255,253,248,.92);border:1px solid #ddd3c2;padding:6px 8px;max-width:46%;font-size:12px;z-index:5}
.cmd{font-family:Consolas,monospace;background:#2f2a26;color:#f6f2ea;padding:4px 6px;display:block;margin-top:4px;white-space:pre-wrap;word-break:break-all}
#shot img{width:100%;height:100%;object-fit:contain;background:#e8e2d6}
.sel{stroke:#e53935 !important;stroke-width:3 !important}
</style>
<header>
 <b>审阅台</b> 选对象：<select id="pick"></select>
 <span>版本：</span><span id="vers"></span><span id="walk"></span>
</header>
<main>
<section><h3>① 原画 ↔ 同机位渲染
  <select id="cam"><option value="painting">拟合机位</option><option value="painting_legacy">旧机位</option></select>
  渲染透明度 <input id="fade" type="range" min="0" max="100" value="0"> <label><input id="ov" type="checkbox" checked>总图叠线</label></h3>
 <div class="pane"><div class="stack"><img id="paint" src="../../harbor-five-views/01-harbor.png"><img id="render" style="opacity:0"><svg id="psvg" viewBox="0 0 1536 1024" preserveAspectRatio="xMidYMid meet"></svg></div></div></section>
<section><h3>② 全城俯视 <span style="font-weight:normal">点选对象；按住拖动 = 放一台新机位（起点眼睛 → 终点看向）</span></h3>
 <div class="pane"><svg id="tsvg" style="width:100%;height:100%"></svg><div id="info"></div></div></section>
<section><h3>③ 剖面 <button data-s="S1">S1 山坡—站台—市场—水面</button><button data-s="S2">S2 街口—石桥—对岸</button><span id="secname"></span></h3>
 <div class="pane"><svg id="ssvg" style="width:100%;height:100%"></svg></div></section>
<section><h3>④ Godot 实拍 <span id="shotname" style="font-weight:normal"></span></h3><div class="pane" id="shot"><img id="shotimg"></div></section>
</main>
<script>
const D=__DATA__; const P=D.plan; const W=1536,H=1024;
const nodes={}; P.nodes.forEach(n=>nodes[n.id]=n);
// ---------- terrain sampling (same rules as tools/masterplan.py) ----------
function inside(p,poly){let x=p[0],z=p[1],hit=false;for(let i=0,j=poly.length-1;i<poly.length;j=i++){const[xi,zi]=poly[i],[xj,zj]=poly[j];if((zi>z)!=(zj>z)&&x<(xj-xi)*(z-zi)/(zj-zi+1e-12)+xi)hit=!hit}return hit}
function waterLevel(z){const w=P.water,u=w.upstream;if(!u||z>=0)return w.level;return w.level+(u.level-w.level)*Math.min(1,z/u.z)}
function ground(x,z){let hit=null;for(const t of P.terrain)if(inside([x,z],t.polygon))hit=t;if(!hit)return[waterLevel(z),null];
 if(hit.kind=='flat')return[hit.y,hit];const a=hit.from.at,b=hit.to.at,ab=[b[0]-a[0],b[1]-a[1]];let t=((x-a[0])*ab[0]+(z-a[1])*ab[1])/(ab[0]**2+ab[1]**2);t=Math.max(0,Math.min(1,t));return[hit.from.y+(hit.to.y-hit.from.y)*t,hit]}
// ---------- objects ----------
const objs=[];
P.landmarks.forEach(l=>objs.push({id:l.id,type:'地标',title:l.title,lm:l}));
P.edges.forEach(e=>objs.push({id:e.id,type:'路段 '+e.kind,title:e.id,edge:e}));
P.districts.forEach(d=>objs.push({id:'district.'+d.id,type:'城区',title:d.id+' '+d.title,district:d}));
const pick=document.getElementById('pick');
objs.forEach((o,i)=>{const op=document.createElement('option');op.value=i;op.textContent=`${o.type} · ${o.title}`;pick.appendChild(op)});
// ---------- versions ----------
document.getElementById('vers').innerHTML=D.versions.map(v=>`<span class="chip ${v.sha==D.source_sha?'ok':'bad'}" title="${v.note} ${v.sha.slice(0,12)}">${v.label} ${v.sha?v.sha.slice(0,6):'无'}${v.sha==D.source_sha?'':' ≠ 总图'}</span>`).join(' ')+' │ '+D.art_versions.map(v=>{const ref=v.ref=='gen'?D.gen_sha:D.art_sha;return `<span class="chip ${v.sha==ref?'ok':'bad'}" title="${v.note}">${v.label} ${v.sha?v.sha.slice(0,6):'无'}${v.sha==ref?'':' ≠ 当前'}</span>`}).join(' ');
document.getElementById('walk').innerHTML=D.walk.ok==null?'':`<span class="chip ${D.walk.ok?'ok':'bad'}">实走 ${D.walk.ok?'通过':'有问题'} ${Math.round(D.walk.distance||0)} m · ${D.walk.districts.join('')}</span>`+
 (Object.keys(D.bench).length?` <span class="chip ok">720p ${Object.values(D.bench).map(b=>b.avg_fps).join('/')} fps</span>`:'')+(D.reviews.length?` <span class="chip ok" title="${D.reviews.join('\n')}">评审 ${D.reviews.length} 份</span>`:'');
// ---------- camera projection ----------
function camOf(v){const e=v.eye,t=v.target;let d=[t[0]-e[0],t[1]-e[1],t[2]-e[2]];const L=Math.hypot(...d);d=d.map(x=>x/L);
 const pitch=-Math.asin(d[1]),yaw=Math.atan2(d[0],-d[2]);const fw=[Math.sin(yaw)*Math.cos(pitch),-Math.sin(pitch),-Math.cos(yaw)*Math.cos(pitch)];
 const r=[Math.cos(yaw),0,Math.sin(yaw)];const u=[r[1]*fw[2]-r[2]*fw[1],r[2]*fw[0]-r[0]*fw[2],r[0]*fw[1]-r[1]*fw[0]];return{e,fw,r,u,t:Math.tan(v.fov*Math.PI/360)}}
function proj(c,p){const d=[p[0]-c.e[0],p[1]-c.e[1],p[2]-c.e[2]];const z=d[0]*c.fw[0]+d[1]*c.fw[1]+d[2]*c.fw[2];if(z<0.1)return null;
 return[(0.5+(d[0]*c.r[0]+d[1]*c.r[1]+d[2]*c.r[2])/z/(2*1.5*c.t))*W,(0.5-(d[0]*c.u[0]+d[1]*c.u[1]+d[2]*c.u[2])/z/(2*c.t))*H]}
const svgNS='http://www.w3.org/2000/svg';
function el(tag,attrs,parent){const e=document.createElementNS(svgNS,tag);for(const k in attrs)e.setAttribute(k,attrs[k]);parent&&parent.appendChild(e);return e}
function footprintOf(o){if(o.lm&&o.lm.footprint)return o.lm.footprint;if(o.lm&&o.lm.kind=='cylinder'){const r=o.lm.radius;return[[o.lm.at[0]-r,o.lm.at[1]-r],[o.lm.at[0]+r,o.lm.at[1]-r],[o.lm.at[0]+r,o.lm.at[1]+r],[o.lm.at[0]-r,o.lm.at[1]+r]]}return null}
function pathOf(o){if(o.edge){return[nodes[o.edge.from].at,...(o.edge.via||[]),nodes[o.edge.to].at]}
 if(o.lm&&o.lm.kind=='bridge')return[nodes[o.lm.from].at,nodes[o.lm.to].at];if(o.lm&&o.lm.path)return o.lm.path;return null}
let current=0;
function drawPainting(){const svg=document.getElementById('psvg');svg.innerHTML='';if(!document.getElementById('ov').checked)return;
 const key=document.getElementById('cam').value;const c=camOf(P.views[key]);
 const line=(pts,attrs)=>{const q=pts.map(p=>proj(c,p));if(q.some(x=>!x))return;el('polyline',Object.assign({points:q.map(x=>x.join(',')).join(' '),fill:'none'},attrs),svg)};
 P.districts.forEach(d=>{const pts=d.polygon.concat([d.polygon[0]]).map(p=>[p[0],ground(p[0]*0.995+0.005*d.polygon[0][0],p[1])[0],p[1]]);line(pts,{stroke:'#ffd400','stroke-width':2})});
 P.edges.forEach(e=>{const pts=[nodes[e.from].at,...(e.via||[]),nodes[e.to].at].map(p=>[p[0],ground(p[0],p[1])[0]+0.05,p[1]]);
   pts[0][1]=nodes[e.from].y;pts[pts.length-1][1]=nodes[e.to].y;line(pts,{stroke:e.kind=='stair'?'#c0392b':'#6b5d4f','stroke-width':1.5})});
 objs.forEach((o,i)=>{const fp=footprintOf(o);if(!fp)return;const h=o.lm.size?o.lm.size[1]:o.lm.height;const b=o.lm.base;
   const sel=i==current;const st={stroke:sel?'#e53935':'#00e5ff','stroke-width':sel?3:1.3};
   line(fp.concat([fp[0]]).map(p=>[p[0],b,p[1]]),st);line(fp.concat([fp[0]]).map(p=>[p[0],b+h,p[1]]),st);fp.forEach(p=>line([[p[0],b,p[1]],[p[0],b+h,p[1]]],st))});
 const o=objs[current];const pth=pathOf(o);if(pth&&!footprintOf(o)){line(pth.map(p=>[p[0],ground(p[0],p[1])[0]+0.1,p[1]]).map((p,i,a)=>{if(o.edge){if(i==0)p[1]=nodes[o.edge.from].y;if(i==a.length-1)p[1]=nodes[o.edge.to].y}return p}),{stroke:'#e53935','stroke-width':4})}
 D.anchors.forEach(a=>{el('circle',{cx:a.pixel[0],cy:a.pixel[1],r:6,fill:a.fit?'#ff1744':'#ff9100',stroke:'#fff'},svg)});
 document.getElementById('render').src=`../../verification/whitebox/v1/${key}.png`;}
document.getElementById('cam').onchange=drawPainting;document.getElementById('ov').onchange=drawPainting;
document.getElementById('fade').oninput=e=>document.getElementById('render').style.opacity=e.target.value/100;
// ---------- top plan ----------
const T={x0:-110,x1:90,z0:-130,z1:80};const tsvg=document.getElementById('tsvg');tsvg.setAttribute('viewBox',`${T.x0} ${T.z0} ${T.x1-T.x0} ${T.z1-T.z0}`);
function colorFor(t,y){if(!t.walkable)return t.district=='BG'?`hsl(${110-y},22%,${52+y*0.5}%)`:'#9fb08a';const k=Math.min(1,Math.max(0,(y+1)/20));return `hsl(${40-k*20},${45+k*20}%,${88-k*40}%)`}
function drawTop(){tsvg.innerHTML='';el('rect',{x:T.x0,y:T.z0,width:T.x1-T.x0,height:T.z1-T.z0,fill:'#8fbccb'},tsvg);
 P.terrain.forEach(t=>{const c=t.polygon.reduce((a,p)=>[a[0]+p[0]/t.polygon.length,a[1]+p[1]/t.polygon.length],[0,0]);
  el('polygon',{points:t.polygon.map(p=>p.join(',')).join(' '),fill:colorFor(t,ground(c[0],c[1])[0]),stroke:'#8a7a66','stroke-width':0.2},tsvg)});
 P.lots.forEach(l=>el('polygon',{points:l.footprint.map(p=>p.join(',')).join(' '),fill:'#f7f3ea',stroke:'#6f6458','stroke-width':0.15},tsvg));
 objs.forEach((o,i)=>{const sel=i==current;const fp=footprintOf(o);const pth=pathOf(o);
  if(fp){const g=el('polygon',{points:fp.map(p=>p.join(',')).join(' '),fill:o.lm.kind=='cylinder'?'#d64b3b':'#e9dcc3',stroke:sel?'#e53935':'#3b2f27','stroke-width':sel?1.2:0.4,style:'cursor:pointer'},tsvg);g.onclick=()=>select(i)}
  else if(pth){const k=o.edge?o.edge.kind:'bridge';const g=el('polyline',{points:pth.map(p=>p.join(',')).join(' '),fill:'none',stroke:sel?'#e53935':(k=='stair'?'#c0392b':k=='bridge'?'#7a4a1f':'#6b5d4f'),'stroke-width':sel?2:(k=='bridge'?1.6:0.9),'stroke-dasharray':k=='stair'?'1,0.6':'',style:'cursor:pointer'},tsvg);g.onclick=()=>select(i)}
  else if(o.district&&sel){el('polygon',{points:o.district.polygon.map(p=>p.join(',')).join(' '),fill:'none',stroke:'#e53935','stroke-width':1.2},tsvg)}});
 P.districts.forEach(d=>{const c=d.polygon.reduce((a,p)=>[a[0]+p[0]/d.polygon.length,a[1]+p[1]/d.polygon.length],[0,0]);const t=el('text',{x:c[0],y:c[1],'font-size':5,'text-anchor':'middle',fill:'#2f2a26','font-weight':'bold',style:'cursor:pointer'},tsvg);t.textContent=d.id;t.onclick=()=>select(objs.findIndex(o=>o.id=='district.'+d.id))});
 ['painting','painting_legacy'].forEach(k=>{const v=P.views[k];el('line',{x1:v.eye[0],y1:v.eye[2],x2:v.target[0],y2:v.target[2],stroke:k=='painting'?'#7b2d8b':'#b48ac0','stroke-width':0.8,'marker-end':''},tsvg)});
 if(proposal){el('line',{x1:proposal.e[0],y1:proposal.e[1],x2:proposal.t[0],y2:proposal.t[1],stroke:'#1f5fbf','stroke-width':1},tsvg);el('circle',{cx:proposal.e[0],cy:proposal.e[1],r:1.2,fill:'#1f5fbf'},tsvg)}}
// drag = propose camera (Atlas-style camera as input)
let proposal=null,dragStart=null;
function svgPt(ev){const pt=tsvg.createSVGPoint();pt.x=ev.clientX;pt.y=ev.clientY;const q=pt.matrixTransform(tsvg.getScreenCTM().inverse());return[q.x,q.y]}
tsvg.addEventListener('mousedown',ev=>{dragStart=svgPt(ev)});
tsvg.addEventListener('mouseup',ev=>{const end=svgPt(ev);if(dragStart&&Math.hypot(end[0]-dragStart[0],end[1]-dragStart[1])>3){
  proposal={e:dragStart,t:end};const ey=ground(dragStart[0],dragStart[1])[0]+1.6,ty=ground(end[0],end[1])[0]+1.5;
  const cmd=`.\\.local\\godot\\Godot_v4.5.1-stable_win64.exe --path . --resolution 1536x1024 res://whitebox.tscn -- --shot=${[dragStart[0],ey,dragStart[1],end[0],ty,end[1]].map(v=>v.toFixed(1)).join(',')},62 --out=reports/review/shots/new.png`;
  document.getElementById('info').innerHTML=`<b>新机位（行人眼高）</b><br>眼睛 (${dragStart.map(v=>v.toFixed(1))}) → 看向 (${end.map(v=>v.toFixed(1))})<br>在项目根目录运行后，截图在 reports/review/shots/new.png：<code class="cmd">${cmd}</code>`;drawTop()}dragStart=null});
// ---------- section ----------
let secOverride=null;
function sectionLine(o){if(secOverride){const s=P.sections.find(x=>x.id==secOverride);const src=s?s:null;return src?{a:src.breaks.length?null:null,name:s.title,path:null}:null}
 const pth=pathOf(o);if(pth)return{path:pth,pad:6,name:o.title};const fp=footprintOf(o);
 if(fp){const c=o.lm.at;const len=Math.hypot(fp[1][0]-fp[0][0],fp[1][1]-fp[0][1]);const dir=[(fp[1][0]-fp[0][0])/len,(fp[1][1]-fp[0][1])/len];
  return{path:[[c[0]-dir[1]*25,c[1]+dir[0]*25],[c[0]+dir[1]*25,c[1]-dir[0]*25]],pad:0,name:o.title+'（横穿）'}}
 if(o.district){const c=o.district.polygon.reduce((a,p)=>[a[0]+p[0]/o.district.polygon.length,a[1]+p[1]/o.district.polygon.length],[0,0]);return{path:[[c[0],c[1]-40],[c[0],c[1]+40]],pad:0,name:o.title+'（南北向）'}}}
const SECTIONS={S1:[[-50,-72],[-50,46]],S2:[[-26,0],[26,0]]};
function drawSection(){const ssvg=document.getElementById('ssvg');ssvg.innerHTML='';const o=objs[current];
 let path,name;if(secOverride){path=SECTIONS[secOverride];name=secOverride}else{const s=sectionLine(o);path=s.path;name=s.name;
  if(s.pad){const a=path[0],b=path[path.length-1];const L=Math.hypot(b[0]-a[0],b[1]-a[1]);const u=[(b[0]-a[0])/L,(b[1]-a[1])/L];path=[[a[0]-u[0]*s.pad,a[1]-u[1]*s.pad],...path,[b[0]+u[0]*s.pad,b[1]+u[1]*s.pad]]}}
 document.getElementById('secname').textContent=' '+name;
 const samples=[];let acc=0;for(let i=0;i<path.length-1;i++){const a=path[i],b=path[i+1];const L=Math.hypot(b[0]-a[0],b[1]-a[1]);const n=Math.max(2,Math.ceil(L/0.25));
  for(let k=0;k<n;k++){const t=k/n;const p=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];const g=ground(p[0],p[1]);samples.push({s:acc+L*t,p,y:g[0],z:g[1]})}acc+=L}
 const ys=samples.map(s=>s.y);const FS=Math.max(0.5,acc/90);const ymin=Math.min(-5,...ys)-1,ymax=Math.max(...ys,6)+8;const sx=acc;
 ssvg.setAttribute('viewBox',`-1 ${-ymax} ${sx+2} ${ymax-ymin}`);ssvg.setAttribute('preserveAspectRatio','xMidYMid meet');
 const wl=P.water.level;el('rect',{x:-1,y:-wl,width:sx+2,height:wl-ymin,fill:'#8fbccb'},ssvg);
 let d=`M0 ${-ymin*-1}`;d='M0 '+(-ymin)+' '+samples.map(s=>`L${s.s.toFixed(2)} ${(-(s.z?s.y:ymin)).toFixed(2)}`).join(' ')+` L${sx} ${-ymin} Z`;
 el('path',{d,fill:'#d8c3a0',stroke:'#5b4630','stroke-width':0.15},ssvg);
 // landmarks cut by the line
 P.landmarks.forEach(l=>{if(!l.footprint)return;const hits=samples.filter(s=>inside(s.p,l.footprint));if(!hits.length)return;
  el('rect',{x:hits[0].s,y:-(l.base+l.size[1]),width:hits[hits.length-1].s-hits[0].s,height:l.size[1],fill:'#efe3c9',stroke:'#3b2f27','stroke-width':0.15},ssvg);
  const t=el('text',{x:(hits[0].s+hits[hits.length-1].s)/2,y:-(l.base+l.size[1])-0.6,'font-size':FS*1.2,'text-anchor':'middle'},ssvg);t.textContent=l.title});
 P.lots.forEach(l=>{const hits=samples.filter(s=>inside(s.p,l.footprint));if(!hits.length)return;el('rect',{x:hits[0].s,y:-(l.base+l.size[1]),width:hits[hits.length-1].s-hits[0].s,height:l.size[1],fill:'#f7f3ea',stroke:'#8a7d6e','stroke-width':0.1},ssvg)});
 // network nodes near the line
 P.nodes.forEach(n=>{let best=null;samples.forEach(s=>{const dd=Math.hypot(s.p[0]-n.at[0],s.p[1]-n.at[1]);if(dd<2.5&&(!best||dd<best.d))best={d:dd,s:s.s}});
  if(best){el('circle',{cx:best.s,cy:-n.y,r:0.35,fill:n.structure?'#c0392b':'#222'},ssvg);const t=el('text',{x:best.s,y:-n.y+FS*1.6,'font-size':FS,'text-anchor':'middle'},ssvg);t.textContent=`${n.id} ${n.y>=0?'+':''}${n.y}`}});
 // bridge deck if the line follows a bridge
 P.landmarks.filter(l=>l.kind=='bridge').forEach(l=>{const ids=[l.from].concat(l.crown?[l.crown]:[]).concat([l.to]);const pts=ids.map(id=>{let best=null;samples.forEach(s=>{const dd=Math.hypot(s.p[0]-nodes[id].at[0],s.p[1]-nodes[id].at[1]);if(dd<1.5&&(!best||dd<best.d))best={d:dd,s:s.s}});return best?[best.s,nodes[id].y]:null});
  if(pts.some(p=>!p))return;el('polyline',{points:pts.map(p=>`${p[0]},${-p[1]}`).join(' '),fill:'none',stroke:'#7a4a1f','stroke-width':0.5},ssvg);
  const t=el('text',{x:pts[Math.floor(pts.length/2)][0],y:-l.deck_top-1.4,'font-size':FS*1.1,'text-anchor':'middle'},ssvg);t.textContent=`${l.title} 桥顶 +${l.deck_top} 净空 ${l.clearance} m`});
 // stair flights along the line
 P.edges.filter(e=>e.flight).forEach(e=>{const f=e.flight;const near=q=>{let best=null;samples.forEach(s=>{const dd=Math.hypot(s.p[0]-q[0],s.p[1]-q[2]);if(dd<2.5&&(!best||dd<best.d))best={d:dd,s:s.s}});return best};
  const a=near(f.lower),b=near(f.upper);if(a&&b)el('line',{x1:a.s,y1:-f.lower[1],x2:b.s,y2:-f.upper[1],stroke:'#c0392b','stroke-width':0.35,'stroke-dasharray':'0.5,0.3'},ssvg)});}
document.querySelectorAll('[data-s]').forEach(b=>b.onclick=()=>{secOverride=b.dataset.s;drawSection()});
// ---------- Godot capture ----------
function drawShot(){const o=objs[current];const shots=(D.capture.shots||[]);let s=null;
 if(o.lm)s=shots.find(x=>x.object_id==o.lm.id);
 if(!s){let dist=o.district?o.district.id:null;if(!dist&&o.edge)dist=nodes[o.edge.from].district||nodes[o.edge.to].district;if(dist)s=shots.find(x=>x.district==dist)}
 if(!s)s=shots.find(x=>x.view=='painting');const img=document.getElementById('shotimg');
 if(s){img.src='../../verification/whitebox/v1/'+s.file;document.getElementById('shotname').textContent=`${s.file} · 眼睛 (${s.eye.map(v=>v.toFixed(1))})${s.from_node?' 站在 '+s.from_node:''} · 场景版本 ${(D.capture.masterplan_sha256||'').slice(0,6)}`}}
// ---------- selection ----------
function select(i){current=i;secOverride=null;pick.value=i;const o=objs[i];
 const lines=[`<b>${o.title}</b> <span style="color:#777">${o.type}</span>`];
 if(o.lm){lines.push(`来源：${o.lm.provenance}`);if(o.lm.base!=null)lines.push(`底标高 ${o.lm.base}`);if(o.lm.kind=='bridge')lines.push(`桥头 ${Object.entries(o.lm.abutments).map(([k,v])=>k+' '+v).join(' / ')}，桥顶 +${o.lm.deck_top}，跨 ${o.lm.span} m，净空 ${o.lm.clearance} m`)}
 if(o.edge){const e=o.edge;lines.push(`${e.from} (${nodes[e.from].y}) → ${e.to} (${nodes[e.to].y})`,`长 ${e.length} m，坡度 ${(e.grade*100).toFixed(0)}%（上限 ${(e.limit*100).toFixed(0)}%），宽 ${e.width} m，来源 ${e.provenance}`);if(e.flight)lines.push(`梯段 ${e.flight.run} m，${e.steps} 级`)}
 if(o.district){lines.push(`来源：${o.district.provenance}；房屋 ${P.lots.filter(l=>l.district==o.district.id).length} 栋`)}
 const conf=(P.conflicts_with_current||[]).find(c=>o.id.endsWith(c.subject)||c.subject==o.id||('district.'+c.subject)==o.id);if(conf)lines.push(`<span style="color:#8a1f12">与旧场景差异：${conf.current} → ${conf.plan}</span>`);
 document.getElementById('info').innerHTML=lines.join('<br>');drawPainting();drawTop();drawSection();drawShot()}
pick.onchange=()=>select(+pick.value);
select(objs.findIndex(o=>o.id=='bridge.stone'));
</script></html>"""

if __name__ == "__main__":
    main()
