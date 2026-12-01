"""Training-view comparison sheet + render-vs-restyle metrics for an M2 bundle (painting-agnostic, $0).

  python tools/m2_skin/compare_sheet.py coldstart/<city> export/<city>/

Needs skin/render/*.png (Godot --glbview of skin/whitebox_skinned.glb with cameras.json) and, optionally,
skin/render_novel*/ for held-out cameras. Writes skin/m2_sheet.png and adds skin_report.json -> render_vs_restyle
(mean abs RGB diff and edge F1 per camera; showcase.py uses it to pick street views).
"""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
import sys, json, numpy as np
sys.path.insert(0,str(ROOT/"verification/tools"))
from restyle_probe import edge_f1
from PIL import Image, ImageDraw
city, b = sys.argv[1], sys.argv[2]; s=b+"skin/"
def L(p,H): im=Image.open(p).convert("RGB"); return im.resize((int(im.width*H/im.height),H))
cams=[c["name"] for c in json.load(open(b+"cameras.json"))["cameras"]]
rows=[]; metrics={}
for n in cams:
    r=Image.open(s+f"render/{n}.png").convert("RGB"); g=Image.open(s+f"restyle_{n}.png").convert("RGB").resize(r.size)
    metrics[n]={"diff":round(float(np.abs(np.asarray(r,float)-np.asarray(g,float)).mean()),1),"edge_f1":edge_f1(g,r)[0]}
    rows.append((n,[("clay",b+f"clay_view_{n}.png"),("restyle (bake input)",s+f"restyle_{n}.png"),(f"baked .glb render (diff {metrics[n]['diff']})",s+f"render/{n}.png")]))
import os
if os.path.exists(s+"cameras_novel.json"):
    for c in json.load(open(s+"cameras_novel.json"))["cameras"]:
        n=c["name"]; cells=[("plain whitebox.glb",s+f"render_novel_clay/{n}.png")] if os.path.exists(s+f"render_novel_clay/{n}.png") else []
        rows.append((n+" (not in bake)",cells+[("baked whitebox_skinned.glb",s+f"render_novel/{n}.png")]))
H=250; pad=6
tiles=[[ (lab,L(p,H)) for lab,p in cells] for _,cells in rows]
W=max(sum(im.width for _,im in t)+pad*len(t) for t in tiles)+150
sp=json.load(open(city+"/spec.json",encoding="utf-8")); orig=L(city+"/"+sp.get("painting",{}).get("file","painting.jpg"),H)
sheet=Image.new("RGB",(max(W,orig.width+160),(H+20)*(len(rows)+1)),"white"); d=ImageDraw.Draw(sheet)
d.text((4,4),"original painting",fill=(0,0,0)); sheet.paste(orig,(150,4)); y=H+24
for (name,_),t in zip(rows,tiles):
    d.text((4,y+H//2),name,fill=(0,0,0)); x=150
    for lab,im in t: sheet.paste(im,(x,y+14)); d.text((x+3,y),lab,fill=(0,0,0)); x+=im.width+pad
    y+=H+20
sheet.save(s+"m2_sheet.png")
rep=json.load(open(s+"skin_report.json")); rep["render_vs_restyle"]=metrics; json.dump(rep,open(s+"skin_report.json","w"),ensure_ascii=False,indent=1)
print(json.dumps(metrics))
