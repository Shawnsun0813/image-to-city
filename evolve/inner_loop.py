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


sys.path.insert(0, str(ROOT / "verification/tools"))
from next_round import distance  # noqa: E402

SPEC_FILES = ("spec.json", "reading.md", "LOG.md", "architect/latest.yaml", "architect/Y0.yaml")


def architect_round(city: Path, t: dict, logdir: Path, last_rollback=None):
    """Stage-2 rule (Shixuan 11-29): structure-layer tasks go ONLY through the Architect IR path:
    Y0 draft (or last accepted IR of this run) -> <= 2 visual-symbolic reflection rounds -> deterministic compile."""
    sys.path.insert(0, str(ROOT / "tools/architect_ir"))
    import architect_entry  # noqa: E402
    tasks = [x for x in t.get("tasks", []) if x.get("layer") == "structure"]
    text = "\n".join(f"- {x.get('what', '')} -> {x.get('prescription', '')}" for x in tasks)
    if last_rollback:
        text += ("\n\n## Your previous attempt this run was ROLLED BACK by the monotonic lock\n"
                 f"- why: {'; '.join(last_rollback['why'])}\n"
                 f"- the rejected attempt is kept in {last_rollback['kept_in']} (spec.json, architect/*): do not resubmit it "
                 "unchanged; keep its useful moves and avoid the side effects listed above (protect checks that passed).")
    ac = CFG.get("architect_ir", {})

    def agent(role, prompt, allowed):
        return lib.claude(f"{role}_{city.name}", prompt, ac.get("budget_usd_per_call", CFG["budget_usd"]["generator_round"]),
                          ac.get("time_limit_min_per_call", CFG["time_limit_min"]["generator_round"]), allowed, logdir=logdir,
                          deny=["Write(**/spec.json)", "Edit(**/spec.json)"])
    res = architect_entry.run(city, rounds=ac.get("reflect_rounds", 2), agent=agent, tasks_text=text, reuse_y0=True,
                              logdir=logdir)
    log(f"  [architect] {city.name}: {res.get('result')} final={Path(res.get('final_ir', '-')).name} "
        f"steps={[r.get('step') for r in res.get('rounds', [])]} ${res.get('usd', 0):.2f}")
    return res


def changed_layers(before_spec: dict, after_spec: dict):
    """Which layers' fields changed this round (field-level ownership: colour fields belong to rendering)."""
    sys.path.insert(0, str(ROOT / "verification/tools"))
    import layer_guard as lg  # noqa: E402
    layers = set()
    for path, top, leaf, a, b in lg.diff_leaves(before_spec, after_spec):
        layers.add("rendering" if lg.is_colour_field(leaf, a, b) else (lg.owner_of("spec_keys", top) or "structure"))
    return layers


def monotonic_check(city: Path, t: dict, m: dict, before_spec=None, after_spec=None, patch_log=None):
    """11-29 layer-separated rule (Shixuan): each changed layer is judged ONLY on its own metrics.
    structure   -> compiler PASS, walk PASS, physical scale PASS, local edit kept (patch freeze)
    composition -> its gate checks (region position, skyline, value layout, walk depth) not further from the painting
    rendering   -> its gate checks (darks, brights, median, contrast, chroma) not further from the painting
    A structure patch is never rolled back because of a painting-layer (or composition) visual metric."""
    sys.path.insert(0, str(ROOT / "verification/tools"))
    import layer_eval  # noqa: E402
    why = []
    layers = changed_layers(before_spec, after_spec) if before_spec is not None and after_spec is not None else set(t.get("unlocked_layers", []))
    t["_changed_layers"] = sorted(layers)
    if "structure" in layers or not layers:
        ev = layer_eval.run(city, patch_log)["structure"]
        for k in ("compile", "walk", "physical_scale", "local_edit_kept"):
            if not ev[k]:
                why.append(f"structure: {k} failed ({ev['details']})")
    g = jload(city / "build/visual_gate.json", {})
    now = {c["id"]: c for c in g.get("checks", [])}
    before = t.get("gate_before", {})
    t["_last_detail"] = {}
    for layer in ("composition", "rendering"):
        if layer not in layers:
            continue
        ids = [i for i, c in now.items() if c.get("layer") == layer and i in before]
        b = sum(distance({"id": i, "limit": now[i]["limit"], "delta": before[i]["delta"]}) for i in ids)
        a = sum(distance(now[i]) for i in ids)
        t["_last_detail"][layer] = {"before": round(b, 3), "after": round(a, 3)}
        if ids and a > b + 1e-6:
            why.append(f"{layer}: its own gate checks moved away from the painting ({b:.3f} -> {a:.3f})")
    return why


def latest_ticket(city: Path):
    d = ROOT / "verification/harness/rounds" / city.name
    return max(d.glob("round-*.json"), default=None)


def generator_round(city: Path, logdir: Path, holdout=False, last_rollback=None):
    rel = city.relative_to(ROOT).as_posix()
    run([sys.executable, "verification/tools/next_round.py", rel], 120, out=logdir / f"{city.name}_next_round.log")
    tp = latest_ticket(city)
    t = jload(tp, {})
    if t.get("mode") == "review-due":
        log(f"  {city.name}: gate PASS -> intermediate blind review to get the next tasks")
        lib.review(city, logdir, "inner", out_dir=(lib.VAULT / "reviews") if holdout else None, n=CFG.get("reviews_inner", 1))
        run([sys.executable, "verification/tools/next_round.py", rel], 120)
        t = jload(latest_ticket(city), {})
    if not t.get("unlocked_layers"):
        log(f"  {city.name}: nothing unlocked (mode={t.get('mode')}) -> skip generator")
        return t
    before = lib.worktree_fingerprint()   # content hashes of every dirty file BEFORE the session (not HEAD)
    t_gen = t
    if CFG.get("architect_ir", {}).get("enabled") and "structure" in t.get("unlocked_layers", []):
        architect_round(city, t, logdir, last_rollback)
        # the generator keeps only the downstream layers; structure fields were just compiled from the Architect IR
        t_gen = {**t, "unlocked_layers": [x for x in t["unlocked_layers"] if x != "structure"],
                 "tasks": [x for x in t.get("tasks", []) if x.get("layer") != "structure"],
                 "architect_note": "Structure fields (terraces, water, no_build_zones, streets, building_rules, vegetation, "
                                   "landmark positions) were rewritten this round by the Architect IR "
                                   f"({rel}/architect/latest.yaml). Do not edit them."}
        if not t_gen["unlocked_layers"] or not t_gen["tasks"]:
            log(f"  {city.name}: only structure tasks this round -> Architect only, no spec generator")
            return t
    prompt = (ROOT / "evolve/prompts/generator.md").read_text(encoding="utf-8")
    prompt = prompt.replace("{{CITY}}", rel).replace("{{TICKET}}", json.dumps(t_gen, ensure_ascii=False, indent=1))
    allowed = ["Read", "Glob", "Grep", f"Edit({rel}/spec.json)", f"Edit({rel}/reading.md)", f"Edit({rel}/LOG.md)",
               f"Write({rel}/LOG.md)", f"Write({rel}/reading.md)",
               f"Bash(python coldstart/tools/compile_city.py {rel}*)"]
    lib.claude(f"generator_{city.name}", prompt, CFG["budget_usd"]["generator_round"], CFG["time_limit_min"]["generator_round"],
               allowed, logdir=logdir)
    # belt and braces: anything changed outside the city folder is stashed away (kept, never deleted)
    after = lib.worktree_fingerprint()
    # only files this session actually changed; build artefacts the driver regenerates are not edits
    stray = [f for f, h in after.items() if before.get(f) != h and not f.startswith(rel + "/") and "/build/" not in f
             and not f.startswith(("evolve/runs/", "verification/reviews/", "verification/harness/rounds/"))]
    if stray:
        log(f"  [guard] generator touched files outside {rel}: {stray} -> stashed")
        git("stash", "push", "-m", f"evolve-stray-{int(time.time())}", "--", *stray)
    return t


def run_inner(city: Path, rounds: int, logdir: Path, tag: str, review=True, holdout=False):
    t0 = time.time()
    usd0 = lib.ledger()["total_usd"]
    hist = []
    last_rollback = None
    # each evaluation starts from the snapshot spec: the Architect drafts afresh (old IR files moved aside, not deleted)
    for prior in (city / "architect/latest.yaml", city / "architect/Y0.yaml"):
        if prior.exists():
            aside = logdir / f"{city.name}_architect_prior_{prior.stem}_{int(t0)}.yaml"
            aside.parent.mkdir(parents=True, exist_ok=True)
            prior.replace(aside)
    m = lib.build_city(city, logdir)
    hist.append(m)
    log(f"  {city.name} build 0: compile={m['compile_ok']} walk={m.get('walk_ok')} gate={m.get('gate')} ({m.get('gate_fails')} fails)")
    for r in range(1, rounds + 1):
        if lib.budget_left() < CFG["budget_usd"]["generator_round"]:
            log("  [fuse] budget exhausted inside inner loop"); break
        snap = {f: (city / f).read_text(encoding="utf-8") for f in SPEC_FILES if (city / f).exists()}
        for af in ("architect/latest.yaml", "architect/Y0.yaml"):
            if not (city / af).exists():
                snap[af] = None      # created this round: set aside again on rollback (next round drafts afresh)
        t = generator_round(city, logdir, holdout, last_rollback)
        if not t.get("unlocked_layers"):
            break
        rc, txt, _ = run([sys.executable, "verification/tools/layer_guard.py", city.relative_to(ROOT).as_posix()], 120,
                         out=logdir / f"{city.name}_guard_r{r}.log")
        m = lib.build_city(city, logdir)
        m["layer_guard"] = "PASS" if rc == 0 else "FAIL"
        before_spec = json.loads(snap["spec.json"]) if "spec.json" in snap else None
        after_spec = jload(city / "spec.json", None)
        why = monotonic_check(city, t, m, before_spec, after_spec) + ([] if rc == 0 else ["layer guard FAIL (edited outside the ticket)"])
        if why:
            # monotonic lock: keep the failed attempt for the record, restore the pre-round files, rebuild
            keep = logdir / f"rejected_{city.name}_r{r}"
            keep.mkdir(parents=True, exist_ok=True)
            for f, txt in snap.items():
                if (city / f).exists():
                    (keep / f).parent.mkdir(parents=True, exist_ok=True)
                    (keep / f).write_text((city / f).read_text(encoding="utf-8"), encoding="utf-8")
                if txt is None:
                    if (city / f).exists():                       # move aside, never delete
                        (city / f).replace(keep / (f.replace("/", "_") + ".created_this_round"))
                else:
                    (city / f).write_text(txt, encoding="utf-8")
            with open(city / "LOG.md", "a", encoding="utf-8") as fh:
                fh.write(f"\n- round {r} rolled back by monotonic lock: {'; '.join(why)} (attempt kept in {keep.relative_to(ROOT).as_posix()})\n")
            log(f"  [monotonic lock] {city.name} round {r} rolled back: {'; '.join(why)}")
            m = lib.build_city(city, logdir)
            m["layer_guard"] = "PASS" if rc == 0 else "FAIL"
            m["rolled_back"] = why
            last_rollback = {"why": why, "kept_in": keep.relative_to(ROOT).as_posix()}
            m["rollback_detail"] = {"round": r, "kept_in": keep.relative_to(ROOT).as_posix(), "checks": t.get("_last_detail", {}),
                                    "tasks": [x.get("what", "")[:160] for x in t.get("tasks", [])]}
        hist.append(m)
        log(f"  {city.name} build {r}: compile={m['compile_ok']} walk={m.get('walk_ok')} gate={m.get('gate')} "
            f"({m.get('gate_fails')} fails) guard={m.get('layer_guard')}" + (" ROLLED BACK" if m.get("rolled_back") else ""))
    score, issues, rpath = (None, [], None)
    if review and hist[-1].get("capture_ok"):
        score, issues, rpath = lib.review(city, logdir, tag, out_dir=(lib.VAULT / "reviews") if holdout else None,
                                          n=CFG.get("reviews_final", CFG.get("reviews_per_city", 1)))
        log(f"  {city.name} blind review: {score}")
    gen_rounds = len(hist) - 1
    rb = [h["rollback_detail"] for h in hist if h.get("rollback_detail")]
    return {"city": city.relative_to(ROOT).as_posix(), "score": score, "issues": issues,
            "generator_rounds": gen_rounds, "rollbacks": len(rb), "rollback_details": rb,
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
