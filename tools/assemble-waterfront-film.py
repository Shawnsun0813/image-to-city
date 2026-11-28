"""Encode the recorded Godot frames and write reviewer contact sheets."""
import json
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

folder=Path(sys.argv[1]).resolve()
poses=json.loads((folder/"cameras.json").read_text(encoding="utf8"))
walk=json.loads((folder/"walk.json").read_text(encoding="utf8"))
files=sorted(folder.glob("frame_*.jpg"))
if len(poses)!=len(files) or not walk["complete"]: raise SystemExit("Incomplete physics route")
subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y","-framerate",str(walk["fps"]),"-i",str(folder/"frame_%04d.jpg"),"-c:v","libx264","-threads","2","-preset","veryfast","-crf","18","-pix_fmt","yuv420p","-movflags","+faststart",str(folder/"bridge-market-alley.mp4")],check=True)
font=ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf",16)
def plate(rows,name):
    sheet=Image.new("RGB",(1080,(len(rows)+2)//3*266),"#f5efe3")
    draw=ImageDraw.Draw(sheet)
    for i,j in enumerate(rows):
        p=poses[j]; x=i%3*360; y=i//3*266
        shot=Image.open(files[j]);shot.thumbnail((360,240));sheet.paste(shot,(x,y))
        draw.text((x+5,y+242),f'{j:04d}   {p["time_s"]:.2f}s   {p["segment"]}',font=font,fill="#18282c")
    sheet.save(folder/name,quality=92)
ids=[min(len(files)-1,round((len(files)-1)*j/11)) for j in range(12)]
plate(ids,"sequence.jpg")
for part in ["bridge","under eaves","corner","side alley"]:
    valid=[i for i,p in enumerate(poses) if p["segment"]==part]
    if valid: plate(valid[len(valid)//2:len(valid)//2+6],part.replace(" ","-")+"-continuous.jpg")
print(len(files),"frames,",len(files)/walk["fps"],"seconds")

