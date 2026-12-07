"""Video QA: 8 evenly spaced keyframes per MP4 -> export/videos/video_qa_sheet.png, plus black-frame and
luminance-jump (flicker) scans with ffmpeg. Writes export/videos/video_qa.json.

  python tools/video/qa.py
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "export/videos"
VIDS = ["image_to_city_linkedin_16x9.mp4", "image_to_city_xiaohongshu_9x16.mp4"]
N = 10
# 1:1 close-ups of the street-walk shots in the 16:9 cut: (label, time s, crop box at full resolution)
CLOSEUPS = [("Gardanne walk 1:1", 13.0, (560, 200, 1360, 650)), ("Hodogaya walk 1:1", 34.5, (560, 200, 1360, 650))]


def probe(p: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate,nb_frames,pix_fmt,codec_name:format=duration,size",
                        "-of", "json", str(p)], capture_output=True, text=True)
    d = json.loads(r.stdout)
    s, f = d["streams"][0], d["format"]
    return {"width": s["width"], "height": s["height"], "fps": s["r_frame_rate"], "frames": int(s.get("nb_frames", 0)),
            "codec": s["codec_name"], "pix_fmt": s["pix_fmt"], "duration_s": round(float(f["duration"]), 3),
            "size_mb": round(int(f["size"]) / 1e6, 2)}


def frame_at(p: Path, t: float) -> Image.Image:
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(p), "-frames:v", "1", "-f", "image2pipe",
                        "-vcodec", "png", "-"], capture_output=True)
    from io import BytesIO
    return Image.open(BytesIO(r.stdout)).convert("RGB")


def scans(p: Path) -> dict:
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", str(p), "-vf", "blackdetect=d=0.03:pix_th=0.08,signalstats,"
                        "metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"], capture_output=True, text=True,
                       errors="replace")
    blacks = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr)
    y = [float(v) for v in re.findall(r"YAVG=([\d.]+)", r.stderr)]
    jumps = [abs(b - a) for a, b in zip(y, y[1:])]
    big = [(i + 1, round(j, 1)) for i, j in enumerate(jumps) if j > 12]
    return {"black_segments": blacks, "luma_min": round(min(y), 1), "luma_max": round(max(y), 1),
            "max_frame_luma_jump": round(max(jumps), 1), "jumps_over_12": big}


def main():
    font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 22)
    rows, report = [], {}
    for v in VIDS:
        p = OUT / v
        info = probe(p)
        info.update(scans(p))
        report[v] = info
        dur = info["duration_s"]
        ts = [(k + 0.5) * dur / N for k in range(N)]
        rows.append((v, info, [(t, frame_at(p, t)) for t in ts]))
    # sheet: one row per video, 8 tiles, tile height 360 (16:9) / 480 (9:16)
    tiles = []
    for v, info, fr in rows:
        th = 270 if info["width"] > info["height"] else 480
        tiles.append([(t, im.resize((round(im.width * th / im.height), th), Image.LANCZOS)) for t, im in fr])
    crops = [(lab, frame_at(OUT / VIDS[0], t).crop(box)) for lab, t, box in CLOSEUPS]
    W = max(sum(im.width + 10 for _, im in r) + 10 for r in tiles)
    H = sum(r[0][1].height + 70 for r in tiles) + 10 + 450 + 50
    sheet = Image.new("RGB", (W, H), (250, 248, 244))
    d = ImageDraw.Draw(sheet)
    y = 10
    for (v, info, _), r in zip(rows, tiles):
        d.text((10, y), f"{v}  {info['width']}x{info['height']}  {info['duration_s']} s  {info['size_mb']} MB  "
                        f"black={len(info['black_segments'])}  max luma jump={info['max_frame_luma_jump']}",
               font=font, fill=(40, 36, 32))
        x = 10
        for t, im in r:
            sheet.paste(im, (x, y + 34))
            d.text((x + 6, y + 38), f"{t:.1f}s", font=font, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
            x += im.width + 10
        y += r[0][1].height + 70
    x = 10
    for lab, im in crops:
        d.text((x, y), lab, font=font, fill=(40, 36, 32))
        sheet.paste(im, (x, y + 34))
        x += im.width + 20
    sheet.save(OUT / "video_qa_sheet.png")
    (OUT / "video_qa.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
