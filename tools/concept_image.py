"""Generate an off-painting design target image ("画外设计目标图") through OpenRouter.

Usage (project root):
  python tools/concept_image.py --pack verification/concept/A_quay            # generate
  python tools/concept_image.py --pack verification/concept/A_quay --dry-run  # show models + payload, send nothing
  python tools/concept_image.py --pack ... --model <openrouter model id> --n 2

Key: env OPENROUTER_API_KEY, or the first line of .local/openrouter.key (.local/ is git-ignored). The key is never printed.
Inputs (sent to OpenRouter): 01_painting.png, 02a–02e crops, 03_clay.png, 03_ids.png, 03_depth.png from the pack.
Outputs: 04_target_<model>_<i>.png, generation log in versions.json → generations[]. Results are 新增设计.
"""
import argparse, base64, io, json, os, re, sys, time
import urllib.request, urllib.error
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://openrouter.ai/api/v1"
INPUTS = [
    ("01_painting.png", "图 1：主水彩原画"),
    ("02a_market_timber_stalls.png", "图 2a：原画局部·市场木构摊位"),
    ("02b_houses_walls_doors.png", "图 2b：原画局部·民居墙门"),
    ("02c_willow_cherry_canopy.png", "图 2c：原画局部·柳树樱花树冠"),
    ("02d_quay_edge_steps_boats.png", "图 2d：原画局部·码头石阶与船"),
    ("02e_fish_market_eye_level.png", "图 2e：同城鱼市的人眼高度水彩"),
    ("03_clay.png", "图 3：A 码头街口行人机位灰模（目标机位）"),
    ("03_ids.png", "图 4：同机位对象分区（每色一个对象）"),
    ("03_depth.png", "图 4b：同机位深度（白近黑远，0–45 m）"),
]


def api_key():
    k = os.environ.get("OPENROUTER_API_KEY", "").strip()
    for name in ("openrouter.key", "openrouter.key.txt"):  # Notepad appends .txt
        p = os.path.join(ROOT, ".local", name)
        if not k and os.path.exists(p):
            with open(p, encoding="utf-8-sig") as f:
                k = f.readline().strip()
    return k


def http(method, path, body=None, key=None, timeout=300):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None)
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    req.add_header("X-Title", "watercolor-city concept")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"OpenRouter HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:800]}")


def image_models():
    data = http("GET", "/models?output_modalities=image")["data"]
    rows = []
    for m in data:
        arch = m.get("architecture", {})
        if "image" in arch.get("output_modalities", []) and "image" in arch.get("input_modalities", []):
            rows.append((m["id"], m.get("pricing", {})))
    return rows


def pick_model(rows):
    ids = [r[0] for r in rows]
    for exact in ("google/gemini-nano-banana-2.1", "openai/gpt-image-2.6-flare"):
        if exact in ids:
            return exact
    for pref in (r"google/gemini.*image", r"gemini", r"gpt-image", r"image"):
        hit = [i for i in ids if re.search(pref, i)]
        if hit:
            return sorted(hit)[-1]
    return ids[0] if ids else None


def data_url(path, max_w=1536):
    im = Image.open(path).convert("RGB")
    if im.width > max_w:
        im = im.resize((max_w, round(im.height * max_w / im.width)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def prompt_text(pack):
    md = open(os.path.join(pack, "prompt.md"), encoding="utf-8").read()
    zh = md.split("## 指令（中文，可直接粘贴）", 1)[1].split("##", 1)[0].strip()
    return zh + "\n\n输出要求：只输出一张图，横幅 3:2（1536×1024），与图 3 同一机位、同一视场；水彩画风，不要文字或标注。"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", required=True)
    ap.add_argument("--model")
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    pack = os.path.join(ROOT, a.pack) if not os.path.isabs(a.pack) else a.pack
    rows = image_models()
    model = a.model or pick_model(rows)
    print(f"可用的图像生成模型（同时支持图像输入）：{len(rows)} 个")
    for mid, pr in rows[:20]:
        print(f"  {mid}  {json.dumps(pr)[:120]}")
    print(f"选用：{model}")
    content = [{"type": "text", "text": prompt_text(pack)}]
    for fn, label in INPUTS:
        content.append({"type": "text", "text": label})
        content.append({"type": "image_url", "image_url": {"url": data_url(os.path.join(pack, fn))}})
    body = {"model": model, "messages": [{"role": "user", "content": content}],
            "modalities": ["image", "text"], "image_config": {"aspect_ratio": "3:2"}}
    size_kb = len(json.dumps(body)) // 1024
    print(f"请求体约 {size_kb} KB，{len(INPUTS)} 张输入图")
    if a.dry_run:
        print("dry-run：未发送任何数据")
        return
    key = api_key()
    if not key:
        raise SystemExit("没有找到 OpenRouter key：请设置环境变量 OPENROUTER_API_KEY，或把 key 写进 .local/openrouter.key 第一行")
    log_path = os.path.join(pack, "versions.json")
    log = json.load(open(log_path, encoding="utf-8"))
    for i in range(a.n):
        t0 = time.time()
        resp = http("POST", "/chat/completions", body, key=key, timeout=600)
        msg = resp["choices"][0]["message"]
        urls = [im["image_url"]["url"] for im in msg.get("images", []) if im.get("image_url")]
        if not urls and isinstance(msg.get("content"), list):
            urls = [p["image_url"]["url"] for p in msg["content"] if p.get("type") == "image_url"]
        if not urls:
            raise SystemExit("模型没有返回图片。文字回复：" + str(msg.get("content"))[:600])
        safe = re.sub(r"[^a-zA-Z0-9]+", "-", model).strip("-")
        saved = []
        for j, u in enumerate(urls):
            raw = base64.b64decode(u.split(",", 1)[1]) if u.startswith("data:") else urllib.request.urlopen(u).read()
            out = f"04_target_{safe}_{i}{'' if j == 0 else '_' + str(j)}.png"
            Image.open(io.BytesIO(raw)).convert("RGB").save(os.path.join(pack, out))
            saved.append(out)
        entry = {"model": model, "files": saved, "seconds": round(time.time() - t0, 1), "usage": resp.get("usage"),
                 "text": (msg.get("content") if isinstance(msg.get("content"), str) else "")[:500],
                 "provenance": "新增设计", "at": time.strftime("%Y-%m-%d %H:%M")}
        log.setdefault("generations", []).append(entry)
        json.dump(log, open(log_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"已保存 {saved}（{entry['seconds']} s，usage {entry['usage']}）")


if __name__ == "__main__":
    main()
