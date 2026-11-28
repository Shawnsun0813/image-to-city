"""Layer guard (分层写权限检查) — WORKFLOW v1.7 规则 3 + 规则 4 (no one-off special cases).

Checks the work done since the round ticket's base commit:
  1. spec.json   : every changed top-level key must belong to an unlocked layer
  2. tool files  : every changed shared file must belong to an unlocked layer; for city.gd every changed line
                   is mapped to its enclosing `func`, which must be owned by an unlocked layer
  3. one-off code: added lines in coldstart/tools/* must not mention any city folder name or object id
                   from any coldstart/*/spec.json (painting-specific code is forbidden; extend a primitive instead)

Usage: python verification/tools/layer_guard.py coldstart/<city> [--ticket path]
Exit 0 = PASS, 1 = FAIL.
"""
import json, re, subprocess, sys, argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTING = json.loads((ROOT / "verification/harness/routing.json").read_text(encoding="utf-8"))
SHARED = ["verification/tools/", "verification/harness/routing.json", ".claude/skills/coldstart/", ".agents/skills/coldstart/",
          ".claude/agents/city-reviewer.md", "coldstart/tools/", "coldstart/SCHEMA.md", "coldstart/PRIMITIVES.md", "config/art_direction.json", "art/"]


def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, text=True, capture_output=True, encoding="utf-8").stdout


def owner_of(kind, name):
    for L, d in ROUTING["layers"].items():
        if name in d[kind]:
            return L
    inf = ROUTING.get("infrastructure", {})
    if any(name == x or (x.endswith("/") and name.startswith(x)) for x in inf.get(kind, [])):
        return "infrastructure"
    return None


def gd_changed_funcs(path, base):
    """Map changed line numbers of a GDScript file (new side) to their enclosing func names."""
    diff = git("diff", "-U0", base, "--", path)
    lines = []
    for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        s, n = int(m.group(1)), int(m.group(2) or 1)
        lines += list(range(s, s + max(n, 1)))
    src = (ROOT / path).read_text(encoding="utf-8").splitlines()
    funcs = set()
    for ln in lines:
        name = "<top-level>"
        for i in range(min(ln, len(src)) - 1, -1, -1):
            mm = re.match(r"func\s+(\w+)", src[i])
            if mm:
                name = mm.group(1); break
        funcs.add(name)
    return funcs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city")
    ap.add_argument("--ticket")
    a = ap.parse_args()
    city = Path(a.city).resolve()
    rel = city.relative_to(ROOT).as_posix()
    tp = Path(a.ticket) if a.ticket else max((ROOT / "verification/harness/rounds" / city.name).glob("round-*.json"), default=None)
    if not tp:
        sys.exit("no round ticket: run next_round.py first")
    t = json.loads(Path(tp).read_text(encoding="utf-8"))
    base, unlocked = t["base_commit"], set(t["unlocked_layers"])
    if t.get("harness_change"):
        unlocked.add("infrastructure")  # harness round: shared code may change, holdout run is then mandatory
    problems, notes = [], []

    # 1 spec keys
    old = git("show", f"{base}:{rel}/spec.json")
    if old:
        o = json.loads(old); n = json.loads((city / "spec.json").read_text(encoding="utf-8"))
        for k in sorted(set(o) | set(n)):
            if o.get(k) != n.get(k):
                L = owner_of("spec_keys", k)
                (notes if L in unlocked else problems).append(f"spec.{k} changed (owner: {L or 'unregistered'})")

    # 2 shared files
    changed = set(git("diff", "--name-only", base).split()) | set(git("ls-files", "--others", "--exclude-standard").split())
    for f in sorted(changed):
        if not any(f.startswith(s) for s in SHARED) or f.endswith((".uid", ".import")) or "__pycache__" in f:
            continue
        if f.endswith(".gd"):
            for fn in sorted(gd_changed_funcs(f, base)):
                L = owner_of("code_functions", fn)
                if L is None:
                    problems.append(f"{f}:{fn}() changed but not registered in routing.json code_functions")
                elif L not in unlocked:
                    problems.append(f"{f}:{fn}() belongs to {L}, not unlocked this round")
                else:
                    notes.append(f"{f}:{fn}() ({L})")
        else:
            L = owner_of("files", f) or ("rendering" if f.startswith("art/") else None)
            if L is None:
                problems.append(f"{f} changed but has no layer owner in routing.json")
            elif L not in unlocked:
                problems.append(f"{f} belongs to {L}, not unlocked this round")
            else:
                notes.append(f"{f} ({L})")

    # 3 one-off code
    names = set()
    for sp in (ROOT / "coldstart").glob("*/spec.json"):
        names.add(sp.parent.name)
        try:
            d = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            continue
        def walk(x):
            if isinstance(x, dict):
                if isinstance(x.get("id"), str) and len(x["id"]) >= 4:
                    names.add(x["id"])
                for v in x.values(): walk(v)
            elif isinstance(x, list):
                for v in x: walk(v)
        walk(d)
    names -= {"_selftest", "candidates", "tools"}
    added = [l[1:] for l in git("diff", "-U0", base, "--", "coldstart/tools").splitlines() if l.startswith("+") and not l.startswith("+++")]
    cities = {sp.parent.name for sp in (ROOT / "coldstart").glob("*/spec.json")}
    for l in added:
        for nm in names:
            # city names anywhere; object ids only as string literals (generic words like tower in code are fine)
            pat = rf"\b{re.escape(nm)}\b" if nm in cities else rf"[\"']{re.escape(nm)}[\"']"
            if re.search(pat, l):
                problems.append(f"painting-specific token '{nm}' in tool code: {l.strip()[:100]}")

    ok = not problems
    print(f"[layer_guard] {city.name} round {t['round']} (unlocked: {sorted(unlocked) or '-'}): {'PASS' if ok else 'FAIL'}")
    for p in problems: print("  FAIL", p)
    for p in notes: print("  ok  ", p)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
