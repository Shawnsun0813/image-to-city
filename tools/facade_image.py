"""Single-wall facade: export an orthographic elevation template from the plan, generate a watercolor facade
for exactly that wall through OpenRouter, and register it for direct UV paste (WORKFLOW v1.4, stage 5).

Usage (project root):
  python tools/facade_image.py --lot lot.A.quay.c.L01 --face front --template-only
  python tools/facade_image.py --lot lot.A.quay.c.L01 --face front            # generates (≈ $0.06)
  python tools/facade_image.py --lot lot.A.loop.c.L00 --face front --reuse art/facades/<file>.png   # reuse, no API
Writes art/facades/<lot>_<face>.png and records it in config/facades.json (provenance 新增设计).
The template mirrors tools/whitebox.gd: door 1.0×2.1 m centred; two 0.8×0.9 m windows at 1.4–2.3 m when w > 4.6;
an upper window 1.2×0.9 m at h−1.6…h−0.7 when h > 4.6. Texture covers the wall rectangle 0…w × 0…h exactly.
"""
import argparse, json, os, sys, time
from PIL import Image, ImageDraw
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import concept_image as CI

ROOT = CI.ROOT
PX = 160  # pixels per metre in the template


def lot_by_id(lot_id):
    c = json.load(open(os.path.join(ROOT, "reports", "masterplan", "compiled.json"), encoding="utf-8"))
    for l in c["lots"]:
        if l["id"] == lot_id:
            return l
    raise SystemExit("unknown lot " + lot_id)


def openings(w, h):
    rows = [("door", -0.5, 0.0, 0.5, 2.1)]
    if w > 4.6:
        rows += [("window", -w / 2 + 0.7, 1.4, -w / 2 + 1.5, 2.3), ("window", w / 2 - 1.5, 1.4, w / 2 - 0.7, 2.3)]
    if h > 4.6:
        rows += [("window", -0.6, h - 1.6, 0.6, h - 0.7)]
    return rows


def template(lot, face, out):
    w, h, d = lot["size"]
    width = w if face in ("front", "back") else d
    W, H = round(width * PX), round(h * PX)
    im = Image.new("RGB", (W, H), "#f4f1ea")
    dr = ImageDraw.Draw(im)
    dr.rectangle([0, 0, W - 1, H - 1], outline="#222222", width=4)
    dr.line([0, round(H - 0.35 * PX), W, round(H - 0.35 * PX)], fill="#999999", width=2)  # wall-base course
    for x in range(0, W, 24):                                                               # eave line: dashed mark only
        dr.line([x, round(0.5 * PX), x + 12, round(0.5 * PX)], fill="#bbbbbb", width=2)      # (a filled band got copied)
    if face == "front":
        for kind, x0, y0, x1, y1 in openings(w, h):
            box = [round((x0 + w / 2) * PX), round((h - y1) * PX), round((x1 + w / 2) * PX), round((h - y0) * PX)]
            dr.rectangle(box, fill="#555555" if kind == "door" else "#8a8a8a", outline="#111111", width=3)
    im.save(out)
    return width, h, (W, H)


PROMPT = """生成一张可以直接贴到 3D 模型上的水彩民居正立面纹理。
图 1 是这面墙的正视模板：外框就是整面墙（{w:.2f} m 宽 × {h:.2f} m 高），深灰块是门洞，浅灰块是窗洞，底部细线是墙脚线，顶部虚线以上 0.5 m 是屋檐下的素墙。
画面必须填满整面墙，严格保留模板的长宽比、门窗的位置和大小、墙脚线和屋檐边线。
使用图 2–4 参考原画与设计稿里的暖灰白墙、深木门窗格、墙脚水渍与青苔、手绘水彩笔触。门做成旧木板门，窗做成木格窗；可以加门楣、小招牌、墙脚的木桶或竹筐的局部（贴墙、不伸出墙外）。
不要画天空、街道地面、前景树木、人物、透视侧墙或屋顶；不要强烈的方向性投影，只保留屋檐下柔和的暗部。正视、无透视。只输出这一张图。"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lot", required=True)
    ap.add_argument("--face", default="front", choices=["front", "back", "left", "right"])
    ap.add_argument("--template-only", action="store_true")
    ap.add_argument("--reuse", help="register an existing facade texture for this lot instead of generating")
    ap.add_argument("--model")
    ap.add_argument("--library", help="generate into the facade library instead of one lot: class name, e.g. A_single")
    ap.add_argument("--variant", type=int, default=0)
    ap.add_argument("--prompt-file", help="UTF-8 text file with the prompt (use {w} and {h} placeholders)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    lot = lot_by_id(a.lot)
    tag = a.lot.replace(".", "_") + "_" + a.face
    if a.library:
        tag = f"{a.library}_{a.face}_v{a.variant}"
    os.makedirs(os.path.join(ROOT, "art", "facades"), exist_ok=True)
    os.makedirs(os.path.join(ROOT, "verification", "concept", "facades"), exist_ok=True)
    tpl = os.path.join(ROOT, "verification", "concept", "facades", tag + "_template.png")
    width, h, (W, H) = template(lot, a.face, tpl)
    print(f"模板 {os.path.relpath(tpl, ROOT)}：{width:.2f} × {h:.2f} m → {W}×{H} px")
    reg_path = os.path.join(ROOT, "config", "facades.json")
    reg = json.load(open(reg_path, encoding="utf-8")) if os.path.exists(reg_path) else {"note": "单面墙正视立面直贴（WORKFLOW v1.4）。texture 覆盖整面墙 0…w × 0…h。", "facades": []}
    if not a.library:
        reg["facades"] = [f for f in reg["facades"] if not (f["lot"] == a.lot and f["face"] == a.face)]
    if a.template_only:
        return
    if a.reuse:
        entry = {"lot": a.lot, "face": a.face, "texture": "res://" + a.reuse.replace("\\", "/"), "provenance": "新增设计（复用）",
                 "reused_from": a.reuse, "api_calls": 0, "cost_usd": 0.0, "at": time.strftime("%Y-%m-%d %H:%M")}
    else:
        key = CI.api_key()
        if not key:
            raise SystemExit("缺少 OpenRouter key（.local/openrouter.key）")
        model = a.model or CI.pick_model(CI.image_models())
        pack = os.path.join(ROOT, "verification", "concept", "A_quay")
        refs = [(tpl, "图 1：这面墙的正视模板"),
                (os.path.join(pack, "02b_houses_walls_doors.png"), "图 2：原画里的民居墙、门、窗"),
                (os.path.join(pack, "02a_market_timber_stalls.png"), "图 3：原画里的木构与店面"),
                (os.path.join(pack, "04_target_google-gemini-nano-banana-2-1_0.png"), "图 4：本街口的设计稿（只借鉴墙面与门窗质感）")]
        prompt = open(a.prompt_file, encoding="utf-8").read() if a.prompt_file else PROMPT
        content = [{"type": "text", "text": prompt.format(w=width, h=h)}]
        for path, label in refs:
            content.append({"type": "text", "text": label})
            content.append({"type": "image_url", "image_url": {"url": CI.data_url(path)}})
        ar = "4:3" if width / h < 1.55 else "16:9"
        body = {"model": model, "messages": [{"role": "user", "content": content}], "modalities": ["image", "text"], "image_config": {"aspect_ratio": ar}}
        t0 = time.time()
        resp = CI.http("POST", "/chat/completions", body, key=key, timeout=600)
        msg = resp["choices"][0]["message"]
        urls = [im["image_url"]["url"] for im in msg.get("images", []) if im.get("image_url")]
        if not urls:
            raise SystemExit("模型没有返回图片：" + str(msg.get("content"))[:400])
        import base64, io
        raw = base64.b64decode(urls[0].split(",", 1)[1])
        gen = Image.open(io.BytesIO(raw)).convert("RGB")
        gen.save(os.path.join(ROOT, "verification", "concept", "facades", tag + "_raw.png"))
        # fit to the wall exactly: the template aspect is the truth
        fitted = gen.resize((W, H), Image.LANCZOS)
        out_rel = f"art/facades/{'library/' if a.library else ''}{tag}.png"
        os.makedirs(os.path.dirname(os.path.join(ROOT, out_rel)), exist_ok=True)
        fitted.save(os.path.join(ROOT, out_rel))
        usage = resp.get("usage", {})
        entry = {"lot": a.lot, "face": a.face, "texture": "res://" + out_rel, "provenance": "新增设计", "model": model,
                 "api_calls": 1, "cost_usd": usage.get("cost"), "seconds": round(time.time() - t0, 1), "raw_size": list(gen.size),
                 "template": os.path.relpath(tpl, ROOT).replace("\\", "/"), "at": time.strftime("%Y-%m-%d %H:%M")}
        print(f"已生成 {out_rel}（模型 {model}，{entry['seconds']} s，${entry['cost_usd']}，原始 {gen.size} → 贴图 {W}×{H}）")
    if a.library:
        lib = reg.setdefault("library", {})
        cls = lib.setdefault(f"{a.library}:{a.face}", {"aspect": round(width / h, 3), "template_m": [round(width, 2), round(h, 2)], "variants": []})
        cls["variants"] = [v for v in cls["variants"] if v.get("variant") != a.variant]
        entry.pop("lot", None)
        entry["variant"] = a.variant
        cls["variants"].append(entry)
        cls["variants"].sort(key=lambda v: v["variant"])
        json.dump(reg, open(reg_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"已登记到 library {a.library}:{a.face} v{a.variant}")
        return
    reg["facades"].append(entry)
    json.dump(reg, open(reg_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("已登记 config/facades.json")


if __name__ == "__main__":
    main()
