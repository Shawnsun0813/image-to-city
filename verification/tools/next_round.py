"""Iteration lock (迭代锁) — decide what the next round may touch. WORKFLOW v1.7 规则 4.

Reads every gate result for one city, ranks the deficits, and writes a round ticket that unlocks only the
layer(s) of the top 1-2 deficits. Everything that already passes is frozen (must stay PASS, no more work).

Ranking (generic, painting-independent):
  1. hard gates (compile / walk / fps) failing  -> only that, nothing else
  2. visual gate FAILs                           -> top 2, upstream layer first (structure > composition > rendering),
                                                    then by how far past the limit; blind review is FORBIDDEN
  3. visual gate passes                          -> latest blind review's issues (its own rank order), top 2;
                                                    if no review since the last render -> "run blind review"

Output: verification/harness/rounds/<city>/round-NN.json  (+ printed summary)
Then: fix -> rebuild -> visual_gate.py -> layer_guard.py -> (only if both PASS) blind review -> next_round.py again.

Usage: python verification/tools/next_round.py coldstart/<city> [--harness]
"""
import json, re, subprocess, sys, argparse, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTING = json.loads((ROOT / "verification/harness/routing.json").read_text(encoding="utf-8"))
ORDER = ROUTING["order"]
# task policy: "review_top3" (11-29, default) = tasks are the latest blind review's Top 3, all their layers unlocked;
# "upstream_first" (v1.8) = only the most upstream failing layer, top 1-2 items
POLICY = ROUTING.get("task_policy", "review_top3")


def jload(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return None


def hard_gates(city):
    b = city / "build"
    out = []
    ck = jload(b / "checks.json")
    out.append(("compile", "structure", ck is not None and not ck.get("errors"), f"{len(ck.get('errors', [])) if ck else '?'} errors"))
    wk = jload(b / "walk.json")
    out.append(("walk", "structure", bool(wk and wk.get("ok")), f"{len(wk.get('problems', [])) if wk else '?'} problems"))
    bn = jload(b / "bench.json")
    out.append(("fps", "rendering", bool(bn and bn.get("avg_fps", 0) >= 30), f"{bn.get('avg_fps') if bn else '?'} fps"))
    return out


import math

RATIO_FAMILIES = {"region_share", "dark_share", "bright_share", "contrast", "chroma"}   # delta = render/painting ratio, ideal 1
HIGHER_BETTER = {"value_layout": 1.0, "walk_depth": None}                          # ideal = 1.0 corr / >= limit metres
# everything else: delta is an absolute error, ideal 0 (median_value, region/block_position, skyline, walk_empty, block_share)


def _family(c):
    return c["id"].split(":")[0]


def distance(c):
    """Distance from the IDEAL value (direction-aware), used to judge whether a round improved a check.
    11-28 bug fix: the old excess-over-limit formula treated a ratio moving 0.30 -> 0.35 (towards 1.0) as worse."""
    v = float(c["delta"]); fam = _family(c)
    if fam in RATIO_FAMILIES:
        return abs(math.log(max(v, 1e-3)))
    if fam == "value_layout":
        return max(0.0, 1.0 - v)
    if fam == "walk_depth":
        lim = float(re.findall(r"\d*\.?\d+", str(c["limit"]).split("≥")[-1])[0])  # "p10 ≥3.5 m" -> 3.5
        return max(0.0, lim - v) / lim
    return abs(v)


def tolerance(c):
    fam = _family(c)
    if fam == "region_share":
        return math.log(2.0)
    if fam in RATIO_FAMILIES:
        lim = [float(x) for x in re.findall(r"\d*\.\d+|\d+", str(c["limit"]))]
        lo = lim[0] if lim else 0.7
        return abs(math.log(lo)) if lo < 1 else math.log(lo)
    if fam == "value_layout":
        return 0.5
    if fam == "walk_depth":
        return 0.25
    lim = re.findall(r"\d*\.?\d+", str(c["limit"]))
    return float(lim[-1]) if lim else 1.0


def severity(c):
    """How far past the tolerance (0 = at the limit), comparable across checks. Direction-aware."""
    try:
        return distance(c) / max(tolerance(c), 1e-3) - 1.0
    except Exception:
        return 0.0


def route_text(txt):
    """Keyword routing for reviews written before the structured JSON block existed. Upstream wins ties."""
    best, score = ORDER[0], -1
    for L in ORDER:
        s = sum(txt.count(k) for k in ROUTING["layers"][L]["review_keywords"])
        if s > score:
            best, score = L, s
    return best


def latest_review(city):
    revs = sorted((ROOT / "verification/reviews").glob(f"*{city.name}*.md"))
    if not revs:
        return None, []
    p = revs[-1]
    txt = p.read_text(encoding="utf-8")
    m = re.search(r"```json\s*(\{.*?\})\s*```", txt, re.S)
    if m:
        try:
            issues = json.loads(m.group(1)).get("issues", [])
            return p, [{"rank": i.get("rank", n + 1), "layer": i["layer"], "summary": i.get("summary", ""),
                        "prescription": i.get("prescription", ""), "source": "review-json"} for n, i in enumerate(issues)]
        except Exception:
            pass
    # fallback: split the Top-3 section on the 定位与现状 markers
    parts = re.split(r"\*\*定位与现状\*\*", txt)[1:]
    issues = []
    for n, part in enumerate(parts[:3]):
        body = part.split("**责任归属**")[0]
        issues.append({"rank": n + 1, "layer": route_text(body), "summary": " ".join(body.split())[:220],
                       "prescription": "", "source": "review-keywords (no JSON block; re-route by hand if wrong)"})
    return p, issues


def git_head():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city")
    ap.add_argument("--unlock", help="human directive: comma-separated layers to unlock in addition to the ticket's (recorded in the ticket)")
    ap.add_argument("--harness", action="store_true", help="harness round: shared infrastructure may change; holdout run becomes mandatory")
    a = ap.parse_args()
    city = Path(a.city).resolve()
    rel = city.relative_to(ROOT).as_posix()

    hg = hard_gates(city)
    vg = jload(city / "build/visual_gate.json")
    frozen = [f"{g[0]} ({g[3]})" for g in hg if g[2]]
    tasks, mode, review_allowed = [], "", False

    hard_fail = [g for g in hg if not g[2]]
    if hard_fail:
        mode = "hard-gate"
        tasks = [{"what": f"{g[0]} gate failing: {g[3]}", "layer": g[1], "source": "hard-gate"} for g in hard_fail][:2]
    elif vg is None:
        mode = "no-visual-gate"
        tasks = [{"what": "run verification/tools/visual_gate.py first", "layer": None, "source": "harness"}]
    elif POLICY == "review_top3" and latest_review(city)[1]:
        # 11-29 policy (Shixuan): the task list IS the latest blind review's Top 3, in its own rank order, and every layer
        # those issues name is unlocked together (structure + composition + rendering). Large structural edits are allowed.
        mode = "review-top3"
        rp, issues = latest_review(city)
        issues.sort(key=lambda i: i["rank"])
        fails = [c for c in vg["checks"] if c["status"] in ("FAIL", "WARN")]
        frozen += [c["id"] for c in vg["checks"] if c["status"] == "PASS"]
        for i in issues[:3]:
            tasks.append({"what": i["summary"], "prescription": i["prescription"], "layer": i["layer"],
                          "source": f"{rp.name} ({i['source']})",
                          "checks": [c["id"] for c in fails if c["layer"] == i["layer"]]})
        deferred = [f"{i['layer']}: {i['summary'][:60]}" for i in issues[3:]]
        review_allowed = vg["verdict"] == "PASS"
    elif vg["verdict"] == "FAIL":
        mode = "visual-gate"
        fails = [c for c in vg["checks"] if c["status"] == "FAIL"]
        frozen += [c["id"] for c in vg["checks"] if c["status"] == "PASS"]
        # group by (layer, check family) so 4 failing blocks of one family count as one task
        groups = {}
        for c in fails:
            fam = c["id"].split(":")[0]
            g = groups.setdefault((c["layer"], fam), {"layer": c["layer"], "family": fam, "checks": [], "sev": 0.0})
            g["checks"].append(c); g["sev"] = max(g["sev"], severity(c))
        ranked = sorted(groups.values(), key=lambda g: (ORDER.index(g["layer"]), -g["sev"]))
        top_layer = ranked[0]["layer"] if ranked else None
        for g in [g for g in ranked if g["layer"] == top_layer][:2]:
            tasks.append({"what": f"{g['family']}: " + "; ".join(c["hint"] for c in g["checks"][:4]),
                          "layer": g["layer"], "severity": round(g["sev"], 2), "source": "visual-gate",
                          "checks": [c["id"] for c in g["checks"]]})
        deferred = [f"{g['layer']}:{g['family']}" for g in ranked if not (g["layer"] == top_layer and g in [x for x in ranked if x["layer"] == top_layer][:2])]
    else:
        frozen += [c["id"] for c in vg["checks"] if c["status"] == "PASS"]
        rp, issues = latest_review(city)
        gate_t = (city / "build/visual_gate.json").stat().st_mtime
        if rp is None or rp.stat().st_mtime < gate_t:
            mode = "review-due"; review_allowed = True
            tasks = [{"what": "visual gate PASS -> spawn the blind review (city-reviewer) now", "layer": None, "source": "harness"}]
        else:
            mode = "review"
            # hard fallback: if the review reports ANY upstream (structure) issue, only that layer opens this round;
            # downstream layers may not paper over it with camera or shader tweaks
            issues.sort(key=lambda i: (ORDER.index(i["layer"]) if i["layer"] in ORDER else 9, i["rank"]))
            top_layer = issues[0]["layer"] if issues else None
            pick = [i for i in issues if i["layer"] == top_layer][:2]
            tasks = [{"what": i["summary"], "prescription": i["prescription"], "layer": i["layer"],
                      "source": f"{rp.name} ({i['source']})"} for i in pick]
            deferred = [f"{i['layer']}: {i['summary'][:60]}" for i in issues if i not in pick]

    unlocked = sorted({t["layer"] for t in tasks if t.get("layer")}, key=ORDER.index)
    # 11-29 (Shixuan): the painting layer is never blocked behind structure gates; it is unlocked in every round
    if ROUTING.get("painting_layer_always_unlocked", True) and unlocked and "rendering" not in unlocked:
        unlocked = sorted(set(unlocked) | {"rendering"}, key=ORDER.index)
    human_unlock = [x.strip() for x in (a.unlock or "").split(",") if x.strip() in ORDER]
    if human_unlock:
        unlocked = sorted(set(unlocked) | set(human_unlock), key=ORDER.index)
    allow = {"spec_keys": [], "files": [], "code_functions": []}
    for L in unlocked:
        for k in allow:
            allow[k] += ROUTING["layers"][L][k]
    for t in tasks:
        if t.get("layer"):
            t["capability_check"] = ("Can this be fixed with parameters of an existing primitive in coldstart/PRIMITIVES.md? "
                                     "YES -> change spec only. NO -> upgrade the generic primitive first (no city names / object ids in code), "
                                     "register it in PRIMITIVES.md, then rebuild this city.")

    rdir = ROOT / "verification/harness/rounds" / city.name
    rdir.mkdir(parents=True, exist_ok=True)
    n = len(list(rdir.glob("round-*.json"))) + 1
    ticket = {
        "schema": "round_ticket/1", "city": rel, "round": n,
        "created": datetime.datetime.now().isoformat(timespec="minutes"),
        "base_commit": git_head(), "mode": mode,
        "tasks": tasks, "unlocked_layers": unlocked, "allow": allow,
        "frozen": frozen, "deferred": locals().get("deferred", []),
        "gate_before": {c["id"]: {"status": c["status"], "delta": c["delta"]} for c in (vg or {}).get("checks", [])},
        "monotonic_lock": "round is rolled back if any frozen check goes PASS->FAIL, or the unlocked checks do not improve by >=15 %",
        "blind_review_allowed": review_allowed,
        "harness_change": a.harness,
        "human_unlock": human_unlock,
        "holdout_required": a.harness,
        "exit": ["rebuild (compile -> walk -> capture)", "visual_gate.py PASS (or the unlocked checks improved and no frozen check regressed)",
                 "layer_guard.py PASS", "only then: blind review", "next_round.py again"],
    }
    out = rdir / f"round-{n:02d}.json"
    out.write_text(json.dumps(ticket, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[next_round] {city.name} round {n} · mode={mode} · unlocked={unlocked or '-'} · review allowed={review_allowed}")
    for t in tasks:
        print(f"  -> [{t.get('layer') or '-'}] {t['what'][:160]}")
    if ticket["deferred"]:
        print(f"  deferred (not this round): {ticket['deferred']}")
    print(f"  frozen: {len(frozen)} passing checks · ticket {out.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
