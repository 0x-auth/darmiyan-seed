#!/usr/bin/env python3
"""darmiyan seed: run any command under a seed that heals, remembers and reports.

    seed <command ...>        run under the seed
    seed --status             home, expectation and every heal kept
    seed --undo               undo the last kept heal (the twin record)
    seed --hook <command ...> run <command> under the seed on every git commit

The seed lives in .seed/ at the root of the repository (the git top level,
or the current folder outside git).

The seed in the terms of the construct
    t      home: the command runs with no error signal
    -1/t   mirror: the error, read as an observation, never as failure
    i/t    twin: every kept heal is written with its undo, so nothing is lost
    pull   a heal is kept only if the error shrinks with no new kind of error, or the
           targeted error is gone and the run got further; otherwise it is heading
           for the anti-home: undone and reported
    lag    the seed compares each run with what it EXPECTED from the run before;
           the gap (actual - expected) is its momentum, carried from run to run

It never edits code. A heal changes only how the command is run (environment,
working folder, packages kept inside .seed/). Everything it learns lives in .seed/.
Each heal is also printed as an ERROR-OF line, so `error-of run` records it.

Your own heals: put HEALS = [...] in seed_heals.py at the root. Each heal is
    {"name": str, "match": fn(output) -> candidate or None,
     "apply": fn(candidate, env) -> (new_env, undo_record)}
Standard library only.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

__version__ = "0.1.1"

HELP = """\
◯ seed :: run any command under a seed that heals, remembers and reports

usage
  seed <command ...>          run it; on an error, try heals and keep what helps
  seed --status               commands seen, last error, how each runs, kept heals
  seed --undo                 undo the last kept heal
  seed --hook <command ...>   run <command> under the seed after every git commit
  seed --version              print the version
  seed -h, --help             this help

how it decides
  home      the command runs with no error signal
  mirror    the error, printed as an ERROR-OF line (error-of records it)
  twin      every kept heal is saved with its undo in .seed/twin.jsonl
  pull      a heal is kept only if the error shrinks with nothing new broken,
            or the targeted error is gone and the run got further
  momentum  each run reports actual - expected, from the run before

built-in heals (never edit code, only how the command runs)
  missing Python module   install it into .seed/site
  file not found          run from the one folder where that file exists
  transient failure       retry once

your own heals   HEALS = [...] in seed_heals.py at the repository root
memory           .seed/ at the git top level (or the current folder outside git)
"""


def find_root():
    try:
        r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except OSError:
        pass
    return os.getcwd()


ROOT = find_root()
HOME = os.path.join(ROOT, ".seed")
START = os.path.relpath(os.getcwd(), ROOT)
MAX_ROUNDS = 5
PIP_NAME = {"yaml": "pyyaml", "cv2": "opencv-python", "PIL": "pillow", "sklearn": "scikit-learn",
            "bs4": "beautifulsoup4", "dateutil": "python-dateutil", "dotenv": "python-dotenv"}


# ---------------------------------------------------------------- memory (.seed/)

def _p(name):
    return os.path.join(HOME, name)


def load(name, default):
    try:
        with open(_p(name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(name, obj):
    os.makedirs(HOME, exist_ok=True)
    with open(_p(name), "w") as f:
        json.dump(obj, f, indent=1)


def twin_append(rec):
    os.makedirs(HOME, exist_ok=True)
    with open(_p("twin.jsonl"), "a") as f:
        f.write(json.dumps(rec) + "\n")


def twin_records():
    try:
        with open(_p("twin.jsonl")) as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


def observe(**kw):
    print("ERROR-OF " + json.dumps(kw), file=sys.stderr)


# ---------------------------------------------------------------- the error signal

def kinds(out):
    """The kinds of error present: exception names and failure markers."""
    k = set(re.findall(r"^(\w+(?:Error|Exception))\b", out, re.M))
    if re.search(r"^FAILED\b|\bfailed\b", out, re.M):
        k.add("test failure")
    return k


def reach(out):
    """How far the run got: the line of the top-level frame where it stopped."""
    lines = [int(n) for n in re.findall(r'File "[^"]+", line (\d+), in <module>', out)]
    return max(lines) if lines else None


def error_size(rc, out):
    """One number >= 0. 0 is home."""
    tb = out.count("Traceback (most recent call last)")
    m = re.search(r"FAILED \((?:failures=(\d+))?(?:, )?(?:errors=(\d+))?\)", out)       # unittest
    ut = sum(int(x) for x in m.groups() if x) if m else 0
    pt = sum(int(x) for x in re.findall(r"(\d+) (?:failed|errors?)\b", out))             # pytest
    return max(tb, ut, pt, 1 if rc != 0 else 0)


def run(cmd, env_state, timeout=600):
    env = dict(os.environ)
    for k, v in env_state.get("env", {}).items():
        env[k] = v
    if env_state.get("pythonpath"):
        env["PYTHONPATH"] = os.pathsep.join(env_state["pythonpath"] + [env.get("PYTHONPATH", "")]).strip(os.pathsep)
    cwd = os.path.join(ROOT, env_state.get("cwd", START))
    # file arguments are named from where you stood; keep them valid when the folder moves
    here = os.path.join(ROOT, START)
    argv = [os.path.join(here, a) if not os.path.isabs(a) and os.path.exists(os.path.join(here, a)) else a
            for a in cmd]
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
        out, rc = p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        out, rc = (e.stdout or "") + (e.stderr or "") + "\nTimeoutError: seed timeout", 124
    return rc, out


# ---------------------------------------------------------------- the walk (two remembered errors)

def walk_state(e_prev, e_last, e_now):
    """Same reading as error_of/walk.py: k = (e_now + e_prev) / e_last."""
    if e_now == 0:
        return "arrived"
    if e_prev is None or e_last is None:
        return "warming up"
    if e_last == 0:
        return "left home"
    k = (e_now + e_prev) / e_last
    if abs(abs(k) - 2) <= 0.05:
        return "stuck" if e_now == e_last else "drifting"
    if abs(k) < 2:
        return "cycling"
    return "converging" if abs(e_now) < abs(e_last) else "diverging"


# ---------------------------------------------------------------- heals (change how it runs, never the code)

def m_missing_module(out):
    m = re.search(r"ModuleNotFoundError: No module named '([\w.]+)'", out)
    return m and m.group(1).split(".")[0]


def a_missing_module(mod, st):
    site = os.path.join(HOME, "site")
    os.makedirs(site, exist_ok=True)
    before = set(os.listdir(site))
    pkg = PIP_NAME.get(mod, mod)
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--target", site, pkg],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None, None
    added = sorted(set(os.listdir(site)) - before)
    new = dict(st, pythonpath=list(dict.fromkeys(st.get("pythonpath", []) + [site])))
    return new, {"pip": pkg, "files": added}


def m_wrong_folder(out):
    m = re.search(r"FileNotFoundError: \[Errno 2\] No such file or directory: '([^']+)'", out)
    if not m or os.path.isabs(m.group(1)):
        return None
    rel = os.path.normpath(m.group(1))
    hits = []
    for d, dirs, files in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in (".git", ".seed", "node_modules", "__pycache__")]
        cand = os.path.join(d, rel)
        if os.path.exists(cand):
            hits.append(os.path.relpath(d, ROOT))
    return hits[0] if len(hits) == 1 else None          # only an unambiguous home


def a_wrong_folder(folder, st):
    return dict(st, cwd=folder), {"cwd_was": st.get("cwd", START)}


def m_transient(out):
    return "retry" if re.search(r"TimeoutError|ConnectionError|Temporary failure|ECONNRESET", out) else None


def a_transient(_, st):
    return dict(st), {"retry": True}


HEALS = [
    {"name": "install missing module into .seed/site", "match": m_missing_module, "apply": a_missing_module},
    {"name": "run from the folder where the file is", "match": m_wrong_folder, "apply": a_wrong_folder},
    {"name": "retry a transient failure", "match": m_transient, "apply": a_transient},
]


def all_heals():
    extra = os.path.join(ROOT, "seed_heals.py")
    if os.path.exists(extra):
        ns = {}
        exec(compile(open(extra).read(), extra, "exec"), ns)
        return ns.get("HEALS", []) + HEALS
    return HEALS


def drop_undo(undo):
    """Remove what a rejected or undone heal added inside .seed/."""
    for name in (undo or {}).get("files", []):
        p = os.path.join(HOME, "site", name)
        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else (os.path.exists(p) and os.remove(p))


# ---------------------------------------------------------------- one life of a command

def seed_run(cmd):
    key = (START + ": " if START != "." else "") + " ".join(cmd)
    memory = load("memory.json", {})
    mem = memory.get(key, {"e_prev": None, "e_last": None, "runs": 0, "state": {}})
    st = mem["state"]
    expected = mem["e_last"]

    rc, out = run(cmd, st)
    e = error_size(rc, out)
    walk = [mem["e_prev"], mem["e_last"], e]
    tried = set()
    for rnd in range(MAX_ROUNDS):
        if e == 0:
            break
        heal = next(((h, c) for h in all_heals() if (h["name"], str(c := h["match"](out))) not in tried and c), None)
        if heal is None:
            observe(**{"class": "Unknown"}, boundary=key, observation=f"error {e}, no heal matches",
                    assumption="one of the known heals fits this error", outcome="reported")
            break
        h, cand = heal
        tried.add((h["name"], str(cand)))
        new_st, undo = h["apply"](cand, st)
        if new_st is None:
            observe(**{"class": "Representation"}, boundary=key, observation=f"{h['name']}: could not apply to {cand}",
                    transformation=h["name"], outcome="skipped")
            continue
        rc2, out2 = run(cmd, new_st)
        e2 = error_size(rc2, out2)
        new_kinds = kinds(out2) - kinds(out)
        fixed = kinds(out) - kinds(out2)
        r1, r2 = reach(out), reach(out2)
        # the pull: fewer errors and nothing new broken, or the same count with the
        # targeted error gone and the run getting further (the next error was hidden behind it)
        uncovered = e2 == e and fixed and r1 is not None and r2 is not None and r2 > r1
        kept = (e2 < e and not new_kinds) or bool(uncovered)
        observe(**{"class": "Representation"}, boundary=key, observation=f"error {e} -> {e2} after {h['name']} ({cand})",
                invariant=("got further: next error uncovered" if uncovered else "error shrank, no new kind") if kept else
                f"VIOLATED: {'grew or stayed' if e2 >= e else ''} {sorted(new_kinds) if new_kinds else ''}".strip(),
                transformation=h["name"], outcome="kept" if kept else "undone (heading for the anti-home)")
        if kept:
            twin_append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "command": key, "heal": h["name"],
                         "candidate": str(cand), "error": [e, e2], "undo": undo,
                         "state_before": st})
            st, rc, out, e = new_st, rc2, out2, e2
            walk.append(e)
        else:
            drop_undo(undo)

    # the walk over this command's remembered errors, and the momentum (actual - expected)
    seq = [x for x in walk if x is not None]
    state = walk_state(*([None] * 3 + seq)[-3:])
    gap = None if expected is None else e - expected
    mem.update(e_prev=mem["e_last"], e_last=e, runs=mem["runs"] + 1, state=st)
    memory[key] = mem
    save("memory.json", memory)
    sys.stdout.write(out)
    print(f"\n◯ seed :: error {e}  expected {expected if expected is not None else '-'}  "
          f"momentum {('%+d' % gap) if gap is not None else '-'}  walk {seq}  {state}", file=sys.stderr)
    return rc


def status():
    memory = load("memory.json", {})
    for k, m in memory.items():
        print(f"{k}\n  runs {m['runs']}  last error {m['e_last']}  run as {m['state'] or 'given'}")
    for r in twin_records():
        print(f"twin  {r['time']}  {r['heal']} ({r['candidate']})  error {r['error'][0]} -> {r['error'][1]}")


def undo():
    recs = twin_records()
    if not recs:
        print("nothing to undo"); return 1
    r = recs[-1]
    memory = load("memory.json", {})
    if r["command"] in memory:
        memory[r["command"]]["state"] = r["state_before"]
        save("memory.json", memory)
    drop_undo(r["undo"])
    with open(_p("twin.jsonl"), "w") as f:
        f.writelines(json.dumps(x) + "\n" for x in recs[:-1])
    print(f"undone: {r['heal']} ({r['candidate']}) for `{r['command']}`")
    return 0


def hook(cmd):
    hooks = os.path.join(ROOT, ".git", "hooks")
    if not os.path.isdir(hooks):
        sys.exit("seed --hook needs a git repository")
    path = os.path.join(hooks, "post-commit")
    line = "seed " + " ".join(cmd)
    old = open(path).read() if os.path.exists(path) else "#!/bin/sh\n"
    if line not in old:
        with open(path, "w") as f:
            f.write(old.rstrip("\n") + "\n" + line + " || true\n")
        os.chmod(path, 0o755)
    print(f"◯ seed :: every commit now runs `{line}`")
    return 0


def main():
    a = sys.argv[1:]
    if a[:1] == ["--"]:
        a = a[1:]
    if not a or a[0] in ("-h", "--help"):
        print(HELP, end="")
        return 0 if a else 2
    if a[0] == "--version":
        print(__version__); return 0
    if a[0] == "--status":
        return status()
    if a[0] == "--undo":
        return undo()
    if a[0] == "--hook":
        if len(a) < 2:
            sys.exit("Usage: seed --hook <command ...>")
        return hook(a[1:])
    return seed_run(a)


if __name__ == "__main__":
    sys.exit(main())
