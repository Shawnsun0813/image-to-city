"""Create registration plates from the original painting and Godot projections."""
import json
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "verification/waterfront"
SIZE = (1080,720)
TARGET = {
    "roof":[(226,613),(590,579),(697,632),(257,689),(226,613)],
    "station":[(502,405),(965,402)],
    "tower":[(670,269)],
    "bridge":[(998,475),(1093,432),(1206,467)],
    "light":[(1453,448)],
    "shore":[(328,1024),(511,873),(646,825),(802,724),(914,642),(1030,573),(1055,532)],
    "peaks":[(251,38),(362,26),(433,46),(506,17),(579,0),(654,23),(729,0),(799,11),(884,0),(972,34),(1062,10),(1159,47),(1248,27),(1393,92),(1535,115)]
}
PALETTE = dict(roof='#ff794e',station='#ffce53',tower='#ffce53',bridge='#1ce1dc',light='#fa82ba',shore='#b3ee44',peaks='#ad9dff')
def source(): return Image.open(ROOT/'harbor-five-views/01-harbor.png').convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
def paint(im,data,ref=False):
    d=ImageDraw.Draw(im)
    for key,pts in data.items():
        col=PALETTE[key]
        xy=[(round(x*1080),round(y*720)) for x,y in pts if abs(x)<6 and abs(y)<6]
        if key=='peaks' and not ref:
            buckets={}
            for x,y in xy:
                idx=x//24
                if -1<=idx<=45 and (idx not in buckets or y<buckets[idx][1]): buckets[idx]=(x,y)
            xy=[buckets[k] for k in sorted(buckets)]
        if len(xy)>1: d.line(xy,fill=col,width=3)
        for x,y in xy: d.ellipse((x-3,y-3,x+3,y+3),fill=col,outline='#182028')
    return im
def save_row(images,names,path):
    frame=Image.new('RGB',(1080*len(images),760),'#f6f2e8'); d=ImageDraw.Draw(frame)
    font=ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf',22)
    for i,(im,name) in enumerate(zip(images,names)):
        frame.paste(im.resize(SIZE,Image.Resampling.LANCZOS),(1080*i,40));d.text((1080*i+16,4),name,font=font,fill='#213434')
    frame.save(path)
def run(stage):
    target={k:[(x/1536,y/1024) for x,y in v] for k,v in TARGET.items()}
    ref=source()
    base=OUT/stage
    snap=Image.open(base/'Overview.png').convert('RGB')
    data=json.loads((base/'projection.json').read_text())
    annotated=paint(ref.copy(),target,True)
    annotated.save(OUT/'source-landmarks.png')
    review=paint(snap.copy(),data)
    save_row([annotated,review],['Watercolor | measured landmarks','Godot | mesh positions'],base/'landmarks.jpg')
    # The registration uses identical image bounds. Solid lines are goal, white dots are actual anchors.
    blend=Image.blend(ref,snap,.52)
    paint(blend,target,True)
    d=ImageDraw.Draw(blend)
    for key in ('tower','bridge','light','station','roof'):
        for i,(x,y) in enumerate(data[key]):
            xy=(int(1080*x),int(720*y))
            if i<len(target[key]):
                tx,ty=target[key][i];d.line([(1080*tx,720*ty),xy],fill='white',width=1)
            d.ellipse((xy[0]-4,xy[1]-4,xy[0]+4,xy[1]+4),fill='white',outline='black')
    blend.save(base/'overlay.jpg')
def details(stage):
    local=OUT/stage
    sets=[('eaves','03-fish-market.png',(0,0,726,486),'Eaves',(270,0,810,360),'Timber post and lintel'),
          ('tide','01-harbor.png',(493,789,695,924),'Tide',(461,232,1067,637),'Wet quay courses and footing')]
    for tag,ref,rc,frame,gc,label in sets:
        src=Image.open(ROOT/'harbor-five-views'/ref).convert('RGB').crop(rc)
        game=Image.open(local/(frame+'.png')).convert('RGB').crop(gc)
        save_row([src,game],[label+' | watercolor crop',label+' | Godot crop'],local/(tag+'-pair.jpg'))
    (local/'crop-scale.json').write_text(json.dumps(sets,indent=2))
if __name__=='__main__':
    run(sys.argv[1])
    if (OUT/sys.argv[1]/'Eaves.png').exists(): details(sys.argv[1])
