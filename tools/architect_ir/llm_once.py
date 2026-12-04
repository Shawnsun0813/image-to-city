"""Single-pass structured-output pipeline for the Architect IR (M1 unit economics).

One Messages API request per job, no agent session, no multi-round LLM debug loop:
  * the JSON schema is generated from presets.yaml (every preset field is an enum; Patch ids are enums of the ids that
    exist in the city), so unknown fields / levels cannot be produced;
  * the static system block (schema.md + presets.yaml + rules) is prompt-cached;
  * the answer goes through the deterministic compilers (compile_yaml / patch_mode freeze / compile_city static check);
    failures come back as diagnostics, never as a second LLM call.

  python tools/architect_ir/llm_once.py patch coldstart/<city> "task text" [--model opus] [--check]
  python tools/architect_ir/llm_once.py blueprint coldstart/<city> [--model opus] [--write]
  python tools/architect_ir/llm_once.py --self-test

Default model: Claude Sonnet 5.5 (`--model opus` = Claude Opus 5.5). Spend per call is computed from response.usage
and appended to <city>/architect/api_ledger.json.
"""
from __future__ import annotations

import argparse
import base64
import copy
import datetime
import io
import json
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import compile_yaml as cy  # noqa: E402
import patch_mode as pm  # noqa: E402

MODELS = {"sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5"}
# USD per million tokens (Anthropic first-party list price, 2026-11): input, output, cache read, cache write (5 min)
PRICES = {"claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50), "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00)}
EFFORT = {"patch": "low", "blueprint": "medium"}
MAX_TOKENS = {"patch": 6000, "blueprint": 24000}


# ---------------------------------------------------------------- schemas generated from presets.yaml
def _lv(P, fam):
    t = P[fam]
    return sorted(t) if isinstance(t, dict) else list(t)


def _enum(vals):
    return {"type": "string", "enum": list(vals)}


UV = {"type": "array", "items": {"type": "number"}}
UV_LIST = {"type": "array", "items": UV}


def _obj(props, required):
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


def patch_schema(P, spec):
    """Strict schema for architect-patch/1: one anyOf branch per operation; ids of existing objects are enums."""
    ids = {k: sorted(o["id"] for o in spec.get(k, []) or [] if isinstance(o, dict) and o.get("id")) for k in pm.LISTS}
    bridges = sorted(s["id"] for s in spec.get("streets", []) if s.get("kind") == "bridge" and s.get("id"))
    lm_ids = ids["landmarks"] or ["none"]
    E = lambda key: _enum(ids[key] or ["none"])
    prov = _enum(sorted(cy.PROVENANCE))
    new_id = {"type": "string", "description": "new id: a letter, then letters / digits / _ / -"}
    branches = {
        "street_width": ({"id": E("streets"), "width": _enum(_lv(P, "street_width"))}, ["id", "width"]),
        "street_route": ({"id": E("streets"), "points_uv": UV_LIST}, ["id", "points_uv"]),
        "building_group": ({"id": E("building_rules"), "height": _enum(_lv(P, "height_class")),
                            "density": _enum(_lv(P, "group_density")), "setback": _enum(_lv(P, "setback"))}, ["id"]),
        "tree_group_add": ({"id": new_id, "type": _enum(_lv(P, "tree_type")), "points_uv": UV_LIST, "polygon_uv": UV_LIST,
                            "tree_form": _enum(_lv(P, "tree_form")), "foliage": _enum(_lv(P, "foliage_archetype")),
                            "tree_height": _enum(_lv(P, "tree_height")), "canopy_density": _enum(_lv(P, "canopy_density")),
                            "tone": _enum(_lv(P, "tree_tone")), "provenance": prov, "note": {"type": "string"}},
                           ["id", "tree_height", "tone"]),
        "tree_group_remove": ({"id": E("vegetation")}, ["id"]),
        "tree_group_form": ({"id": E("vegetation"), "foliage": _enum(_lv(P, "foliage_archetype"))}, ["id", "foliage"]),
        "terrace_add": ({"id": new_id, "within": E("terraces"), "rect": UV, "polygon": UV_LIST,
                         "slope": _enum(_lv(P, "terrace_slope")), "edge": _enum(_lv(P, "edge_transition")),
                         "provenance": prov, "note": {"type": "string"}}, ["id", "within", "slope"]),
        "terrace_slope": ({"id": E("terraces"), "slope": _enum(_lv(P, "terrace_slope"))}, ["id", "slope"]),
        "terrace_edge": ({"id": E("terraces"), "edge": _enum(_lv(P, "edge_transition"))}, ["id", "edge"]),
        "terrace_outline": ({"id": E("terraces"), "polygon_uv": UV_LIST}, ["id", "polygon_uv"]),
        "building_tissue": ({"id": E("building_rules"), "tissue": _enum(_lv(P, "tissue_pattern")),
                             "kit": _enum(_lv(P, "building_kit"))}, ["id", "tissue"]),
        "building_kit": ({"id": E("building_rules"), "kit": _enum(_lv(P, "building_kit"))}, ["id", "kit"]),
        "bridge_archetype": ({"id": _enum(bridges or ["none"]), "archetype": _enum(_lv(P, "bridge_archetype"))},
                             ["id", "archetype"]),
        "landmark_kit": ({"id": _enum(lm_ids), "kit": {"type": "array", "items": _enum(_lv(P, "landmark_kit"))},
                          "tower_side": _enum(["right", "left", "front", "back"]), "scale": _enum(_lv(P, "landmark_scale")),
                          "keep_parts": {"type": "array", "items": {"type": "string"}}}, ["id", "kit"]),
        "street_vista": ({"id": E("streets"), "vista": _enum(lm_ids), "role": _enum(_lv(P, "street_role")),
                          "deflect": {"type": "array", "items": _obj({"at": {"type": "number"}, "angle_deg": {"type": "number"},
                                                                      "side": _enum(["left", "right"])}, ["at", "angle_deg"])}},
                         ["id"]),
        "landmark_move": ({"id": _enum(lm_ids), "to_uv": UV}, ["id", "to_uv"]),
    }
    assert set(branches) == set(pm.OPS), "patch schema out of sync with patch_mode.OPS"
    items = [_obj({"op": {"type": "string", "const": name}, **props}, ["op", *req]) for name, (props, req) in branches.items()]
    return _obj({"ops": {"type": "array", "items": {"anyOf": items}}, "notes": {"type": "string"}}, ["ops", "notes"])


def blueprint_schema(P, base):
    """Flat (non-recursive) blueprint: zone rectangles + network + components; converted to architect-ir/1."""
    lm_ids = sorted(l["id"] for l in base.get("landmarks", []) if l.get("id")) or ["none"]
    zone = _obj({"id": {"type": "string"}, "rect": {"type": "array", "items": {"type": "number"}},
                 "kind": _enum(["terrace", "water", "no_build", "open"]),
                 "slope": _enum(_lv(P, "terrace_slope")), "above": {"type": "string"},
                 "edge": _enum(_lv(P, "edge_transition")), "water_edge": _enum(_lv(P, "water_edge")),
                 "no_build": _enum(sorted(cy.NO_BUILD_KINDS)), "provenance": _enum(sorted(cy.PROVENANCE))},
                ["id", "rect", "kind"])
    street = _obj({"id": {"type": "string"}, "width": _enum(_lv(P, "street_width")),
                   "kind": _enum(["auto", "stair", "ramp", "lane", "street"]), "role": _enum(_lv(P, "street_role")),
                   "through": {"type": "array", "items": {"type": "string"}}, "vista": _enum(lm_ids)},
                  ["id", "width", "through"])
    bld = _obj({"id": {"type": "string"}, "zone": {"type": "string"}, "along": {"type": "string"},
                "side": _enum(["left", "right", "both"]), "tissue_pattern": _enum(_lv(P, "tissue_pattern")),
                "building_kit": _enum(_lv(P, "building_kit")), "height_class": _enum(_lv(P, "height_class")),
                "roof_form": _enum(_lv(P, "roof_form")), "roof_pitch": _enum(_lv(P, "roof_pitch")),
                "plot_width": _enum(_lv(P, "plot_width")), "count": {"type": "integer"}, "ridge_dir_deg": {"type": "number"}},
               ["id", "tissue_pattern", "height_class", "roof_form", "roof_pitch", "plot_width"])
    veg = _obj({"id": {"type": "string"}, "foliage": _enum(_lv(P, "foliage_archetype")), "zone": {"type": "string"},
                "points": {"type": "array", "items": {"type": "string"}}, "along": {"type": "array", "items": {"type": "string"}},
                "tree_height": _enum(_lv(P, "tree_height")), "canopy_density": _enum(_lv(P, "canopy_density"))},
               ["id", "foliage", "tree_height"])
    lmk = _obj({"id": _enum(lm_ids), "at": {"type": "string"}, "on_terrace": {"type": "string"},
                "kit": {"type": "array", "items": _enum(_lv(P, "landmark_kit"))}}, ["id"])
    cam = _obj({"from_uv": {"type": "array", "items": {"type": "number"}}, "eye_rise_m": {"type": "number"},
                "fov_deg": {"type": "number"}}, ["from_uv", "eye_rise_m", "fov_deg"])
    return _obj({"zones": {"type": "array", "items": zone}, "network": {"type": "array", "items": street},
                 "buildings": {"type": "array", "items": bld}, "vegetation": {"type": "array", "items": veg},
                 "landmarks": {"type": "array", "items": lmk}, "walk_start": {"type": "string"}, "notes": {"type": "string"},
                 "site_extent_m": {"type": "array", "items": {"type": "number"}}, "camera": cam},
                ["zones", "network", "buildings", "vegetation", "landmarks", "notes"])


def init_base(city):
    """Minimal base spec for a cold start (painting only): the single blueprint call fills site size and painter."""
    from PIL import Image
    city = Path(city)
    pf = next((f for f in ("painting.jpg", "painting.png") if (city / f).exists()), None)
    if pf is None:
        raise SystemExit(f"{city}: no painting.jpg / painting.png")
    w, h = Image.open(city / pf).size
    base = {"schema": "coldstart-spec-1", "painting": {"file": pf, "size_px": [w, h]},
            "site": {"extent_m": [160.0, 120.0], "scale_evidence": "cold start: set by the blueprint call"},
            "terraces": [], "streets": [], "building_rules": [], "landmarks": [], "vegetation": [], "water": [],
            "no_build_zones": [], "ridges": [], "camera": {"guess": {"from_uv": [0.5, 1.05], "eye_rise_m": 3.0, "fov_deg": 45}},
            "walk": {"start_uv": [0.5, 0.9]}, "palette": {}, "provenance_note": "cold-start base written by llm_once --init"}
    (city / "spec.json").write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    return base


# ---------------------------------------------------------------- flat blueprint -> architect-ir/1 (+ deterministic repairs)
def blueprint_to_ir(bp, base):
    rep = []
    zones = []
    ids = set()
    for z in bp.get("zones", []):
        r = [min(max(float(x), 0.0), 1.0) for x in (list(z.get("rect", [])) + [0, 0, 1, 1])[:4]]
        u0, v0, u1, v1 = min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])
        if u1 - u0 < 0.01 or v1 - v0 < 0.01:
            rep.append(f"zone {z.get('id')}: degenerate rect dropped")
            continue
        zid = z["id"] if z.get("id") and z["id"][0].isalpha() else f"Z{len(zones)}"
        if zid in ids or zid == "site":
            zid = f"{zid}_{len(zones)}"
            rep.append(f"zone id renamed to {zid}")
        ids.add(zid)
        zones.append({**z, "id": zid, "rect": [u0, v0, u1, v1]})
    terr = {z["id"] for z in zones if z.get("kind") == "terrace"}
    overlays = []
    for z in zones:
        ov = {"id": z["id"], "within": "site", "rect": [round(x, 4) for x in z["rect"]]}
        if z.get("provenance"):
            ov["provenance"] = z["provenance"]
        k = z.get("kind")
        if k == "terrace":
            above = z.get("above") or "ground"
            if above != "ground" and above not in terr:
                rep.append(f"zone {z['id']}: above '{above}' unknown -> ground")
                above = "ground"
            ov["terrace"] = {"slope": z.get("slope", "flat"), "above": above}
            if z.get("edge"):
                ov["edge"] = z["edge"]
        elif k == "water":
            ov["water"] = {"edge": z.get("water_edge", "river")}
        elif k == "no_build":
            ov["no_build"] = {"kind": z.get("no_build", "plaza")}
        overlays.append(ov)
    zone_ids = {z["id"] for z in zones} | {"site"}

    def anchor_ok(a):
        if not isinstance(a, str):
            return False
        if a.startswith("landmark:"):
            return True
        head = a.split(":")[0].split(".")[0]
        return head in zone_ids
    net, st_ids = [], set()
    for s in bp.get("network", []):
        thr = [a for a in s.get("through", []) if anchor_ok(a)]
        if len(thr) < 2:
            rep.append(f"street {s.get('id')}: fewer than 2 valid anchors, dropped")
            continue
        item = {"id": s["id"], "width": s["width"], "through": thr}
        for k in ("kind", "role", "vista"):
            if s.get(k):
                item[k] = s[k]
        net.append(item)
        st_ids.add(s["id"])
    blds = []
    for b in bp.get("buildings", []):
        item = {k: b[k] for k in ("id", "tissue_pattern", "building_kit", "height_class", "roof_form", "roof_pitch",
                                  "plot_width", "count", "ridge_dir_deg", "side") if k in b}
        if b.get("along") in st_ids and "cluster" not in str(b.get("tissue_pattern")) and b.get("tissue_pattern") != "scattered_cluster":
            item["along"] = b["along"]
            item.pop("count", None)
        elif b.get("zone") in zone_ids - {"site"}:
            item["zone"] = b["zone"]
            item.setdefault("count", 6)
            item.pop("side", None)
            if item.get("tissue_pattern") == "row_shopfront":
                item["tissue_pattern"] = "contour_terrace"
                rep.append(f"building {b['id']}: row_shopfront needs a street -> contour_terrace")
        else:
            rep.append(f"building {b.get('id')}: no valid zone / street, dropped")
            continue
        blds.append(item)
    vegs = []
    for v in bp.get("vegetation", []):
        item = {"id": v["id"], "foliage": v["foliage"], "tree_height": v["tree_height"]}
        if v.get("foliage") == "hedgerow_mass":
            al = [a for a in v.get("along", []) if anchor_ok(a)]
            if len(al) < 2:
                rep.append(f"vegetation {v['id']}: hedgerow without a valid line, dropped")
                continue
            item["along"] = al
        elif v.get("zone") in zone_ids - {"site"}:
            item["zone"] = v["zone"]
            item["canopy_density"] = v.get("canopy_density", "medium")
        elif v.get("points"):
            pts = [a for a in v["points"] if anchor_ok(a)]
            if not pts:
                rep.append(f"vegetation {v['id']}: no valid points, dropped")
                continue
            item["points"] = pts
        else:
            rep.append(f"vegetation {v.get('id')}: no zone / points, dropped")
            continue
        vegs.append(item)
    lms = []
    base_lm = {l.get("id") for l in base.get("landmarks", []) if l.get("id")}
    for lm in bp.get("landmarks", []):
        if lm.get("id") not in base_lm:
            rep.append(f"landmark {lm.get('id')}: not in the base spec (the IR only places existing landmarks), dropped")
            continue
        item = {"id": lm["id"]}
        if anchor_ok(lm.get("at")):
            item["at"] = lm["at"]
        if lm.get("on_terrace") in terr:
            item["on_terrace"] = lm["on_terrace"]
        if lm.get("kit"):
            item["kit"] = lm["kit"]
        lms.append(item)
    # the root is OPEN ground (not a terrace): a site-wide terrace would cover every water zone below it
    ul = {"root": {"zone": {"id": "site"}}, "overlays": overlays, "network": net}
    if anchor_ok(bp.get("walk_start")):
        ul["walk"] = {"start": bp["walk_start"]}
    ir = {"schema": cy.SCHEMA_TAG, "urban_layout": ul,
          "components": {"buildings": blds, "vegetation": vegs, "landmarks": lms}, "notes": bp.get("notes", "")}
    return ir, rep


# ---------------------------------------------------------------- one request
def cost_usd(model, usage):
    pin, pout, pread, pwrite = PRICES[model]
    g = lambda k: float(getattr(usage, k, 0) or (usage.get(k, 0) if isinstance(usage, dict) else 0) or 0)
    return (g("input_tokens") * pin + g("output_tokens") * pout + g("cache_read_input_tokens") * pread
            + g("cache_creation_input_tokens") * pwrite) / 1e6


def call_once(client, model, system_text, user_content, schema, job):
    """Exactly one request. Server-side refusal fallback enabled (beta), structured JSON output, cached system block."""
    kw = dict(model=model, max_tokens=MAX_TOKENS[job],
              system=[{"type": "text", "text": system_text, "cache_control": {"type": "ephemeral"}}],
              messages=[{"role": "user", "content": user_content}],
              output_config={"effort": EFFORT[job], "format": {"type": "json_schema", "schema": schema}})
    t0 = time.time()
    try:
        resp = client.beta.messages.create(**kw, betas=["server-side-fallback-2026-07-01"], extra_body={"fallbacks": "default"})
    except Exception as e:          # an invalid-request error is not billed; the same single request without the fallback beta
        if "400" not in str(e) and "fallback" not in str(e).lower():
            raise
        resp = client.messages.create(**kw)
    sec = time.time() - t0
    if getattr(resp, "stop_reason", "") in ("refusal", "max_tokens"):
        return None, resp, sec
    text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
    return json.loads(text), resp, sec


class _CliResp:
    def __init__(self, usage, stop, cli_usd, model_seen):
        self.usage = usage
        self.stop_reason = stop
        self.cli_usd = cli_usd
        self.model_seen = model_seen
        self.content = []


def call_cli(model, system_text, user_content, schema, job, timeout=600):
    """Same single request through Claude Code headless on the user's subscription: no tools, no settings / MCP / skills,
    our system prompt only, structured output via --json-schema, one user turn (images via stream-json).
    Note: the CLI caches with a 1 h TTL (write = 2x input price); `usd` in the ledger is the 5 min-cache API price."""
    import subprocess
    import shutil
    exe = shutil.which("claude") or "claude"
    # subscription login: no --bare (it ignores the stored login) and no ANTHROPIC_API_KEY in the child environment;
    # overhead stays minimal: no settings files, no MCP, no skills / slash commands, no tools
    cmd = [exe, "-p", "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands", "--tools", "",
           "--model", model, "--system-prompt", system_text,
           "--json-schema", json.dumps(schema), "--input-format", "stream-json", "--output-format", "stream-json",
           "--verbose", "--no-session-persistence", "--max-budget-usd", "1.0"]
    line = json.dumps({"type": "user", "message": {"role": "user", "content": user_content}})
    t0 = time.time()
    import os
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    p = subprocess.run(cmd, input=line + chr(10), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, env=env)
    sec = time.time() - t0
    result = None
    model_seen = ""
    for ln in p.stdout.splitlines():
        try:
            ev = json.loads(ln)
        except Exception:
            continue
        if ev.get("type") == "assistant":
            model_seen = (ev.get("message") or {}).get("model", model_seen)
        if ev.get("type") == "result":
            result = ev
    if result is None:
        raise RuntimeError(f"claude CLI returned no result (exit {p.returncode}): {p.stderr[-600:]}")
    u = result.get("usage") or {}
    usage = {k: int(u.get(k, 0) or 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
    data = result.get("structured_output")
    if data is None:
        txt = (result.get("result") or "").strip()
        if txt.startswith("```"):
            txt = txt.strip("`").split(chr(10), 1)[-1]
        try:
            data = json.loads(txt)
        except Exception:
            data = None
    stop = "end_turn" if (data is not None and not result.get("is_error")) else (result.get("subtype") or "error")
    return data, _CliResp(usage, stop, float(result.get("total_cost_usd") or 0.0), model_seen), sec


def ledger(city, rec):
    p = Path(city) / "architect" / "api_ledger.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    L = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"total_usd": 0.0, "calls": []}
    L["calls"].append(rec)
    L["total_usd"] = round(L["total_usd"] + rec["usd"], 6)
    p.write_text(json.dumps(L, ensure_ascii=False, indent=1), encoding="utf-8")
    return L["total_usd"]


def _usage_dict(u):
    keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return {k: int(getattr(u, k, 0) or (u.get(k, 0) if isinstance(u, dict) else 0) or 0) for k in keys}


def _image_block(path, max_side=1092):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    s = max_side / max(im.size)
    if s < 1:
        im = im.resize((round(im.width * s), round(im.height * s)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}}


SYSTEM_RULES = """You are the structure layer (Architect) of an image-to-city compiler. You only write geometry choices as
named preset levels; colours, materials and styles do not exist for you. Coordinates are site-normalised uv:
u = 0 west/left .. 1 east/right, v = 0 far (back) .. 1 near the painter (front). Anchors: '<zone>.center',
'<zone>.<front|back|left|right>@t', '<zone>:a/b' (local fractions), 'landmark:<id>'. Answer with JSON only."""


def static_system(job):
    parts = [SYSTEM_RULES, "\n# schema.md\n", (HERE / "schema.md").read_text(encoding="utf-8"),
             "\n# presets.yaml (levels -> metres; you name levels only)\n", (HERE / "presets.yaml").read_text(encoding="utf-8")]
    if job == "patch":
        parts.append("\n# Patch Mode\nEdit an EXISTING city by object id. Use the fewest operations that do the task. "
                     "Never touch objects the task does not name. Each op uses only the fields of its schema branch.\n")
    else:
        parts.append("\n# Blueprint (flat form)\nzones are rectangles [u0, v0, u1, v1] on the site; terrace zones stack via "
                     "'above' (a terrace zone id or 'ground'). Keep every id listed under KEEP IDS. Streets connect zone "
                     "anchors; buildings sit in a zone (cluster tissues) or along a street (row tissues).\n")
    return "".join(parts)


# ---------------------------------------------------------------- jobs
def run_patch(city, task, model_key="sonnet", client=None, write=True, use_static=True, checker=None, backend="api"):
    city = Path(city)
    model = MODELS[model_key]
    base = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    pm.ensure_ids(base)
    P = cy.load_presets()
    schema = patch_schema(P, base)
    user = [{"type": "text", "text": "## City objects (ids and current values)\n" + pm.summarize(base)
             + f"\n\n## Task\n{task.strip()}\n\nReturn the patch as JSON (ops + one-line notes)."}]
    if backend == "cli":
        data, resp, sec = call_cli(model, static_system("patch"), user, schema, "patch")
    else:
        client = client or __import__("anthropic").Anthropic()
        data, resp, sec = call_once(client, model, static_system("patch"), user, schema, "patch")
    usage = _usage_dict(resp.usage)
    rec = {"t": datetime.datetime.now().isoformat(timespec="seconds"), "job": "patch", "model": model, "task": task,
           "backend": backend, "usage": usage, "usd": round(cost_usd(model, resp.usage), 6), "sec": round(sec, 1),
           "stop": getattr(resp, "stop_reason", "")}
    if backend == "cli":
        rec["cli_reported_usd"] = round(resp.cli_usd, 6)
        rec["model_seen"] = resp.model_seen
    out = {"record": rec, "ok": False}
    if data is None:
        out["diagnostics"] = [f"model stopped: {rec['stop']}"]
    else:
        patch = {"schema": pm.SCHEMA, "ops": data.get("ops", []), "notes": data.get("notes", "")}
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        pfile = city / "architect" / f"P_once_{stamp}.yaml"
        pfile.parent.mkdir(parents=True, exist_ok=True)
        pfile.write_text(yaml.safe_dump(patch, allow_unicode=True, sort_keys=False), encoding="utf-8")
        out["patch_file"] = pfile.as_posix()
        out["ops"] = patch["ops"]
        try:
            patched, touched, removed = pm.apply_patch(patch, base, P)
            out["freeze"] = "PASS"
            out["touched"] = {k: sorted(v) for k, v in touched.items() if v}
            if use_static:
                ok, srep = (checker or pm.static_check)(city, patched)
                out["static"] = {"ok": ok, "new_errors": srep.get("new_errors", []), "new_warnings": srep.get("new_warnings", [])}
            else:
                ok = True
            out["ok"] = bool(ok)
            if ok and write:
                txt = json.dumps(patched, ensure_ascii=False, indent=1) + "\n"
                if b"\r\n" in (city / "spec.json").read_bytes():
                    txt = txt.replace("\n", "\r\n")
                (city / "spec.json").write_bytes(txt.encode("utf-8"))
                out["written"] = (city / "spec.json").as_posix()
        except cy.IRError as e:
            out["freeze"] = "FAIL" if isinstance(e, pm.PatchFreezeError) else "n/a"
            out["diagnostics"] = [f"{type(e).__name__} (exit {e.code}): {e}"]
    rec["result"] = "OK" if out["ok"] else "REJECTED"
    out["ledger_total_usd"] = ledger(city, rec)
    return out


def run_blueprint(city, model_key="sonnet", client=None, write=False, backend="api", init=False):
    city = Path(city)
    model = MODELS[model_key]
    cold = init and not (city / "spec.json").exists()
    base = init_base(city) if cold else json.loads((city / "spec.json").read_text(encoding="utf-8"))
    P = cy.load_presets()
    sys.path.insert(0, str(HERE))
    import architect_entry as ae
    keep = ae.keep_ids(base)
    inv = {"site_extent_m": base.get("site", {}).get("extent_m"), "landmarks": [l.get("id") for l in base.get("landmarks", [])],
           "camera_anchor_terraces": keep}
    painting = city / base.get("painting", {}).get("file", "painting.jpg")
    user = [_image_block(painting),
            {"type": "text", "text": ("COLD START: also give site_extent_m [width, depth] in metres (judge scale from doors, "
                                      "storeys, boats, people) and camera {from_uv, eye_rise_m, fov_deg} for where the painter "
                                      "stood (from_uv v > 1 = in front of the site).\n" if cold else "")
             + "Read the painting and write the city's structure as a flat blueprint.\n"
             f"KEEP IDS (terrace zones that must exist with exactly these ids): {keep}\n"
             f"Base facts: {json.dumps(inv, ensure_ascii=False)}\nReturn JSON only."}]
    if backend == "cli":
        data, resp, sec = call_cli(model, static_system("blueprint"), user, blueprint_schema(P, base), "blueprint", timeout=900)
    else:
        client = client or __import__("anthropic").Anthropic()
        data, resp, sec = call_once(client, model, static_system("blueprint"), user, blueprint_schema(P, base), "blueprint")
    usage = _usage_dict(resp.usage)
    rec = {"t": datetime.datetime.now().isoformat(timespec="seconds"), "job": "blueprint", "model": model, "backend": backend,
           "usage": usage, "usd": round(cost_usd(model, resp.usage), 6), "sec": round(sec, 1), "stop": getattr(resp, "stop_reason", "")}
    if backend == "cli":
        rec["cli_reported_usd"] = round(resp.cli_usd, 6)
        rec["model_seen"] = resp.model_seen
    out = {"record": rec, "ok": False}
    if data is not None and cold:
        ext = data.get("site_extent_m") or []
        if len(ext) == 2 and all(20 <= float(x) <= 800 for x in ext):
            base["site"]["extent_m"] = [float(ext[0]), float(ext[1])]
        cg = data.get("camera")
        if cg and len(cg.get("from_uv", [])) == 2:
            base["camera"]["guess"] = {"from_uv": [float(cg["from_uv"][0]), float(cg["from_uv"][1])],
                                       "eye_rise_m": min(max(float(cg["eye_rise_m"]), 1.2), 60.0),
                                       "fov_deg": min(max(float(cg["fov_deg"]), 24.0), 75.0), "max_eye_above_ground_m": 60.0}
        (city / "spec.json").write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    if data is not None:
        ir, repairs = blueprint_to_ir(data, base)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        f = city / "architect" / f"B_once_{model_key}_{stamp}.yaml"
        f.parent.mkdir(parents=True, exist_ok=True)
        (city / "architect" / f"B_once_{model_key}_{stamp}_raw.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        f.write_text(yaml.safe_dump(ir, allow_unicode=True, sort_keys=False), encoding="utf-8")
        out.update(ir_file=f.as_posix(), repairs=repairs,
                   counts={k: len(data.get(k, [])) for k in ("zones", "network", "buildings", "vegetation", "landmarks")})
        try:
            spec = cy.compile_ir(ir, copy.deepcopy(base), P, source=f.as_posix())
            ok, srep = pm.static_check(city, spec)
            out["compile"] = "PASS"
            out["static"] = {"ok": ok, "new_errors": srep.get("new_errors", []), "new_warnings": srep.get("new_warnings", [])[:8],
                             "counts": srep.get("counts", {})}
            out["ok"] = True
            if write and not srep.get("new_errors"):     # warnings (e.g. "no pixel anchors" on a cold start) are reported, not blocking
                (city / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
                out["written"] = (city / "spec.json").as_posix()
        except cy.IRError as e:
            out["compile"] = f"FAIL exit {e.code}"
            out["diagnostics"] = [f"{type(e).__name__}: {e}"]
    else:
        out["diagnostics"] = [f"model stopped: {rec['stop']}"]
    rec["result"] = "OK" if out["ok"] else "REJECTED"
    out["ledger_total_usd"] = ledger(city, rec)
    return out


def recompile(city, src, write=True):
    """No model call: re-run the deterministic repairs + compile + static check on a saved blueprint
    (raw JSON from a previous single call, or its architect-ir YAML)."""
    city = Path(city)
    base = json.loads((city / "spec.json").read_text(encoding="utf-8"))
    for key in ("terraces", "streets", "building_rules", "vegetation", "water", "no_build_zones"):
        base[key] = []          # structure is rebuilt from the blueprint; composition fields are kept
    P = cy.load_presets()
    src = Path(src)
    if src.suffix == ".json":
        ir, repairs = blueprint_to_ir(json.loads(src.read_text(encoding="utf-8")), base)
    else:
        ir = yaml.safe_load(src.read_text(encoding="utf-8"))
        root = ((ir.get("urban_layout") or {}).get("root") or {}).get("zone")
        if root and root.get("terrace") and any("water" in ov for ov in (ir["urban_layout"].get("overlays") or [])):
            root.pop("terrace")          # same rule as blueprint_to_ir: a site-wide root terrace would cover the water
            repairs_root = ["root zone made open ground (it covered the water zones)"]
        else:
            repairs_root = []
        base_lm = {l.get("id") for l in base.get("landmarks", []) if l.get("id")}
        lms = (ir.get("components") or {}).get("landmarks") or []
        keep = [l for l in lms if l.get("id") in base_lm]
        repairs = repairs_root + [f"landmark {l.get('id')}: not in the base spec, dropped" for l in lms if l not in keep]
        ir.setdefault("components", {})["landmarks"] = keep
    out = {"source": src.as_posix(), "repairs": repairs, "ok": False, "model_calls": 0}
    try:
        spec = cy.compile_ir(ir, copy.deepcopy(base), P, source=src.as_posix())
        ok, srep = pm.static_check(city, spec)
        out.update(compile="PASS", static={"ok": ok, "new_errors": srep.get("new_errors", []),
                                            "new_warnings": srep.get("new_warnings", [])[:10], "counts": srep.get("counts", {})})
        out["ok"] = True
        if write and not srep.get("new_errors"):
            (city / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
            out["written"] = (city / "spec.json").as_posix()
    except cy.IRError as e:
        out.update(compile=f"FAIL exit {e.code}", diagnostics=[f"{type(e).__name__}: {e}"])
    return out


# ---------------------------------------------------------------- self-test (fake client, $0)
class _FakeResp:
    def __init__(self, payload, usage):
        self.content = [type("B", (), {"type": "text", "text": json.dumps(payload)})()]
        self.usage = type("U", (), usage)()
        self.stop_reason = "end_turn"


class _FakeClient:
    def __init__(self, payload):
        self.calls = []
        outer = self

        class _M:
            def create(self_inner, **kw):
                outer.calls.append(kw)
                return _FakeResp(payload, {"input_tokens": 1200, "output_tokens": 800, "cache_read_input_tokens": 9000,
                                           "cache_creation_input_tokens": 0})
        self.beta = type("Beta", (), {"messages": _M()})()
        self.messages = _M()


def self_test():
    import tempfile
    res = []

    def check(name, fn):
        try:
            fn(); res.append((name, True, ""))
        except AssertionError as e:
            res.append((name, False, str(e)))
        except Exception as e:
            res.append((name, False, f"{type(e).__name__}: {e}"))
    P = cy.load_presets()
    base = cy.compile_ir(yaml.safe_load(cy.PRIM_IR), copy.deepcopy(cy.PRIM_BASE), P)
    pm.ensure_ids(base)

    def schema_enums():
        s = patch_schema(P, base)
        br = {b["properties"]["op"]["const"]: b for b in s["properties"]["ops"]["items"]["anyOf"]}
        assert set(br) == set(pm.OPS)
        assert br["street_width"]["properties"]["width"]["enum"] == sorted(P["street_width"])
        assert set(br["street_width"]["properties"]["id"]["enum"]) == {x["id"] for x in base["streets"]}, "ids are enums"
        assert br["building_tissue"]["properties"]["tissue"]["enum"] == sorted(P["tissue_pattern"])

        def walk(o):
            if isinstance(o, dict):
                if o.get("type") == "object":
                    assert o.get("additionalProperties") is False, o
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(s)
        walk(blueprint_schema(P, base))
        assert "minimum" not in json.dumps(s) and "pattern" not in json.dumps(s), "unsupported constraints"
    check("schemas generated from presets: enums, ids as enums, additionalProperties false", schema_enums)

    def cost():
        u = {"input_tokens": 1_000_000, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        assert abs(cost_usd("claude-sonnet-5-5", u) - 2.0) < 1e-9 and abs(cost_usd("claude-opus-5-5", u) - 4.0) < 1e-9
        u2 = {"input_tokens": 1200, "output_tokens": 800, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 0}
        assert abs(cost_usd("claude-sonnet-5-5", u2) - (1200 * 2 + 800 * 10 + 9000 * 0.1) / 1e6) < 1e-12
    check("cost from usage (cache read / write priced)", cost)

    def patch_single_call():
        td = Path(tempfile.mkdtemp(prefix="llm_once_")) / "city"
        td.mkdir(parents=True)
        (td / "spec.json").write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        fake = _FakeClient({"ops": [{"op": "street_width", "id": "main_street", "width": "lane"}], "notes": "narrow"})
        out = run_patch(td, "make main_street a lane", client=fake, write=True, use_static=True,
                        checker=lambda c, sp: (True, {"new_errors": [], "new_warnings": []}))
        assert len(fake.calls) == 1, "exactly one request"
        kw = fake.calls[0]
        assert kw["model"] == "claude-sonnet-5-5" and kw["system"][0]["cache_control"]["type"] == "ephemeral"
        assert kw["output_config"]["format"]["type"] == "json_schema"
        assert out["ok"] and out["freeze"] == "PASS", out
        sp = json.loads((td / "spec.json").read_text(encoding="utf-8"))
        assert pm._by_id(sp, "streets")["main_street"]["width_m"] == 2.6
        L = json.loads((td / "architect" / "api_ledger.json").read_text(encoding="utf-8"))
        assert L["calls"][0]["usd"] > 0 and L["calls"][0]["usage"]["cache_read_input_tokens"] == 9000
    check("patch: one request, Sonnet 5.5 default, cached system, freeze + write, ledger", patch_single_call)

    def patch_no_retry():
        td = Path(tempfile.mkdtemp(prefix="llm_once_")) / "city"
        td.mkdir(parents=True)
        (td / "spec.json").write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        fake = _FakeClient({"ops": [{"op": "street_width", "id": "main_street", "width": "lane"}], "notes": "x"})
        out = run_patch(td, "x", client=fake, write=True, use_static=True,
                        checker=lambda c, sp: (False, {"new_errors": ["S: floating entrance 0.9 m"], "new_warnings": []}))
        assert len(fake.calls) == 1, "static failure must not trigger a second LLM call"
        assert not out["ok"] and out["static"]["new_errors"] and "written" not in out
    check("patch: static-check failure returns diagnostics, zero retries, spec untouched", patch_no_retry)

    def opus_flag():
        td = Path(tempfile.mkdtemp(prefix="llm_once_")) / "city"
        td.mkdir(parents=True)
        (td / "spec.json").write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        fake = _FakeClient({"ops": [{"op": "building_group", "id": "R_shops", "height": "tall_3f"}], "notes": "x"})
        run_patch(td, "x", model_key="opus", client=fake, write=False, use_static=False)
        assert fake.calls[0]["model"] == "claude-opus-5-5"
    check("--model opus selects Claude Opus 5.5", opus_flag)

    def flat_blueprint():
        bp = {"zones": [{"id": "T_low", "rect": [0, 0.6, 1, 1], "kind": "terrace", "slope": "flat", "above": "ground"},
                        {"id": "T_top", "rect": [0.2, 0.0, 0.8, 0.6], "kind": "terrace", "slope": "terraced", "above": "T_low",
                         "edge": "stepped_terrace"},
                        {"id": "bad", "rect": [0.5, 0.5, 0.5, 0.5], "kind": "open"}],
              "network": [{"id": "main", "width": "street", "through": ["T_low.front@0.5", "T_top.center"]},
                          {"id": "ghost", "width": "lane", "through": ["nowhere.center", "x.center"]}],
              "buildings": [{"id": "R1", "zone": "T_top", "tissue_pattern": "contour_terrace", "height_class": "mid_2f",
                             "roof_form": "gable", "roof_pitch": "low", "plot_width": "medium", "count": 5},
                            {"id": "R2", "along": "main", "tissue_pattern": "row_shopfront", "height_class": "mid_2f",
                             "roof_form": "gable", "roof_pitch": "medium", "plot_width": "narrow", "side": "both"}],
              "vegetation": [{"id": "V1", "foliage": "cypress_spire", "points": ["T_top:0.1/0.5"], "tree_height": "medium"}],
              "landmarks": [{"id": "tower", "at": "T_top:0.5/0.3", "on_terrace": "T_top"}], "notes": "t"}
        ir, rep = blueprint_to_ir(bp, base)
        assert any("degenerate" in r for r in rep) and any("ghost" in r for r in rep), rep
        b2 = copy.deepcopy(cy.PRIM_BASE)
        b2["camera"] = {"anchors": [{"uv": [0.5, 0.9], "on": "T_low", "px": [1, 1]}]}
        spec = cy.compile_ir(ir, b2, P)
        tids = {t["id"] for t in spec["terraces"]}
        assert {"T_low", "T_top"} <= tids and "site" not in tids, f"root must be open ground, not a terrace: {tids}"
        assert {r["id"]: r for r in spec["building_rules"]}["R2"]["rule"] == "row"
    check("flat blueprint -> architect-ir/1 with deterministic repairs, compiles", flat_blueprint)

    def no_names():
        bad = [s[::-1] for s in ("ennadrag", "ayagodoh", "ottelanac", "ennazec", "egihsorih")]
        txt = Path(__file__).read_text(encoding="utf-8").lower()
        assert not [n for n in bad if n in txt]
    check("no painting-specific names", no_names)

    for name, ok, msg in res:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  -> {msg}" if msg else ""))
    print(f"llm_once self-test: {sum(r[1] for r in res)}/{len(res)} passed")
    return all(r[1] for r in res)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job", nargs="?", choices=["patch", "blueprint"])
    ap.add_argument("city", nargs="?")
    ap.add_argument("task", nargs="?", default="")
    ap.add_argument("--model", choices=sorted(MODELS), default="sonnet")
    ap.add_argument("--backend", choices=["api", "cli"], default="api",
                    help="api = Anthropic Messages API (needs credit); cli = Claude Code headless on the subscription")
    ap.add_argument("--check", action="store_true", help="patch: validate only, do not write spec.json")
    ap.add_argument("--write", action="store_true", help="blueprint: write the compiled spec when the static check passes")
    ap.add_argument("--init", action="store_true", help="blueprint: cold start - create a minimal base spec from the painting")
    ap.add_argument("--recompile", default="", help="blueprint: no model call - repair + compile a saved blueprint (raw .json or IR .yaml)")
    ap.add_argument("--no-reading", action="store_true",
                    help="blueprint --init: skip the reading pass (landmarks + camera anchors + gate); not for zero-touch runs")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.self_test:
        return 0 if self_test() else 1
    if not a.job or not a.city:
        ap.error("job and city are required (or --self-test)")
    if a.job == "patch":
        out = run_patch(a.city, a.task, a.model, write=not a.check, backend=a.backend)
    else:
        out = recompile(a.city, a.recompile, write=a.write) if a.recompile else \
            run_blueprint(a.city, a.model, write=a.write, backend=a.backend, init=a.init)
        # cold start: the flat blueprint has no landmark ids and no pixel anchors, so the painting camera cannot be
        # fitted. The reading pass adds both and gates the run (anchor count + camera-fit RMS); GATE FAIL = exit 7.
        if a.init and a.write and out.get("written") and not a.no_reading:
            import reading_pass as rp
            out["reading"] = {k: v for k, v in rp.run(a.city, a.model, a.backend).items() if k != "calls"}
            out["ok"] = bool(out["ok"] and out["reading"]["ok"])
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["ok"] else 7


if __name__ == "__main__":
    sys.exit(main())
