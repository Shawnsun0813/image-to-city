"""Cold-start reading pass: landmarks + painting-camera anchors, then a hard gate (painting-agnostic).

  python tools/architect_ir/reading_pass.py coldstart/<city> [--backend cli|api] [--model sonnet|opus] [--max-calls 3]

Why: the flat blueprint only names zones, streets and building tissues. On a cold start it has no landmark ids to keep
and is never asked where things are in the painting's pixels, so the compiled city came out with 0 landmarks and
0 camera anchors, the painting camera stayed at its initial guess and nothing downstream could line up with the
painting (12-03, first zero-touch run on an unseen painting).

This pass sends the painting with a labelled 0..1 grid plus the compiled layout (zone ids, uv rectangles, levels) and
asks for
  * camera anchors: points the model can see in the painting AND place on the layout (a quay corner where it meets
    the water, a street end, the foot of a house row) -> {px, uv, on, y_offset_m};
  * landmarks: every structure that stands clearly above the general roofline or is the subject of the picture,
    assembled from the compiler's generic part shapes, with the pixel of its top and (if visible) its base.
Pixels are answered as fractions of the frame and converted to the painting's size.

After the first fit, landmark heights are re-measured from their top pixels under the fitted camera ($0, see
fit_landmark_heights) and the city recompiled.

Gate (hard stop, no painting names):
  * >= MIN_POINTS anchor points (camera anchors + landmark top/base) - else the model is asked again with the reason;
  * the painting reports tall structures but no landmark was given - asked again;
  * after writing, compile_city fits the camera: fitted and RMS < RMS_FRAC of the painting width - else asked again
    with the per-anchor residuals. After max-calls the run stops with GATE FAIL (exit 7); nothing downstream may run.
Every call is appended to <city>/architect/api_ledger.json.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import io
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import llm_once as LO  # noqa: E402

MIN_POINTS = 6           # camera fit has 7 unknowns (eye xyz, yaw, pitch, fov, lens shift); 4 is the solver minimum
RMS_FRAC = 0.05          # fitted reprojection RMS must stay below 5 % of the painting width
SHAPES = ["box", "gable", "hip", "mono", "stepped_gable", "spire", "open_belfry", "cylinder", "arcade", "chimney"]
ROOFS = ["flat", "gable", "hip", "pyramid", "mono"]
FACES = ["center", "top", "east", "west", "north", "south"]
TYPES = ["church", "tower", "gate", "hall", "house", "other"]

SYSTEM = """You read a city painting for a 3-D compiler. You place things; you never describe colour or style.
Coordinates:
  * painting pixels are FRACTIONS of the frame: [x, y], x = 0 left .. 1 right, y = 0 top .. 1 bottom
    (the image carries a labelled grid every 0.1 - read positions against it, to 0.01);
  * the site is a plan in uv: u = 0 west/left .. 1 east/right, v = 0 far (back) .. 1 near the painter (front);
    v > 1 is in front of the site, toward the painter.
Camera anchors: pick 6-10 points spread across the picture (left / centre / right, near / far) that are sharp in the
painting AND that you can place on the layout: where a quay or bank edge meets the water, the foot of a house row
at a zone edge, a street end, the corner of a zone. Give the pixel, the uv on the plan, the zone it stands on and its
height above that zone's ground (0 for a point on the ground, the eave height for a roof line).
Landmarks: every structure that stands clearly above the general roofline, or that the picture is about (towers,
spires, gates, halls, churches, bridges' towers ...). Build each from parts: the first part is the root
(attach_to ""), the others attach to an earlier part on a face. size_m = [width (east-west), depth, wall height];
for a spire size_m[2] is the spire's own height; open_belfry is an open bell chamber on top of a shaft.
Give top_px = the pixel of the highest point (and which part it belongs to) and base_px = where the landmark
meets its ground if visible (else []). Sizes come from the painting's own scale cues (doors ~2.2 m, storeys ~3 m,
people ~1.7 m). Put landmarks inside the zone you name. Answer with JSON only."""


def _schema(zone_ids):
    num = {"type": "number"}
    pair = {"type": "array", "items": num}
    zones = {"type": "string", "enum": sorted(zone_ids) + ["ground"]}
    part = {"type": "object", "additionalProperties": False,
            "properties": {"id": {"type": "string"}, "shape": {"type": "string", "enum": SHAPES},
                           "size_m": {"type": "array", "items": num}, "attach_to": {"type": "string"},
                           "on_face": {"type": "string", "enum": FACES}, "roof": {"type": "string", "enum": ROOFS},
                           "roof_pitch_deg": num},
            "required": ["id", "shape", "size_m", "attach_to", "on_face"]}
    lm = {"type": "object", "additionalProperties": False,
          "properties": {"id": {"type": "string"}, "type": {"type": "string", "enum": TYPES}, "zone": zones, "at_uv": pair,
                         "footprint_m": pair, "rotation_deg": num, "parts": {"type": "array", "items": part},
                         "top_px": pair, "top_part": {"type": "string"}, "base_px": pair, "what": {"type": "string"}},
          "required": ["id", "type", "zone", "at_uv", "footprint_m", "parts", "top_px", "top_part", "base_px", "what"]}
    anc = {"type": "object", "additionalProperties": False,
           "properties": {"px": pair, "uv": pair, "on": zones, "y_offset_m": num, "what": {"type": "string"}},
           "required": ["px", "uv", "on", "y_offset_m", "what"]}
    return {"type": "object", "additionalProperties": False,
            "properties": {"tall_structures_visible": {"type": "boolean"}, "camera_anchors": {"type": "array", "items": anc},
                           "landmarks": {"type": "array", "items": lm}, "notes": {"type": "string"}},
            "required": ["tall_structures_visible", "camera_anchors", "landmarks", "notes"]}


def grid_block(path, max_side=1400):
    from PIL import Image, ImageDraw
    im = Image.open(path).convert("RGB")
    s = min(1.0, max_side / max(im.size))
    im = im.resize((round(im.width * s), round(im.height * s)))
    d = ImageDraw.Draw(im)
    W, H = im.size
    for i in range(1, 10):
        x, y = W * i / 10, H * i / 10
        d.line([(x, 0), (x, H)], fill=(255, 0, 255), width=1)
        d.line([(0, y), (W, y)], fill=(255, 0, 255), width=1)
        for (tx, ty) in ((x + 3, 3), (x + 3, H - 16)):
            d.text((tx, ty), f"{i / 10:.1f}", fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
        for (tx, ty) in ((3, y + 2), (W - 26, y + 2)):
            d.text((tx, ty), f"{i / 10:.1f}", fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}}


def _bbox(poly):
    us, vs = [p[0] for p in poly], [p[1] for p in poly]
    return [round(min(us), 3), round(min(vs), 3), round(max(us), 3), round(max(vs), 3)]


def layout_summary(spec, city):
    lay = {}
    try:
        lay = json.loads((Path(city) / "build" / "layout.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    ty = {t.get("id"): t.get("y") for t in lay.get("terraces", []) if isinstance(t, dict)}
    out = {"site_extent_m": spec.get("site", {}).get("extent_m"),
           "zones (terraces you can stand things on)": [{"id": t["id"], "uv_rect": _bbox(t["polygon_uv"]), "ground_y_m": ty.get(t["id"])}
                                                       for t in spec.get("terraces", []) if t.get("polygon_uv")],
           "water": [{"id": w.get("id"), "uv_rect": _bbox(w["polygon_uv"]), "level_m": w.get("level_m")}
                     for w in spec.get("water", []) if w.get("polygon_uv")],
           "streets": [{"id": s.get("id"), "points_uv": s.get("points_uv")} for s in spec.get("streets", [])],
           "building_tissues": [{"id": b.get("id"), "zone": b.get("on_terrace"), "storeys": b.get("storeys")}
                                for b in spec.get("building_rules", [])],
           "painter_guess": spec.get("camera", {}).get("guess")}
    return out


def _clip01(p):
    return [min(max(float(p[0]), 0.0), 1.0), min(max(float(p[1]), 0.0), 1.0)]


def to_spec(data, spec):
    """deterministic conversion + repairs; returns (landmarks, camera_anchors, report)"""
    W, H = spec["painting"]["size_px"]
    ter = {t["id"] for t in spec.get("terraces", [])}
    taken = {b.get("id") for b in spec.get("building_rules", [])} | ter
    rep = []
    px = lambda f: [round(_clip01(f)[0] * W, 1), round(_clip01(f)[1] * H, 1)]
    anchors = []
    for a in data.get("camera_anchors", []):
        if len(a.get("px", [])) != 2 or len(a.get("uv", [])) != 2:
            rep.append(f"anchor '{a.get('what', '')[:30]}': bad px/uv, dropped")
            continue
        uv = [float(a["uv"][0]), float(a["uv"][1])]
        if not (-0.3 <= uv[0] <= 1.3 and -0.3 <= uv[1] <= 1.4):
            rep.append(f"anchor '{a.get('what', '')[:30]}': uv {uv} off the site, dropped")
            continue
        item = {"uv": [round(uv[0], 4), round(uv[1], 4)], "px": px(a["px"]),
                "y_offset_m": round(min(max(float(a.get("y_offset_m", 0)), 0.0), 60.0), 2), "note": a.get("what", "anchor")[:60],
                "source": "reading_pass"}
        if a.get("on") in ter:
            item["on"] = a["on"]
        anchors.append(item)
    lms, ids = [], set()
    for lm in data.get("landmarks", []):
        parts = lm.get("parts") or []
        if not parts or len(lm.get("at_uv", [])) != 2:
            rep.append(f"landmark {lm.get('id')}: no parts / position, dropped")
            continue
        lid = "".join(ch if ch.isalnum() else "_" for ch in str(lm.get("id") or "lm")).strip("_").lower() or "lm"
        while lid in ids or lid in taken:
            lid += "_b"
        ids.add(lid)
        pout, pids = [], set()
        for k, p in enumerate(parts):
            pid = "".join(ch if ch.isalnum() else "_" for ch in str(p.get("id") or f"p{k}")).strip("_").lower() or f"p{k}"
            while pid in pids:
                pid += "_b"
            sz = (list(p.get("size_m", [])) + [6, 6, 6])[:3]
            sz = [round(min(max(float(v), 0.8), 120.0), 2) for v in sz]
            q = {"id": pid, "shape": p.get("shape", "box") if p.get("shape") in SHAPES else "box", "size_m": sz,
                 "attach_to": None, "on_face": p.get("on_face", "center"), "align": "flush_bottom"}
            if pout:
                par = "".join(ch if ch.isalnum() else "_" for ch in str(p.get("attach_to") or "")).strip("_").lower()
                q["attach_to"] = par if par in pids else pout[0]["id"]
                if par and par not in pids:
                    rep.append(f"landmark {lid}.{pid}: attach_to '{p.get('attach_to')}' unknown -> {pout[0]['id']}")
            else:
                q["on_face"] = "center"
            if p.get("roof") in ROOFS:
                q["roof"] = p["roof"]
            if p.get("roof_pitch_deg") is not None:
                q["roof_pitch_deg"] = round(min(max(float(p["roof_pitch_deg"]), 10.0), 65.0), 1)
            pids.add(pid)
            pout.append(q)
        fp = (list(lm.get("footprint_m", [])) + [12, 12])[:2]
        item = {"id": lid, "type": lm.get("type", "other"), "at_uv": [round(float(x), 4) for x in lm["at_uv"]],
                "footprint_m": [round(min(max(float(v), 2.0), 150.0), 1) for v in fp],
                "height_m": round(max(q["size_m"][2] for q in pout if q["attach_to"] is None), 2),
                "rotation_deg": round(float(lm.get("rotation_deg", 0) or 0), 1), "parts": pout, "anchors": [],
                "provenance": "原画可见", "note": lm.get("what", "")[:80], "source": "reading_pass"}
        if lm.get("zone") in ter:
            item["on"] = lm["zone"]
        tp = "".join(ch if ch.isalnum() else "_" for ch in str(lm.get("top_part") or "")).strip("_").lower()
        tp = tp if tp in pids else pout[-1]["id"]
        if len(lm.get("top_px", [])) == 2:
            item["anchors"].append({"part": f"{tp}.top", "px": px(lm["top_px"])})
        if len(lm.get("base_px", [])) == 2:
            item["anchors"].append({"part": f"{pout[0]['id']}.base", "px": px(lm["base_px"])})
        lms.append(item)
    return lms, anchors, rep


def n_points(lms, anchors):
    return len(anchors) + sum(len(l["anchors"]) for l in lms)


def compile_and_fit(city):
    r = subprocess.run([sys.executable, str(ROOT / "coldstart" / "tools" / "compile_city.py"), str(city)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=560)
    try:
        cam = json.loads((Path(city) / "build" / "layout.json").read_text(encoding="utf-8")).get("camera", {})
    except Exception:
        cam = {}
    return cam, r.returncode, r.stdout[-400:] + r.stderr[-400:]


def _project_v(cam, X):
    """image row of world point X under the fitted painting camera (same model as compile_city.project)"""
    import math
    import numpy as np
    ex, ey, ez = cam["eye"]
    yaw, pitch, fov, cyo = cam["yaw"], cam["pitch"], cam["fov"], cam.get("cy_offset", 0.0)
    H = cam["size_px"][1]
    fwd = np.array([math.cos(pitch) * math.sin(yaw), math.sin(pitch), -math.cos(pitch) * math.cos(yaw)])
    right = np.cross(fwd, [0, 1, 0])
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    rel = np.asarray(X, float) - np.array([ex, ey, ez])
    zc = max(float(rel @ fwd), 0.1)
    f = (H / 2.0) / math.tan(math.radians(fov) / 2.0)
    return H * (0.5 + cyo) - f * float(rel @ up) / zc


def fit_landmark_heights(city, rounds=3, lo=0.6, hi=1.6):
    """$0 deterministic step: the camera is fitted, the landmark's top pixel is measured, so its height is known -
    scale every part height of a landmark so its top lands on its top pixel; recompile; repeat (the fit moves a little)"""
    city = Path(city)
    log = []
    for _ in range(rounds):
        lay = json.loads((city / "build" / "layout.json").read_text(encoding="utf-8"))
        cam = lay.get("camera", {})
        if not cam.get("fitted"):
            break
        L = {l["id"]: l for l in lay.get("landmarks", [])}
        spec = json.loads((city / "spec.json").read_text(encoding="utf-8"))
        changed = False
        for lm in spec.get("landmarks", []):
            top = next((a for a in lm.get("anchors", []) if str(a.get("part", "")).endswith(".top")), None)
            ll = L.get(lm["id"])
            if top is None or ll is None:
                continue
            pid = top["part"].split(".")[0]
            pr = next((q for q in ll.get("parts", []) if q.get("part_id") == pid), None)
            cx, cz = (pr or ll)["c"]
            apex = float((pr or ll).get("apex_y", ll.get("apex_y", ll["base"] + ll["h"])))
            base = float(ll["base"])
            if apex - base < 1.0:
                continue
            a_, b_ = base + 1.0, base + 250.0          # image row falls as height grows: bisection on the target row
            for _i in range(50):
                m = 0.5 * (a_ + b_)
                if _project_v(cam, [cx, m, cz]) > top["px"][1]:
                    a_ = m
                else:
                    b_ = m
            k_raw = (0.5 * (a_ + b_) - base) / (apex - base)
            k = k_raw if lo <= k_raw <= hi else 1.0
            if k != k_raw:
                # the top pixel asks for a height far from the read size: one of the two is misread. The pixel no
                # longer steers the camera (moved to anchors_doubtful); the height moves only to the clamp.
                lm["anchors"] = [a for a in lm["anchors"] if a is not top]
                lm.setdefault("anchors_doubtful", []).append({**top, "why": f"needs height x{k_raw:.2f}"})
            if abs(k - 1.0) < 0.04 and k == k_raw:
                continue
            for q in lm["parts"]:
                q["size_m"][2] = round(q["size_m"][2] * k, 2)
            lm["height_m"] = round(lm["height_m"] * k, 2)
            changed = True
            log.append({"landmark": lm["id"], "scale": round(k, 3), "apex_m": [round(apex - base, 1), round((apex - base) * k, 1)],
                        **({"doubtful_top_px": round(k_raw, 2)} if k != k_raw else {})})
        if not changed:
            break
        (city / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
        compile_and_fit(city)
    return log


def run(city, model_key="sonnet", backend="cli", max_calls=3, write=True):
    city = Path(city)
    model = LO.MODELS[model_key]
    spec_path = city / "spec.json"
    spec0 = json.loads(spec_path.read_text(encoding="utf-8"))
    ter = {t["id"] for t in spec0.get("terraces", [])}
    painting = city / spec0.get("painting", {}).get("file", "painting.jpg")
    summary = layout_summary(spec0, city)
    feedback, out = "", {"ok": False, "calls": [], "gate": "FAIL"}
    W = spec0["painting"]["size_px"][0]
    for k in range(max_calls):
        user = [grid_block(painting),
                {"type": "text", "text": "## Compiled layout (plan, uv)\n" + json.dumps(summary, ensure_ascii=False, indent=1)
                 + "\n\nRead the painting: camera anchors and landmarks as JSON." + (f"\n\n## Previous attempt was rejected\n{feedback}" if feedback else "")}]
        if backend == "cli":
            data, resp, sec = LO.call_cli(model, SYSTEM, user, _schema(ter), "blueprint", timeout=900)
        else:
            client = __import__("anthropic").Anthropic()
            LO.EFFORT.setdefault("reading", "medium")
            LO.MAX_TOKENS.setdefault("reading", 16000)
            data, resp, sec = LO.call_once(client, model, SYSTEM, user, _schema(ter), "reading")
        rec = {"t": datetime.datetime.now().isoformat(timespec="seconds"), "job": "reading", "model": model, "backend": backend,
               "attempt": k + 1, "usage": LO._usage_dict(resp.usage), "usd": round(LO.cost_usd(model, resp.usage), 6),
               "sec": round(sec, 1), "stop": getattr(resp, "stop_reason", "")}
        if backend == "cli":
            rec["cli_reported_usd"] = round(resp.cli_usd, 6)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        if data is None:
            rec["result"] = "NO ANSWER"
            out["ledger_total_usd"] = LO.ledger(city, rec)
            out["calls"].append(rec)
            feedback = "no JSON answer"
            continue
        (city / "architect").mkdir(exist_ok=True)
        (city / "architect" / f"R_once_{model_key}_{stamp}_raw.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        lms, anchors, rep = to_spec(data, spec0)
        npts = n_points(lms, anchors)
        why = []
        if npts < MIN_POINTS:
            why.append(f"only {npts} anchor points (camera anchors + landmark top/base); at least {MIN_POINTS} are needed, "
                       "spread left / centre / right and near / far")
        if data.get("tall_structures_visible") and not lms:
            why.append("you report tall structures in the painting but gave no landmark - add each one with its parts and top_px")
        res = {"landmarks": len(lms), "camera_anchors": len(anchors), "points": npts, "repairs": rep}
        if not why:
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
            spec["landmarks"] = [l for l in spec.get("landmarks", []) if l.get("source") != "reading_pass"] + lms
            spec.setdefault("camera", {})["anchors"] = [a for a in spec["camera"].get("anchors", []) if a.get("source") != "reading_pass"] + anchors
            backup = spec_path.read_text(encoding="utf-8")
            spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
            cam, rc, tail = compile_and_fit(city)
            if cam.get("fitted"):
                res["height_fit"] = fit_landmark_heights(city)
                cam = json.loads((city / "build" / "layout.json").read_text(encoding="utf-8")).get("camera", {})
            rms = cam.get("rms_px")
            res.update(fitted=bool(cam.get("fitted")), rms_px=round(rms, 1) if rms is not None else None,
                       rms_frac=round(rms / W, 4) if rms is not None else None, compile_exit=rc)
            if not cam.get("fitted"):
                why.append("the camera could not be fitted from these anchors")
            elif rms >= RMS_FRAC * W:
                worst = sorted(cam.get("anchors", []), key=lambda a: -a["err"])[:6]
                why.append(f"camera fit RMS {rms:.0f} px = {rms / W:.1%} of the width (limit {RMS_FRAC:.0%}). Worst anchors "
                           "(name, your px, where the fitted camera puts that layout point) - check their uv / zone / height or "
                           "pixel; drop points you cannot place on the layout:\n"
                           + "\n".join(f"  {a['name']}: px {[round(v / s, 3) for v, s in zip(a['px'], spec0['painting']['size_px'])]} "
                                       f"-> {[round(v / s, 3) for v, s in zip(a['proj'], spec0['painting']['size_px'])]} (fractions)"
                                       for a in worst))
            if why and k < max_calls - 1:
                spec_path.write_text(backup, encoding="utf-8")       # next attempt starts from the blueprint spec
            elif not why and not write:
                spec_path.write_text(backup, encoding="utf-8")
        rec["result"] = "OK" if not why else "REJECTED: " + " | ".join(w.split(chr(10))[0] for w in why)
        rec["gate"] = res
        out["ledger_total_usd"] = LO.ledger(city, rec)
        out["calls"].append(rec)
        print(f"reading attempt {k + 1}: {json.dumps(res, ensure_ascii=False)}  -> {rec['result'][:160]}", flush=True)
        if not why:
            out.update(ok=True, gate="PASS", result=res)
            return out
        feedback = "\n".join(why)
    out["result"] = "GATE FAIL: " + feedback.split(chr(10))[0]
    print("READING GATE FAIL - do not build further:", feedback.split(chr(10))[0], flush=True)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city")
    ap.add_argument("--model", choices=sorted(LO.MODELS), default="sonnet")
    ap.add_argument("--backend", choices=["api", "cli"], default="cli")
    ap.add_argument("--max-calls", type=int, default=3)
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    out = run(a.city, a.model, a.backend, a.max_calls)
    print(json.dumps({k: v for k, v in out.items() if k != "calls"}, ensure_ascii=False, indent=1))
    return 0 if out["ok"] else 7


if __name__ == "__main__":
    sys.exit(main())
