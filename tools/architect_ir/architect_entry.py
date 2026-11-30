"""Architect agent entry (structure layer ①): the only allowed path from painting to structural spec fields.

  Draft Y0.yaml  ->  at most 2 visual-symbolic reflection rounds (painting + schematic sheet + current YAML)
                 ->  compile_yaml.py (deterministic) -> <city>/spec.json

  python tools/architect_ir/architect_entry.py coldstart/<city> [--rounds 2] [--tasks tasks.md] [--reuse-y0]
  python tools/architect_ir/architect_entry.py --self-test           # whole flow with a scripted stand-in agent

The agent is called through evolve/lib.claude when available (budget fuse, deny rules, process-tree kill);
callers such as the inner loop can pass their own `agent(role, prompt, allowed) -> {"ok", "text", "usd"}`.
"""
from __future__ import annotations

import argparse
import datetime
import json
import shutil
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import compile_yaml as cy          # noqa: E402
import render_schematic as rs      # noqa: E402

MAX_ROUNDS = 2
DEFAULT_ROUNDS = 0   # M1 economics (SCOPE v2.0): no reflection rounds by default; static-check diagnostics instead


def default_agent(logdir: Path):
    sys.path.insert(0, str(ROOT / "evolve"))
    import lib                                         # noqa: E402

    def call(role, prompt, allowed):
        return lib.claude(role, prompt, lib.CFG["budget_usd"]["generator_round"], lib.CFG["time_limit_min"]["generator_round"],
                          allowed, deny=["Write(**/spec.json)", "Edit(**/spec.json)", "Read(verification/reviews/**)",
                                         "Read(evolve/runs/**)"], logdir=logdir)
    return call


def keep_ids(base):
    ids = {a.get("on") for a in (base.get("camera", {}) or {}).get("anchors", []) if a.get("on")}
    ids |= {lm.get("on") for lm in base.get("landmarks", []) if lm.get("on")}
    ids |= {c.get("terrace") for c in (base.get("diagram", {}) or {}).get("contours", []) if c.get("terrace")}
    return sorted(i for i in ids if i)


def fill(tpl, **kw):
    for k, v in kw.items():
        tpl = tpl.replace("{{" + k + "}}", str(v))
    return tpl


def check(ir_path, base_path):
    try:
        cy.compile_file(ir_path, base_path)
        return True, "OK"
    except cy.IRError as e:
        return False, f"{type(e).__name__}: {e}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def run(city: Path, rounds=DEFAULT_ROUNDS, agent=None, tasks_text="", reuse_y0=False, logdir=None, write_spec=True, checker=None):
    city = Path(city)
    rel = city.resolve().relative_to(ROOT).as_posix() if city.resolve().is_relative_to(ROOT) else city.as_posix()
    rounds = max(0, min(int(rounds), MAX_ROUNDS))
    adir = city / "architect"
    adir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    spec_path = city / "spec.json"
    base_path = adir / f"base_spec_{stamp}.json"           # frozen copy: colours, camera, ridges, landmarks
    shutil.copy2(spec_path, base_path)
    base = json.loads(base_path.read_text(encoding="utf-8"))
    painting = city / base.get("painting", {}).get("file", "painting.jpg")
    layout = city / "build" / "layout.json"
    agent = agent or default_agent(logdir or adir / "logs")
    allowed = ["Read", "Glob", f"Write({rel}/architect/**)", f"Edit({rel}/architect/**)",
               "Bash(python tools/architect_ir/compile_yaml.py*)", f"Bash(python coldstart/tools/compile_city.py {rel} --raycast*)"]
    common = dict(PAINTING=painting.as_posix(), BASE=base_path.as_posix(), CITY=rel, KEEP_IDS=keep_ids(base) or "(none)",
                  SIZE="x".join(str(x) for x in base.get("painting", {}).get("size_px", ["?", "?"])),
                  TASKS=tasks_text.strip() or "- (none given: read the painting)")
    log = {"city": rel, "stamp": stamp, "base": base_path.as_posix(), "rounds": [], "usd": 0.0}

    # ---- draft Y0 (or continue from the last accepted IR of this run: architect/latest.yaml)
    y0 = adir / "Y0.yaml"
    latest = adir / "latest.yaml"
    if reuse_y0 and latest.exists() and check(latest, base_path)[0]:
        shutil.copy2(latest, y0)
        log["rounds"].append({"step": "draft", "reused": latest.as_posix()})
    elif not (reuse_y0 and y0.exists() and check(y0, base_path)[0]):
        prompt = fill((HERE / "prompts/draft.md").read_text(encoding="utf-8"), OUT=y0.as_posix(), **common)
        for attempt in range(2):
            r = agent("architect_draft", prompt, allowed)
            log["usd"] += float(r.get("usd", 0.0))
            ok, msg = check(y0, base_path) if y0.exists() else (False, "Y0.yaml was not written")
            log["rounds"].append({"step": "draft", "attempt": attempt + 1, "valid": ok, "check": msg})
            if ok:
                break
            prompt += f"\n\n## Your previous attempt failed validation\n{msg}\nFix `{y0.as_posix()}` and validate again."
        if not check(y0, base_path)[0]:
            log["result"] = "FAIL: no valid Y0"
            (adir / f"ARCH_LOG_{stamp}.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
            return log

    # ---- reflection rounds
    cur = y0
    for k in range(1, rounds + 1):
        sheet = adir / f"compare_Y{k - 1}.png"
        rs.render(cur, base_path, sheet, painting, layout)
        nxt = adir / f"Y{k}.yaml"
        prompt = fill((HERE / "prompts/reflect.md").read_text(encoding="utf-8"), ROUND=k, MAX=rounds,
                      COMPARE=sheet.as_posix(), CURRENT=cur.as_posix(), OUT=nxt.as_posix(), **common)
        r = agent(f"architect_reflect_{k}", prompt, allowed)
        log["usd"] += float(r.get("usd", 0.0))
        said_no_change = (r.get("text") or "").strip().splitlines()[-1:] == ["NO_CHANGE"]
        if not nxt.exists():
            log["rounds"].append({"step": f"reflect_{k}", "sheet": sheet.as_posix(), "no_change": True})
            if said_no_change:
                break
            continue
        ok, msg = check(nxt, base_path)
        log["rounds"].append({"step": f"reflect_{k}", "sheet": sheet.as_posix(), "valid": ok, "check": msg})
        if ok:
            cur = nxt
    # ---- static compiler pre-check (no game engine) before final submission; problems go back to the Architect
    import patch_mode as pm
    chk = checker or pm.static_check
    for fix in range(2):
        ok_s, rep = chk(city, cy.compile_file(cur, base_path))
        log["rounds"].append({"step": f"static_check_{fix + 1}", "ok": ok_s, "new_errors": rep.get("new_errors", []),
                              "new_warnings": rep.get("new_warnings", [])})
        if ok_s:
            break
        fixed = adir / f"{cur.stem}_fix{fix + 1}.yaml"
        msg = "\n".join([f"- ERROR {m}" for m in rep.get("new_errors", [])] + [f"- WARNING {m}" for m in rep.get("new_warnings", [])])
        prompt = fill((HERE / "prompts/reflect.md").read_text(encoding="utf-8"), ROUND="fix", MAX=rounds,
                      COMPARE=(adir / f"compare_{cur.stem}.png").as_posix(), CURRENT=cur.as_posix(), OUT=fixed.as_posix(), **common)
        prompt += ("\n\n## The city compiler (static check) rejected this IR - fix it in this same round\n" + msg +
                   f"\nWrite the corrected YAML to `{fixed.as_posix()}`.")
        r = agent("architect_static_fix", prompt, allowed)
        log["usd"] += float(r.get("usd", 0.0))
        if fixed.exists() and check(fixed, base_path)[0]:
            cur = fixed
    else:
        ok_s = chk(city, cy.compile_file(cur, base_path))[0]
    if not ok_s:
        log["result"] = "FAIL: static compiler check"
        (adir / f"ARCH_LOG_{stamp}.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
        return log
    final_sheet = adir / f"compare_{cur.stem}_final.png"
    rs.render(cur, base_path, final_sheet, painting, layout)

    # ---- deterministic compile into the city spec
    if write_spec:
        cy.compile_file(cur, base_path, spec_path)
        shutil.copy2(cur, latest)
    log.update(result="OK", final_ir=cur.as_posix(), final_sheet=final_sheet.as_posix(), wrote_spec=bool(write_spec))
    (adir / f"ARCH_LOG_{stamp}.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    return log


# ---------------------------------------------------------------- self-test with a scripted stand-in agent
def self_test():
    from PIL import Image
    import tempfile
    td = Path(tempfile.mkdtemp(prefix="architect_ir_selftest_")) / "city"   # fresh folder each run: nothing is ever deleted
    (td / "build").mkdir(parents=True)
    (td / "spec.json").write_text(json.dumps(cy.SAMPLE_BASE, ensure_ascii=False), encoding="utf-8")
    cam = {"eye": [0.0, 14.0, 70.0], "yaw": 0.0, "pitch": -0.25, "fov": 55.0, "cy_offset": 0.0, "size_px": [800, 600]}
    (td / "build" / "layout.json").write_text(json.dumps({"camera": cam}), encoding="utf-8")
    Image.new("RGB", (800, 600), (200, 200, 200)).save(td / "painting.jpg")
    calls = []

    def fake(role, prompt, allowed):
        calls.append(role)
        out = prompt.split("Write the file `")[1].split("`")[0] if role == "architect_draft" else \
            prompt.split("write the corrected YAML to `")[1].split("`")[0]
        if role == "architect_draft":
            bad = cy.SAMPLE_IR.replace("roof_pitch: low", "roof_pitch: super_low") if len(calls) == 1 else cy.SAMPLE_IR
            Path(out).write_text(bad, encoding="utf-8")       # first draft is invalid on purpose: must be retried
            return {"ok": True, "text": "draft", "usd": 0.0}
        if role == "architect_reflect_1":
            Path(out).write_text(cy.SAMPLE_IR.replace("canopy_density: dense", "canopy_density: medium"), encoding="utf-8")
            return {"ok": True, "text": "changed tree density", "usd": 0.0}
        return {"ok": True, "text": "looks right\nNO_CHANGE", "usd": 0.0}

    log = run(td, rounds=2, agent=fake, checker=lambda c, sp: (True, {"new_errors": [], "new_warnings": []}))
    spec = json.loads((td / "spec.json").read_text(encoding="utf-8"))
    checks = [
        ("draft retried after a validation failure", calls[:2] == ["architect_draft", "architect_draft"]),
        ("reflection stops at NO_CHANGE within 2 rounds", calls[2:] == ["architect_reflect_1", "architect_reflect_2"]),
        ("final IR is Y1", log.get("final_ir", "").endswith("Y1.yaml")),
        ("spec compiled from the final IR", spec["architect_ir"]["source"].endswith("Y1.yaml")
         and {v["id"]: v for v in spec["vegetation"]}["V_orchard"]["target_screen_coverage"] == 0.5),
        ("rendering fields untouched", spec["palette"] == cy.SAMPLE_BASE["palette"] and spec["style"] == cy.SAMPLE_BASE["style"]),
        ("comparison sheets written", all(Path(r["sheet"]).exists() for r in log["rounds"] if "sheet" in r)),
    ]
    # static compiler pre-check: an error must be sent back and fixed before submission
    td2 = Path(tempfile.mkdtemp(prefix="architect_ir_selftest_static_")) / "city"
    (td2 / "build").mkdir(parents=True)
    (td2 / "spec.json").write_text(json.dumps(cy.SAMPLE_BASE, ensure_ascii=False), encoding="utf-8")
    (td2 / "build" / "layout.json").write_text(json.dumps({"camera": cam}), encoding="utf-8")
    Image.new("RGB", (800, 600), (200, 200, 200)).save(td2 / "painting.jpg")
    seen = []

    def fake2(role, prompt, allowed):
        seen.append((role, prompt))
        if role == "architect_draft":
            out = prompt.split("Write the file `")[1].split("`")[0]
            Path(out).write_text(cy.SAMPLE_IR, encoding="utf-8")
        elif role == "architect_static_fix":
            out = prompt.split("Write the corrected YAML to `")[-1].split("`")[0]
            Path(out).write_text(cy.SAMPLE_IR.replace("canopy_density: dense", "canopy_density: sparse"), encoding="utf-8")
        return {"ok": True, "text": "NO_CHANGE", "usd": 0.0}

    def checker2(c, sp):
        dens = {v["id"]: v for v in sp["vegetation"]}["V_orchard"]["target_screen_coverage"]
        bad = dens > 0.3
        return (not bad), {"new_errors": ["street S_x: unreachable route"] if bad else [], "new_warnings": []}
    log2 = run(td2, rounds=1, agent=fake2, checker=checker2)
    checks += [("static check error sent back to the Architect and fixed before submission",
                log2.get("result") == "OK" and any(r == "architect_static_fix" and "unreachable route" in p for r, p in seen)
                and log2.get("final_ir", "").endswith("_fix1.yaml"))]
    for name, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    print(f"architect_entry self-test: {sum(c[1] for c in checks)}/{len(checks)} passed   (scratch: {td})")
    return all(c[1] for c in checks)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city", nargs="?")
    ap.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS)
    ap.add_argument("--tasks", help="markdown file with the reviewer's structural problems")
    ap.add_argument("--reuse-y0", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.self_test:
        return 0 if self_test() else 1
    if not a.city:
        ap.error("city directory required (or --self-test)")
    tasks = Path(a.tasks).read_text(encoding="utf-8") if a.tasks else ""
    log = run(Path(a.city), a.rounds, tasks_text=tasks, reuse_y0=a.reuse_y0)
    print(json.dumps({k: log[k] for k in ("result", "final_ir", "usd") if k in log}, ensure_ascii=False))
    return 0 if log.get("result") == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
