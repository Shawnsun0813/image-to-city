"""Inner loop (内循环): repair ONE city for N locked rounds, then score it. LOCKED for the meta-agent.

round = next_round.py ticket -> Generator (fresh session, spec-only, ticket scope) -> rebuild -> visual gate -> layer guard
end   = independent blind review (fresh session)

Usage (standalone): python evolve/inner_loop.py coldstart/<city> [--rounds 2] [--no-review]
"""
import json, sys, time, argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import lib  # noqa: E402
from lib import ROOT, CFG, log, run, jload, git  # noqa: E402


def latest_ticket(city: Path):
    d = ROOT / "verification/harness/rounds" / city.name
    return max(d.glob("round-*.json"), default=None)


def generator_round(city: Path, logdir: Path, holdout=False):
    rel = city.relative_to(ROOT).as_posix()
    run([sys.executable, "verification/tools/next_round.py", rel], 120, out=logdir / f"{city.name}_next_round.log")
    tp = latest_ticket(city)
    t = jload(tp, {})
    if t.get("mode") == "review-due":
        log(f"  {city.name}: gate PASS -> intermediate blind review to get the next tasks")
        lib.review(city, logdir, "inner", out_dir=(lib.VAULT / "reviews") if holdout else None)
        run([sys.executable, "verification/tools/next_round.py", rel], 120)
        t = jload(latest_ticket(city), {})
    if not t.get("unlocked_layers"):
        log(f"  {city.name}: nothing unlocked (mode={t.get('mode')}) -> skip generator")
        return t
    prompt = (ROOT / "evolve/prompts/generator.md").read_text(encoding="utf-8")
    prompt = prompt.replace("{{CITY}}", rel).replace("{{TICKET}}", json.dumps(t, ensure_ascii=False, indent=1))
    before = git("rev-parse", "HEAD")
    allowed = ["Read", "Glob", "Grep", f"Edit({rel}/spec.json)", f"Edit({rel}/reading.md)", f"Edit({rel}/LOG.md)",
               f"Write({rel}/LOG.md)", f"Write({rel}/reading.md)",
               f"Bash(python coldstart/tools/compile_city.py {rel}*)"]
    lib.claude(f"generator_{city.name}", prompt, CFG["budget_usd"]["generator_round"], CFG["time_limit_min"]["generator_round"],
               allowed, logdir=logdir)
    # belt and braces: anything changed outside the city folder is stashed away (kept, never deleted)
    stray = [f for f in git("diff", "--name-only", before).split("\n") if f and not f.startswith(rel + "/")]
    if stray:
        log(f"  [guard] generator touched files outside {rel}: {stray} -> stashed")
        git("stash", "push", "-m", f"evolve-stray-{int(time.time())}", "--", *stray)
    return t


def run_inner(city: Path, rounds: int, logdir: Path, tag: str, review=True, holdout=False):
    t0 = time.time()
    usd0 = lib.ledger()["total_usd"]
    hist = []
    m = lib.build_city(city, logdir)
    hist.append(m)
    log(f"  {city.name} build 0: compile={m['compile_ok']} walk={m.get('walk_ok')} gate={m.get('gate')} ({m.get('gate_fails')} fails)")
    for r in range(1, rounds + 1):
        if lib.budget_left() < CFG["budget_usd"]["generator_round"]:
            log("  [fuse] budget exhausted inside inner loop"); break
        t = generator_round(city, logdir, holdout)
        if not t.get("unlocked_layers"):
            break
        rc, txt, _ = run([sys.executable, "verification/tools/layer_guard.py", city.relative_to(ROOT).as_posix()], 120,
                         out=logdir / f"{city.name}_guard_r{r}.log")
        m = lib.build_city(city, logdir)
        m["layer_guard"] = "PASS" if rc == 0 else "FAIL"
        hist.append(m)
        log(f"  {city.name} build {r}: compile={m['compile_ok']} walk={m.get('walk_ok')} gate={m.get('gate')} "
            f"({m.get('gate_fails')} fails) guard={m['layer_guard']}")
    score, issues, rpath = (None, [], None)
    if review and hist[-1].get("capture_ok"):
        score, issues, rpath = lib.review(city, logdir, tag, out_dir=(lib.VAULT / "reviews") if holdout else None)
        log(f"  {city.name} blind review: {score}")
    return {"city": city.relative_to(ROOT).as_posix(), "score": score, "issues": issues,
            "review": str(rpath.relative_to(ROOT)).replace("\\", "/") if rpath and not holdout else None,
            "final": hist[-1], "builds": len(hist), "usd": round(lib.ledger()["total_usd"] - usd0, 2),
            "minutes": round((time.time() - t0) / 60, 1)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("city")
    ap.add_argument("--rounds", type=int, default=CFG["inner_rounds"])
    ap.add_argument("--no-review", action="store_true")
    a = ap.parse_args()
    lib.freeze_evaluators()
    rd = ROOT / "evolve/runs" / time.strftime("%Y%m%d-%H%M%S-inner")
    lib.set_log(rd / "loop.log")
    res = run_inner((ROOT / a.city).resolve(), a.rounds, rd, "inner", review=not a.no_review)
    print(json.dumps(res, ensure_ascii=False, indent=1))
