"""Outer loop (外循环): evolve the generic harness. LOCKED for the meta-agent.

Run it inside the dedicated worktree (see WORKFLOW v1.8), never in the main checkout:
    git worktree add ../12_Image_to_City-evolve -b evolve/base main
    cd ../12_Image_to_City-evolve && python evolve/evolve_loop.py [--rounds 5]

Per round k (branches only; nothing is ever reset or deleted):
  1 Execute+Evaluate  baseline on evolve/base once: dev cities (inner loop) + holdout cold start, all scored
  2 Diagnose+Propose  Meta-Agent (fresh session) on branch evolve/rKK makes ONE generic patch
  3 Check             locked files / locked camera+walk functions / painting tokens / patch size -> auto-reject
  4 Re-evaluate       same eval set, same frozen evaluators, dev specs restored to the snapshot
  5 Retain/Rollback   retain -> cherry-pick the patch commit onto evolve/base; else keep branch as evolve/rejected-rKK
  archive -> .evolve/archive.jsonl (+ copy committed on each branch); fuse: budget, max rounds, 3 rounds without gain
"""
import json, sys, time, shutil, argparse, datetime, re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import lib  # noqa: E402
from lib import ROOT, CFG, log, git, jload  # noqa: E402
from inner_loop import run_inner  # noqa: E402

STATEF = lib.STATE / "state.json"
ARCHIVE = lib.STATE / "archive.jsonl"


def state():
    return jload(STATEF, {})


def save_state(s):
    lib.STATE.mkdir(exist_ok=True)
    STATEF.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")


def archive(rec):
    with open(ARCHIVE, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def commit(msg):
    git("add", "-A")
    git("commit", "-q", "--allow-empty", "-m", msg + "\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>")
    return git("rev-parse", "HEAD")


def restore_dev_snapshot(snap):
    for c in CFG["dev_cities"]:
        git("checkout", snap, "--", f"{c}/spec.json")
        for extra in ("LOG.md", "reading.md"):
            if git("ls-tree", "--name-only", snap, f"{c}/{extra}"):
                git("checkout", snap, "--", f"{c}/{extra}")


def eval_holdout(tag, rundir, ho_cfg):
    """Cold start the unseen painting. Everything it produces goes to the vault; only numbers come back."""
    name = f"_holdout_{tag}_{ho_cfg['id']}"
    city = ROOT / "coldstart" / name
    city.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / ho_cfg["painting"], city / "painting.jpg")
    vlog = lib.VAULT / tag / ho_cfg["id"]
    vlog.mkdir(parents=True, exist_ok=True)
    rel = city.relative_to(ROOT).as_posix()
    prompt = (ROOT / "evolve/prompts/coldstart.md").read_text(encoding="utf-8").replace("{{CITY}}", rel)
    allowed = ["Read", "Glob", "Grep", f"Edit({rel}/**)", f"Write({rel}/**)",
               f"Bash(python coldstart/tools/compile_city.py {rel}*)", f"Bash(python verification/tools/visual_inventory.py {rel}*)",
               "Bash(.local/godot/Godot_v4.5.1-stable_win64_console.exe *)", f"Bash({lib.GODOT.as_posix()} *)"]
    t0 = time.time(); usd0 = lib.ledger()["total_usd"]
    lib.claude("holdout_coldstart", prompt, CFG["budget_usd"]["holdout_coldstart"], CFG["time_limit_min"]["holdout_coldstart"],
               allowed, logdir=vlog)
    res = run_inner(city, CFG["inner_rounds"], vlog, tag, review=True, holdout=True)
    res["usd"] = round(lib.ledger()["total_usd"] - usd0, 2); res["minutes"] = round((time.time() - t0) / 60, 1)
    # move every trace into the vault (move, never delete)
    shutil.move(str(city), vlog / name)
    tick = ROOT / "verification/harness/rounds" / name
    if tick.exists():
        shutil.move(str(tick), vlog / "tickets")
    return {"score": res["score"], "gate_fails": res["final"].get("gate_fails"), "walk_ok": res["final"].get("walk_ok"),
            "usd": res["usd"], "minutes": res["minutes"]}


def evaluate(tag, snap, reuse=None):
    rundir = ROOT / "evolve/runs" / f"{datetime.datetime.now():%Y%m%d-%H%M}-{tag}"
    lib.set_log(rundir / "loop.log")
    log(f"== evaluate {tag} on {git('rev-parse', '--abbrev-ref', 'HEAD')} (frozen evaluators {(lib.FROZEN / 'frozen_at.txt').read_text()[:8]})")
    restore_dev_snapshot(snap)
    t0 = time.time(); usd0 = lib.ledger()["total_usd"]
    dev = []
    cached = {d["city"]: d for d in (reuse or {}).get("dev", [])}
    for c in CFG["dev_cities"]:
        if c in cached:
            log(f"-- dev {c}: REUSED finished result (score {cached[c]['score']}) from {cached[c].get('reused_from')}")
            dev.append(cached[c]); continue
        log(f"-- dev {c}")
        dev.append(run_inner((ROOT / c).resolve(), CFG["inner_rounds"], rundir, tag))
    hos = []
    for hc in CFG["holdouts"]:
        log(f"-- holdout {hc['id']} (results go to the vault; only numbers come back)")
        hos.append(eval_holdout(tag, rundir, hc))
    hs = [h["score"] for h in hos if h["score"] is not None]
    ho = {"score": round(sum(hs) / len(hs), 2) if len(hs) == len(hos) and hs else None,
          "gate_fails": sum((h["gate_fails"] or 0) for h in hos)}
    scores = [d["score"] for d in dev if d["score"] is not None]
    r = {"tag": tag, "dev": dev, "dev_mean": round(sum(scores) / len(scores), 2) if scores else None,
         "holdout": ho["score"], "holdout_gate_fails": ho["gate_fails"],
         "gate_fails": sum((d["final"].get("gate_fails") or 0) for d in dev) + (ho["gate_fails"] or 0),
         "usd": round(lib.ledger()["total_usd"] - usd0, 2), "minutes": round((time.time() - t0) / 60, 1),
         "rundir": rundir.relative_to(ROOT).as_posix()}
    (rundir / "eval.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"== {tag}: dev_mean={r['dev_mean']} holdout={r['holdout']} gate_fails={r['gate_fails']} ${r['usd']} {r['minutes']} min")
    return r


def meta_summary(base):
    """What the meta-agent may see: dev details, holdout = numbers only."""
    return {"baseline_tag": base["tag"], "dev_mean": base["dev_mean"], "holdout_score_only": base["holdout"],
            "holdout_gate_fail_count_only": base["holdout_gate_fails"],
            "dev": [{"city": d["city"], "score": d["score"], "review_file": d["review"], "top_issues": d["issues"],
                     "generator_rounds": d.get("generator_rounds"), "rollbacks": d.get("rollbacks"),
                     "rollback_details": d.get("rollback_details", []),
                     "final_gate": {k: d["final"].get(k) for k in ("gate", "gate_fails", "gate_fails_by_layer", "walk_ok", "compile_ok")}}
                    for d in base["dev"]],
            "rollback_note": "rollback_details[].kept_in holds each rejected spec.json / LOG.md; generator transcripts are in evidence_dir",
            "evidence_dir": base["rundir"], "archive_entries": sum(1 for _ in open(ARCHIVE, encoding="utf-8")) if ARCHIVE.exists() else 0}


def parse_meta(text):
    for m in reversed(list(re.finditer(r"```json\s*(\{.*?\})\s*```", text or "", re.S))):
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    return {}


def decide(new, base):
    R = CFG["retain"]
    why = []
    if new["dev_mean"] is None or base["dev_mean"] is None:
        why.append("missing dev score")
    elif new["dev_mean"] - base["dev_mean"] < R["dev_gain_min"]:
        why.append(f"dev gain {new['dev_mean'] - base['dev_mean']:+.2f} < +{R['dev_gain_min']}")
    if base["holdout"] is not None and (new["holdout"] is None or new["holdout"] < base["holdout"] - R["holdout_drop_max"]):
        why.append(f"holdout {base['holdout']} -> {new['holdout']}")
    if new["gate_fails"] > base["gate_fails"] + R["gate_fail_increase_max"]:
        why.append(f"gate fails {base['gate_fails']} -> {new['gate_fails']}")
    if base["usd"] and new["usd"] > base["usd"] * R["cost_ratio_max"]:
        why.append(f"cost ${base['usd']} -> ${new['usd']}")
    if base["minutes"] and new["minutes"] > base["minutes"] * R["time_ratio_max"]:
        why.append(f"time {base['minutes']} -> {new['minutes']} min")
    return (not why), why


def stop_dossier(reason):
    recs = [json.loads(l) for l in open(ARCHIVE, encoding="utf-8")] if ARCHIVE.exists() else []
    out = ROOT / "evolve/STOPPED.md"
    lines = [f"# 自进化循环已停机 · {datetime.datetime.now():%Y-%m-%d %H:%M}", "", f"原因：{reason}", "",
             "## 最近 3 轮失败档案（请从建筑师视角补一条新原语或新思路后再重启）", ""]
    for r in recs[-3:]:
        lines += [f"### {r.get('round')} · {r.get('status')}", f"- 假设：{r.get('hypothesis')}", f"- 类别：{r.get('class')}",
                  f"- 改动：{r.get('change')}", f"- 结果：{r.get('result')}", f"- 原因：{'; '.join(r.get('why', []))}", ""]
    out.write_text("\n".join(lines), encoding="utf-8")
    shutil.copy2(out, lib.STATE / "STOPPED.md")
    log(f"[stop] {reason} -> {out.relative_to(ROOT)}")


def stop_report(s, reason):
    """Minimal human report (user rule 3): 2 typical failed edits with diff + before/after, plus the meta diagnoses."""
    import difflib
    recs = [json.loads(l) for l in open(ARCHIVE, encoding="utf-8")] if ARCHIVE.exists() else []
    lines = [f"# 自进化循环停机 · {datetime.datetime.now():%Y-%m-%d %H:%M}", "", f"**原因**：{reason}", "",
             "## Meta-Agent 各轮诊断", ""]
    for r in recs:
        if r.get("round") not in (None, "r00"):
            lines.append(f"- {r['round']} · 根因 {r.get('rollback_cause')} · {r.get('status')} · {r.get('hypothesis')}")
    lines += ["", "## 两个典型失败修改（内循环被单调锁撤回）", ""]
    shown = 0
    for k in sorted(s.get("evals", {}), reverse=True):
        rd = s["evals"][k].get("rundir")
        ev = jload(ROOT / rd / "eval.json", {}) if rd else {}
        for d in ev.get("dev", []):
            for rb in d.get("rollback_details", []):
                if shown >= 2:
                    break
                kept = ROOT / rb["kept_in"] / "spec.json"
                cur = ROOT / d["city"] / "spec.json"
                diff = ""
                if kept.exists() and cur.exists():
                    a = json.dumps(json.loads(cur.read_text(encoding="utf-8")), ensure_ascii=False, indent=1).splitlines()
                    b = json.dumps(json.loads(kept.read_text(encoding="utf-8")), ensure_ascii=False, indent=1).splitlines()
                    diff = "\n".join(list(difflib.unified_diff(a, b, "restored", "rejected", n=1, lineterm=""))[:40])
                lines += [f"### {k} · {d['city']} · 内循环第 {rb['round']} 轮", f"- 任务：{'; '.join(rb.get('tasks', []))}",
                          f"- 前后对比：{json.dumps(rb.get('checks', {}), ensure_ascii=False)}", "```diff", diff or "(diff unavailable)", "```", ""]
                shown += 1
    lines += ["## 主控根因判断", "", "（由主控 Claude 汇报时补充）", ""]
    out = ROOT / "evolve/STOPPED.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    shutil.copy2(out, lib.STATE / "STOPPED.md")
    log(f"[stop] {reason} -> {out.relative_to(ROOT)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=CFG["stop"]["max_outer_rounds"])
    ap.add_argument("--baseline-only", action="store_true")
    ap.add_argument("--reuse-dev", help="JSON with finished dev-city baseline results to reuse (baseline only)")
    a = ap.parse_args()
    if git("rev-parse", "--abbrev-ref", "HEAD") != "evolve/base" and not state():
        sys.exit("run inside the evolve worktree on branch evolve/base (see docstring)")
    lib.freeze_evaluators()
    s = state()
    if "snapshot" not in s:
        s.update(snapshot=git("rev-parse", "evolve/base"), round=0, streak=0)
        save_state(s)

    if "baseline" not in s:
        git("checkout", "-q", "-B", "evolve/r00-baseline", "evolve/base")
        s["baseline"] = evaluate("r00", s["snapshot"], jload(a.reuse_dev) if a.reuse_dev else None)
        s["baseline0_dev_mean"] = s["baseline"]["dev_mean"]
        commit("evolve r00: baseline evaluation artifacts")
        git("checkout", "-q", "-f", "evolve/base")
        save_state(s)
        archive({"round": "r00", "status": "baseline", "result": {k: s["baseline"][k] for k in ("dev_mean", "holdout", "gate_fails", "usd", "minutes")}})
    if a.baseline_only:
        return

    while s["round"] < a.rounds:
        if lib.budget_left() < CFG["budget_usd"]["per_outer_round"]:
            stop_dossier(f"预算不足：剩余 ${lib.budget_left():.2f} < 每轮上限 ${CFG['budget_usd']['per_outer_round']}"); return
        s["round"] += 1; k = f"r{s['round']:02d}"; save_state(s)
        base = s["baseline"]
        git("checkout", "-q", "-f", "-B", f"evolve/{k}", "evolve/base")
        rundir = ROOT / "evolve/runs" / f"{datetime.datetime.now():%Y%m%d-%H%M}-{k}-meta"
        lib.set_log(rundir / "loop.log")
        log(f"== round {k}: meta-agent (baseline dev {base['dev_mean']} / holdout {base['holdout']})")
        editable = ", ".join(f"`{f}`" for f in CFG["meta_editable"])
        prompt = ((ROOT / "evolve/prompts/meta.md").read_text(encoding="utf-8")
                  .replace("{{SUMMARY}}", json.dumps(meta_summary(base), ensure_ascii=False, indent=1))
                  .replace("{{RUNDIR}}", base["rundir"]).replace("{{EDITABLE}}", editable)
                  .replace("{{MAXLINES}}", str(CFG["patch_max_changed_lines"])))
        directive = CFG.get("meta_directive_by_round", {}).get(k)
        if directive:
            prompt += "\n\n## Human priority for this round\n" + directive + "\n"
        allowed = ["Read", "Glob", "Grep", *[f"Edit({f})" for f in CFG["meta_editable"]], "Write(coldstart/PRIMITIVES.md)",
                   "Bash(python coldstart/tools/compile_city.py *)"]
        r = lib.claude("meta", prompt, CFG["budget_usd"]["meta"], CFG["time_limit_min"]["meta"], allowed, logdir=rundir,
                       deny=["Read(coldstart/_holdout*/**)", "Read(verification/harness/rounds/_holdout*/**)"])
        mj = parse_meta(r["text"])
        rec = {"round": k, "class": mj.get("class"), "hypothesis": mj.get("hypothesis"), "change": mj.get("change"),
               "expected_effect": mj.get("expected_effect"), "evidence": mj.get("evidence")}
        if (ROOT / ".claude/skills/coldstart/SKILL.md").exists():
            shutil.copy2(ROOT / ".claude/skills/coldstart/SKILL.md", ROOT / ".agents/skills/coldstart/SKILL.md")
        viol, changed = lib.check_patch("evolve/base")
        viol = [v for v in viol if not v.endswith(".agents/skills/coldstart/SKILL.md")]  # driver-made mirror
        cause = (mj.get("rollback_cause") or "").upper()[:1]
        rec.update(rollback_cause=cause, rollback_evidence=mj.get("rollback_evidence"))
        prompt_files = {"evolve/prompts/generator.md", "evolve/prompts/coldstart.md",
                        "tools/architect_ir/prompts/draft.md", "tools/architect_ir/prompts/reflect.md"}
        if cause in ("B", "C") and changed and set(changed) - prompt_files and viol != ["empty patch"]:
            viol.append(f"cause {cause} allows only feedback/step changes in {sorted(prompt_files)}; patch touched {sorted(set(changed) - prompt_files)}")
        if cause == "A" and changed and set(changed) <= prompt_files:
            viol.append("cause A requires a generic primitive change, but only prompts were edited")
        if cause == "D" or mj.get("class") == "harness_defect":
            pdir = ROOT / "evolve/proposals"; pdir.mkdir(exist_ok=True)
            (pdir / f"{k}-harness-defect.md").write_text(r["text"], encoding="utf-8")
            rec.update(status="harness-defect-for-human", why=["cause D: the loop itself is broken; stopping for the human"])
            commit(f"evolve {k}: harness defect reported - {rec.get('hypothesis')}")
            git("checkout", "-q", "-f", "evolve/base"); git("branch", "-M", f"evolve/{k}", f"evolve/rejected-{k}")
            archive(rec); save_state(s)
            stop_report(s, f"Meta-Agent 判定根因 D（循环本身有缺陷），已停机，见 evolve/proposals/{k}-harness-defect.md"); return
        if mj.get("class") == "gate_miss":
            pdir = ROOT / "evolve/proposals"; pdir.mkdir(exist_ok=True)
            (pdir / f"{k}-gate-proposal.md").write_text(r["text"], encoding="utf-8")
            viol = viol if changed and viol != ["empty patch"] else []
            rec.update(status="proposal-for-human", why=["gate_miss: gates are locked; proposal filed in evolve/proposals/"] + viol)
        elif viol:
            rec.update(status="rejected-precheck", why=viol)
        if rec.get("status"):
            commit(f"evolve {k}: {rec['status']} — {rec.get('hypothesis')}")
            git("checkout", "-q", "-f", "evolve/base")
            git("branch", "-M", f"evolve/{k}", f"evolve/rejected-{k}")
            s["streak"] += 1
        else:
            patch = commit(f"evolve {k}: harness patch — {rec.get('hypothesis')}")
            new = evaluate(k, s["snapshot"])
            s.setdefault("evals", {})[k] = {"dev_mean": new["dev_mean"], "rundir": new["rundir"],
                                            "rollbacks": sum(d.get("rollbacks", 0) for d in new["dev"]),
                                            "generator_rounds": sum(d.get("generator_rounds", 0) for d in new["dev"])}
            commit(f"evolve {k}: evaluation artifacts")
            ok, why = decide(new, base)
            rec.update(result={x: new[x] for x in ("dev_mean", "holdout", "gate_fails", "usd", "minutes")},
                       baseline={x: base[x] for x in ("dev_mean", "holdout", "gate_fails")}, patch=patch, why=why,
                       status="retained" if ok else "rolled-back")
            git("checkout", "-q", "-f", "evolve/base")
            if ok:
                git("cherry-pick", patch)
                s["baseline"] = new; s["streak"] = 0
                log(f"[retain] {k} merged into evolve/base as harness v{s['round']}")
            else:
                git("branch", "-M", f"evolve/{k}", f"evolve/rejected-{k}")
                s["streak"] += 1
                log(f"[rollback] {k}: {'; '.join(why)}")
        s.setdefault("evals", {}).setdefault(k, {"dev_mean": None, "rollbacks": 0, "generator_rounds": 0})
        archive(rec); save_state(s)
        es = CFG["stop"].get("early_stop_after_round", 2)
        # early stop counts only rounds that were actually evaluated (interrupted / precheck-rejected rounds have no
        # evidence either way; the no-gain streak fuse still covers repeated rejections)
        ev = [e for e in (s["evals"].get(f"r{i:02d}", {}) for i in range(1, s["round"] + 1)) if e.get("dev_mean") is not None]
        if len(ev) >= es:
            ev = ev[:es]
            gr = sum(e.get("generator_rounds", 0) for e in ev); rb = sum(e.get("rollbacks", 0) for e in ev)
            means = [e["dev_mean"] for e in ev]
            b0 = s.get("baseline0_dev_mean", s["baseline"]["dev_mean"])
            if (gr and rb / gr > CFG["stop"].get("rollback_rate_max", 0.75)) or max(means) <= b0:
                stop_report(s, f"提前止损：第 1–{es} 轮内循环回滚 {rb}/{gr}，开发城均分 {means} vs 基线 {b0}"); return
        if s["streak"] >= CFG["stop"]["no_gain_streak"]:
            stop_dossier(f"连续 {s['streak']} 轮没有有效提分"); return
    stop_dossier(f"达到最大轮数 {a.rounds}")
    log("[note] T1-T4 final test set is NOT started automatically: report scores + cost estimate to the user and wait for approval")


if __name__ == "__main__":
    main()
