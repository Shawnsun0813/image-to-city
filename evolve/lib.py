"""Shared helpers for the self-evolution loop (WORKFLOW v1.8). LOCKED: the meta-agent may not edit this file."""
import json, os, re, shutil, subprocess, sys, time, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "evolve/config.json").read_text(encoding="utf-8"))
GODOT = ROOT / ".local/godot/Godot_v4.5.1-stable_win64_console.exe"
if not GODOT.exists():  # running inside a git worktree: use the main checkout's local Godot
    _common = Path(subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=ROOT,
                                  capture_output=True, text=True).stdout.strip()).parent
    GODOT = _common / ".local/godot/Godot_v4.5.1-stable_win64_console.exe"
STATE = ROOT / ".evolve"                      # git-ignored: frozen evaluators, holdout vault, budget ledger
FROZEN = STATE / "frozen"
VAULT = STATE / "holdout_vault"
LEDGER = STATE / "ledger.json"
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}
# headless Claude sessions use the user's Claude login (subscription), not a stray API key without credit
CLAUDE_ENV = {k: v for k, v in ENV.items() if k != "ANTHROPIC_API_KEY" and not k.startswith(("CLAUDECODE", "CLAUDE_CODE_"))}

_log_path = None


def set_log(path: Path):
    global _log_path
    _log_path = path
    path.parent.mkdir(parents=True, exist_ok=True)


def log(msg):
    line = f"[{datetime.datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    if _log_path:
        Path(_log_path).parent.mkdir(parents=True, exist_ok=True)   # run folder can vanish after a branch switch
        with open(_log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


class godot_lock:
    """At most CFG.concurrency.godot (=1) Godot processes at a time across every driver process (memory safety)."""
    def __init__(self):
        self.path = STATE / "godot.lock"
    def __enter__(self):
        STATE.mkdir(exist_ok=True)
        t0 = time.time()
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, str(os.getpid()).encode()); return self
            except FileExistsError:
                if time.time() - os.path.getmtime(self.path) > 1800:   # stale lock (crashed driver)
                    os.replace(self.path, STATE / f"godot.lock.stale.{int(time.time())}")
                    continue
                if time.time() - t0 > 3600:
                    raise RuntimeError("waited 1 h for the Godot lock")
                time.sleep(2)
    def __exit__(self, *a):
        os.close(self.fd)
        os.replace(self.path, STATE / "godot.lock.released")


def run(cmd, timeout=600, cwd=ROOT, out=None):
    if cmd and str(cmd[0]).lower().endswith(".exe") and "godot" in str(cmd[0]).lower():
        with godot_lock():
            return _run(cmd, timeout, cwd, out)
    return _run(cmd, timeout, cwd, out)


def _run(cmd, timeout=600, cwd=ROOT, out=None):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        rc, txt = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as e:
        rc, txt = -9, f"TIMEOUT after {timeout}s\n" + str(e.stdout or "")
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(txt, encoding="utf-8")
    return rc, txt, time.time() - t0


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def git(*a, check=False):
    p = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and p.returncode:
        raise RuntimeError(f"git {' '.join(a)}: {p.stderr}")
    return p.stdout.strip()


def worktree_fingerprint():
    """{path: content hash} for every modified / untracked file (so a session's own edits can be told apart)."""
    import hashlib
    out = {}
    # raw porcelain (git() strips the output, which ate the leading space of the first line and cut its path)
    raw = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT, capture_output=True,
                         text=True, encoding="utf-8", errors="replace").stdout
    for line in raw.splitlines():
        if len(line) < 4:
            continue
        f = line[3:].strip().strip('"')
        if " -> " in f:                     # rename: keep the new path
            f = f.split(" -> ", 1)[1].strip('"')
        fp = ROOT / f
        if fp.is_file():
            out[f] = hashlib.md5(fp.read_bytes()).hexdigest()
        else:
            out[f] = "missing"
    return out


# ------------------------------------------------------------------ budget ledger
def ledger():
    return jload(LEDGER, {"total_usd": 0.0, "calls": []})


def charge(role, usd, note=""):
    L = ledger()
    L["total_usd"] = round(L["total_usd"] + float(usd or 0), 4)
    L["calls"].append({"t": datetime.datetime.now().isoformat(timespec="seconds"), "role": role, "usd": usd, "note": note})
    STATE.mkdir(exist_ok=True)
    LEDGER.write_text(json.dumps(L, indent=1), encoding="utf-8")
    return L["total_usd"]


def budget_left():
    return CFG["budget_usd"]["total"] - ledger()["total_usd"]


# ------------------------------------------------------------------ frozen evaluators
def freeze_evaluators():
    """Copy the evaluation code + reviewer prompt once per loop run. Evaluation always runs from this copy,
    so nothing a patch does to the working tree can change how it is scored."""
    if FROZEN.exists():
        return FROZEN
    FROZEN.mkdir(parents=True)
    for f in ("visual_inventory.py", "visual_gate.py"):
        shutil.copy2(ROOT / "verification/tools" / f, FROZEN / f)
    shutil.copy2(ROOT / "evolve/prompts/reviewer.md", FROZEN / "reviewer.md")
    shutil.copy2(ROOT / ".claude/agents/city-reviewer.md", FROZEN / "city-reviewer.md")
    (FROZEN / "frozen_at.txt").write_text(git("rev-parse", "HEAD"), encoding="utf-8")
    return FROZEN


# ------------------------------------------------------------------ build + deterministic evaluation
def build_city(city: Path, logdir: Path):
    """compile -> walk test -> capture -> side-by-side -> visual inventory + gate (frozen copies)."""
    rel = city.relative_to(ROOT).as_posix()
    b = city / "build"
    b.mkdir(parents=True, exist_ok=True)
    gt = CFG["time_limit_min"]["godot"] * 60
    m = {"city": rel}
    rc, _, _ = run([sys.executable, "coldstart/tools/compile_city.py", rel], 300, out=logdir / f"{city.name}_compile.log")
    ck = jload(b / "checks.json", {})
    m["compile_ok"] = rc == 0 and not ck.get("errors")
    m["compile_errors"] = len(ck.get("errors", [])) if ck else -1
    if not m["compile_ok"]:
        m.update(walk_ok=False, capture_ok=False, gate="FAIL", gate_fails=99)
        return m
    absb = str(b.resolve()).replace("\\", "/")
    run([str(GODOT), "--headless", "--path", ".", "res://coldstart/tools/city.tscn", "--",
         f"--city=res://{rel}", f"--walktest={absb}/walk.json"], gt, out=logdir / f"{city.name}_walk.log")
    wk = jload(b / "walk.json", {})
    m["walk_ok"] = bool(wk.get("ok"))
    m["walk_problems"] = len(wk.get("problems", [])) if wk else -1
    shots = b / "shots"
    for p in shots.glob("*.png"):        # stale shots must never be scored: move them aside, never delete
        old = STATE / "stale_shots" / f"{datetime.datetime.now():%Y%m%d-%H%M%S}_{city.name}"
        old.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), old / p.name)
    run([str(GODOT), "--path", ".", "res://coldstart/tools/city.tscn", "--",
         f"--city=res://{rel}", f"--capture={absb}/shots"], gt, out=logdir / f"{city.name}_capture.log")
    m["capture_ok"] = (shots / "painting.png").exists()
    run([sys.executable, "coldstart/tools/compile_city.py", rel, "--side-by-side"], 300, out=logdir / f"{city.name}_sbs.log")
    if CFG.get("run_bench"):
        run([str(GODOT), "--path", ".", "--resolution", "1280x720", "res://coldstart/tools/city.tscn", "--",
             f"--city=res://{rel}", f"--bench={absb}/bench.json"], gt, out=logdir / f"{city.name}_bench.log")
    if not m["capture_ok"]:
        m.update(gate="FAIL", gate_fails=99)
        return m
    run([sys.executable, str(FROZEN / "visual_inventory.py"), rel], 120)
    run([sys.executable, str(FROZEN / "visual_gate.py"), rel], 120, out=logdir / f"{city.name}_gate.log")
    g = jload(b / "visual_gate.json", {})
    m["gate"] = g.get("verdict", "FAIL")
    m["gate_fails"] = g.get("fail_count", 99)
    m["gate_fails_by_layer"] = g.get("fails_by_layer", {})
    return m


# ------------------------------------------------------------------ headless Claude calls
def claude(role, prompt, budget, timeout_min, allowed, deny=(), logdir=None, add_dirs=()):
    """One fresh, independent Claude Code session (no shared context). Returns dict(ok, text, usd, sec)."""
    if budget_left() < budget:
        log(f"  [fuse] total budget left ${budget_left():.2f} < ${budget} for {role}: skipped")
        return {"ok": False, "text": "BUDGET", "usd": 0.0, "sec": 0}
    settings = {"permissions": {"deny": [f"Read({VAULT.as_posix()}/**)", "Read(//**/.evolve/holdout_vault/**)",
                                         "Bash(git push*)", "Bash(git reset*)", "Bash(git checkout*)", "Bash(git branch*)",
                                         "Bash(git merge*)", "Bash(git commit*)", "Bash(rm *)", "Bash(del *)",
                                         "Read(coldstart/candidates/**)", *deny,
                                         *[d.replace("Bash(", "PowerShell(", 1) for d in ("Bash(git push*)", "Bash(git reset*)", "Bash(git checkout*)",
                                           "Bash(git branch*)", "Bash(git merge*)", "Bash(git commit*)", "Bash(rm *)", "Bash(del *)")],
                                         "PowerShell(Remove-Item*)"]}}
    if "holdout" not in role:   # only sessions working ON the holdout city may see it
        settings["permissions"]["deny"].append("Read(coldstart/_holdout*/**)")
    # Windows agents default to the PowerShell tool: mirror every Bash(...) permission as PowerShell(...) (11-28 bug fix)
    allowed = list(allowed) + [a.replace("Bash(", "PowerShell(", 1) for a in allowed if a.startswith("Bash(")]
    cmd = ["claude", "-p", "--output-format", "json", "--no-session-persistence", "--permission-mode", "dontAsk",
           "--max-budget-usd", str(budget), "--model", CFG["model"], "--settings", json.dumps(settings),
           "--disallowedTools", "Agent", "Task", "Workflow",
           "--allowedTools", *allowed]
    for d in add_dirs:
        cmd += ["--add-dir", str(d)]
    t0 = time.time()
    proc = subprocess.Popen(cmd, cwd=ROOT, env=CLAUDE_ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    try:
        raw, _ = proc.communicate(prompt, timeout=timeout_min * 60)
    except subprocess.TimeoutExpired:
        # hard stop: kill the whole process tree (the agent may have started Godot / python children that keep pipes open)
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        try:
            raw, _ = proc.communicate(timeout=30)
        except Exception:
            raw = ""
        log(f"  [{role}] timed out after {timeout_min} min -> process tree killed")
    sec = time.time() - t0
    try:
        j = json.loads(raw.strip().splitlines()[-1]) if raw.strip() else {}
    except Exception:
        j = {}
    usd = float(j.get("total_cost_usd") or 0.0)
    if not j:
        usd = budget          # unknown spend: charge the full cap so the fuse stays conservative
    total = charge(role, usd, f"{sec:.0f}s")
    text = j.get("result", raw[-4000:] if raw else "")
    if logdir:
        Path(logdir).mkdir(parents=True, exist_ok=True)
        (Path(logdir) / f"{role}_{int(t0)}.md").write_text(f"# {role}\n\n## prompt\n{prompt}\n\n## result (${usd:.2f}, {sec:.0f}s)\n{text}", encoding="utf-8")
    log(f"  [{role}] ${usd:.2f} · {sec/60:.1f} min · total spent ${total:.2f}")
    return {"ok": bool(j) and not j.get("is_error"), "text": text or "", "usd": usd, "sec": sec}


# ------------------------------------------------------------------ blind review
def review(city: Path, logdir: Path, tag: str, out_dir=None, n=None):
    """Independent blind review in a fresh session; returns (mean_score or None, issues, saved_path)."""
    tmpl = (FROZEN / "reviewer.md").read_text(encoding="utf-8")
    spec = (FROZEN / "city-reviewer.md").read_text(encoding="utf-8").split("---", 2)[-1]
    rel = city.relative_to(ROOT).as_posix()
    painting = next((p.name for p in city.iterdir() if p.name.startswith("painting.") and p.suffix in (".jpg", ".png", ".jpeg")), "painting.jpg")
    prompt = tmpl.replace("{{SPEC}}", spec).replace("{{CITY}}", rel).replace("{{PAINTING}}", f"{rel}/{painting}")
    scores = []
    issues, text = [], ""
    texts = []
    for i in range(n or CFG.get("reviews_per_city", 1)):
        r = claude(f"review_{city.name}", prompt, CFG["budget_usd"]["reviewer"], CFG["time_limit_min"]["reviewer"],
                   ["Read", "Glob"], logdir=logdir, deny=["Read(**/LOG.md)", "Read(**/spec.json)", "Read(**/reading.md)",
                   "Read(verification/reviews/**)", "Read(evolve/runs/**)"])
        text = r["text"]
        texts.append(text)
        js = parse_review_json(text)
        if js and js.get("scores"):
            vals = [float(v) for v in js["scores"].values() if isinstance(v, (int, float))]
            if vals:
                scores.append(sum(vals) / len(vals))
                issues = js.get("issues", issues)
    od = Path(out_dir) if out_dir else ROOT / "verification/reviews"
    od.mkdir(parents=True, exist_ok=True)
    out = od / f"{datetime.datetime.now():%Y%m%d-%H%M}-evolve-{tag}-{city.name}.md"
    body = text if len(texts) <= 1 else ("\n\n---\n\n".join(f"<!-- review {k+1}/{len(texts)} -->\n{t}" for k, t in enumerate(texts))
                                         + f"\n\n<!-- mean of {len(scores)} scores: {round(sum(scores)/len(scores),2) if scores else None} -->")
    out.write_text(body, encoding="utf-8")
    return (round(sum(scores) / len(scores), 2) if scores else None), issues, out


def parse_review_json(text):
    for m in reversed(list(re.finditer(r"```json\s*(\{.*?\})\s*```", text or "", re.S))):
        try:
            return json.loads(m.group(1))
        except Exception:
            continue
    return None


# ------------------------------------------------------------------ patch checks (anti-cheat, single hypothesis)
def gd_changed_funcs(path, base):
    diff = git("diff", "-U0", base, "--", path)
    src = (ROOT / path).read_text(encoding="utf-8").splitlines() if (ROOT / path).exists() else []
    names = set()
    for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        s, n = int(m.group(1)), int(m.group(2) or 1)
        for ln in range(s, s + max(n, 1)):
            name = "<top-level>"
            for i in range(min(ln, len(src)) - 1, -1, -1):
                mm = re.match(r"func\s+(\w+)", src[i])
                if mm:
                    name = mm.group(1); break
            names.add(name)
    return names


def painting_tokens():
    names = set()
    for sp in (ROOT / "coldstart").glob("*/spec.json"):
        names.add(sp.parent.name)
        d = jload(sp, {})
        def walk(x):
            if isinstance(x, dict):
                if isinstance(x.get("id"), str) and len(x["id"]) >= 4:
                    names.add(x["id"])
                for v in x.values(): walk(v)
            elif isinstance(x, list):
                for v in x: walk(v)
        walk(d)
    return names - {"_selftest", "candidates", "tools"}


def check_patch(base):
    """Returns list of violations for the meta-agent's patch (working tree vs base)."""
    v = []
    changed = [f for f in git("diff", "--name-only", base).split("\n") if f]
    changed += [f for f in git("ls-files", "--others", "--exclude-standard").split("\n") if f and not f.startswith(("evolve/runs/", "coldstart/_holdout"))]
    artefact = ("/build/", "verification/fidelity/", "verification/harness/rounds/", "verification/reviews/", "evolve/runs/", "evolve/proposals/")
    changed = [f for f in changed if not any(a in f or f.startswith(a) for a in artefact) and not f.endswith((".import", ".uid"))]
    if not changed:
        return ["empty patch"], changed
    for f in changed:
        if any(f == L or (L.endswith("/") and f.startswith(L)) for L in CFG["locked_files"]):
            v.append(f"locked file touched: {f}")
        elif f not in CFG["meta_editable"]:
            v.append(f"file outside meta_editable: {f}")
    if "coldstart/tools/city.gd" in changed:
        for fn in gd_changed_funcs("coldstart/tools/city.gd", base) & set(CFG["locked_functions_city_gd"]):
            v.append(f"locked function changed: city.gd:{fn}() (cameras / walk / capture are evaluation code)")
    toks = painting_tokens()
    diff = git("diff", "-U0", base, "--", *[f for f in changed if f.startswith(("coldstart/tools", "coldstart/SCHEMA", ".claude/skills", "evolve/prompts"))])
    added = [l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]
    cities = {p.parent.name for p in (ROOT / "coldstart").glob("*/spec.json")}
    for l in added:
        for t in toks:
            # city names anywhere; object ids only as string literals (generic words like tower in code are fine)
            pat = rf"\b{re.escape(t)}\b" if t in cities else rf"[\"']{re.escape(t)}[\"']"
            if re.search(pat, l):
                v.append(f"painting-specific token '{t}': {l.strip()[:90]}")
    n = sum(1 for l in diff.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---")))
    if n > CFG["patch_max_changed_lines"]:
        v.append(f"patch too large ({n} changed lines > {CFG['patch_max_changed_lines']}): one hypothesis per round")
    return v, changed
