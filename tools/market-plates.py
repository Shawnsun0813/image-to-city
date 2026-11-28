"""Assemble direct watercolor crops, Godot readbacks and locked camera comparisons."""
from pathlib import Path
import sys,json
from PIL import Image,ImageOps,ImageDraw,ImageFont
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"verification/market-bay"
REF=Image.open(ROOT/"harbor-five-views/03-fish-market.png").convert("RGB")
label=ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf",18)
def grid(images,titles,width,height,cols,path):
    sheet=Image.new("RGB",(cols*width,((len(images)+cols-1)//cols)*(height+32)),"#f4f0e6")
    draw=ImageDraw.Draw(sheet)
    for i,(im,title) in enumerate(zip(images,titles)):
        x,y=i%cols*width,i//cols*(height+32)
        shot=ImageOps.contain(im,(width,height),Image.Resampling.LANCZOS)
        sheet.paste(shot,(x+(width-shot.width)//2,y+(height-shot.height)//2))
        draw.text((x+9,y+height+2),title,font=label,fill="#263e40")
    sheet.save(path,quality=93)
fields=[("Beam and pegs",(0,0,516,287)),("Fish counter",(0,691,523,1001)),("Treads and bollard",(505,660,848,881)),("Working boat",(721,508,1171,779)),("Shoal and water",(1148,770,1536,1024)),("Mountain ridges",(670,42,1202,215))]
grid([REF.crop(rc) for _,rc in fields],[k for k,_ in fields],410,265,3,OUT/"reference-details.jpg")
if len(sys.argv)>1:
    p=OUT/sys.argv[1]
    eye=Image.open(p/"MarketEye.png").convert("RGB")
    view=Image.open(p/"Overview.png").convert("RGB")
    gray=ImageOps.grayscale(eye)
    gray.save(p/"values.png")
    grid([REF,eye],["Watercolor: 03-fish-market","Godot: 1.60 m"],760,507,2,p/"reference-eye.jpg")
    for key,img in [("MarketEye",eye),("Overview",view)]:
        grid([Image.open(OUT/"baseline"/(key+".png")),img],["Baseline","Current"],830,553,2,p/(key+"-comparison.jpg"))
    if (p/"walk.json").is_file():
        walk=json.loads((p/"walk.json").read_text())
        assert 2.0<walk["travel_m"]<8 and len(walk["frames"])==75
        frames=[0,12,24,36,48,60,66,70,74]
        grid([Image.open(p/("frame_%03d.jpg"%i)) for i in frames],["%04d   %.2f s"%(i,i/15) for i in frames],360,240,3,p/"movement.jpg")


    # Reference rectangles were marked on the 1536 × 1024 painting; game rectangles
    # refer to the 1080 × 720 viewport. No grading is applied to either crop.
    from PIL import ImageStat
    photo_rects=[
        ("Under-eave timber",(229,260,287,350),"eye",(351,284,377,362)),
        ("Sunlit lime wall",(617,298,643,349),"eye",(547,299,567,324)),
        ("Shallow water",(1290,908,1400,947),"overview",(477,675,516,695)),
        ("Deep water",(1304,628,1400,671),"eye",(959,349,1058,371)),
        ("Distant ridge",(642,86,752,120),"overview",(34,65,87,93))]
    rows=[]
    plate=Image.new("RGB",(940,5*99+39),"#f5f1e8")
    draw=ImageDraw.Draw(plate)
    draw.text((198,5),"Watercolor crop  /  median sRGB",font=label,fill="#253e40")
    draw.text((566,5),"Godot crop  /  median sRGB",font=label,fill="#253e40")
    for i,(name,rc,source,gc) in enumerate(photo_rects):
        ref=REF.crop(rc);game=(eye if source=="eye" else view).crop(gc)
        y=39+i*99;draw.text((9,y+28),name,font=label,fill="#253e40")
        record={"surface":name,"reference":"03-fish-market.png","reference_xyxy":rc,"game":source,"game_xyxy":gc}
        for col,im,tag in [(191,ref,"reference"),(558,game,"game")]:
            icon=ImageOps.contain(im,(225,86),Image.Resampling.LANCZOS)
            plate.paste(icon,(col,y+(86-icon.height)//2))
            rgb=tuple(ImageStat.Stat(im).median)
            draw.rectangle((col+229,y+7,col+282,y+52),fill=rgb)
            draw.text((col+225,y+54),"#%02x%02x%02x"%rgb,font=label,fill="#253e40")
            record[tag+"_median_srgb"]=rgb
        rows.append(record)
    plate.save(p/"five-materials.jpg",quality=95)
    (p/"sample-regions.json").write_text(json.dumps(rows,indent=2))
    pairs=[("Fish and wicker",(51,748,486,963),(0,341,342,546)),("Joinery",(118,5,461,249),(91,10,452,276)),("Tidal steps and tie",(494,649,898,895),(507,438,833,680)),("Moored boat",(750,555,1158,778),(672,421,927,569))]
    for name,rc,gc in pairs:
        grid([REF.crop(rc),eye.crop(gc)],[name+" | watercolor",name+" | Godot"],560,320,2,p/(name.split()[0].lower()+"-pair.jpg"))

    for file,tag in [("Overview.png","overview"),("MarketEye.png","eye")]:
        im=Image.open(p/file).convert("RGB")
        d=ImageDraw.Draw(im)
        for item in rows:
            if item["game"]==tag:
                rc=item["game_xyxy"]
                d.rectangle(rc,outline="#e14938",width=3)
                d.text((rc[0],rc[1]-18),item["surface"],fill="#822c24",font=label)
        im.save(p/(tag+"-sample-map.jpg"),quality=90)
    if (p/"frame_060.jpg").is_file():
        side=Image.open(p/"frame_060.jpg")
        grid([REF.crop((51,748,486,963)),eye.crop((0,340,345,546)),side.crop((96,312,446,423))],["Watercolor","Locked eye","Return view | frame 60"],440,265,3,p/"fish-veto.jpg")
