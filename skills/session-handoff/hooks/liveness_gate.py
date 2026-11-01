#!/usr/bin/env python3
"""End-of-turn liveness gate (#211, #214).

Stop hook check: this AgentsRoom agent's own assignment says accepted or
in_progress, yet nothing is running. The turn may not end silently: it is
blocked once per assignment state so the agent re-states the assignment as
submitted, blocked (what + who), or records a visible run.

Inputs (all read-only except this module's own files under .handoffs/.liveness):
- AGENTSROOM_AGENT_ID: no id, no gate.
- <project>/.agentsroom/agent-mail/assignments/asg-*.json: app plumbing, v1;
  current state = last history entry of kind "state".
- <cwd ancestors>/.agentsroom/sessions/<agent>.json: needsInput /
  waitingOnAgent let the turn end (waiting on the user or another agent).
- <project>/.handoffs/.liveness/<agent>.json: the run intent written by
  `liveness_gate.py running`; live = pid alive, or log written within GRACE
  seconds and its done marker not yet printed.

Never blocks a stop continued by a block (stop_hook_active) and fails open on
any error. Claim keys live in this module's own file, apart from #180's bands.

CLI:  liveness_gate.py running --assignment ASG --log PATH [--pid N] [--done-marker TEXT]
      liveness_gate.py clear"""
import argparse
import json
import os
import subprocess
import sys
import time

OPEN_STATES = ("accepted", "in_progress")
GRACE = 120  # seconds a log may stay quiet and still count as live


def _agent():
    return (os.environ.get("AGENTSROOM_AGENT_ID") or "").strip()


def _safe(name):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name)


def _roots(cwd):
    """Project roots to search: the git toplevel, then the main checkout of a
    worktree (where AgentsRoom keeps agent-mail)."""
    roots = []
    for args in (("rev-parse", "--show-toplevel"), ("rev-parse", "--path-format=absolute", "--git-common-dir")):
        try:
            out = subprocess.run(("git", "-C", cwd) + args, capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            out = ""
        if out:
            path = os.path.dirname(out) if args[-1] == "--git-common-dir" else out
            if path not in roots:
                roots.append(path)
    return roots or [cwd]


def _state_dir(cwd):
    # The common root (main checkout), not the worktree toplevel: a run recorded
    # from one worktree must count for a Stop whose cwd is another.
    return os.path.join(_roots(cwd)[-1], ".handoffs", ".liveness")


def open_assignments(cwd, agent):
    """[(id, state, state_changes, title)] for this agent's open assignments.
    Unreadable or unrecognised files are skipped (fail open)."""
    found, seen = [], set()
    for root in _roots(cwd):
        d = os.path.join(root, ".agentsroom", "agent-mail", "assignments")
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for name in names:
            if not (name.startswith("asg-") and name.endswith(".json")) or name in seen:
                continue
            seen.add(name)
            try:
                with open(os.path.join(d, name)) as f:
                    doc = json.load(f)
                if doc.get("v") != 1 or doc.get("delegate") != agent or not isinstance(doc.get("history"), list):
                    continue
                states = [h for h in doc["history"] if isinstance(h, dict) and h.get("kind") == "state"]
                state = states[-1].get("state") if states else None
            except Exception:
                continue
            if state in OPEN_STATES:
                found.append((doc.get("id") or name[:-5], state, len(states), doc.get("title") or ""))
    return found


def _session_flags(cwd, agent):
    d = os.path.abspath(cwd)
    while True:
        path = os.path.join(d, ".agentsroom", "sessions", agent + ".json")
        if os.path.exists(path):
            try:
                with open(path) as f:
                    doc = json.load(f)
                return bool(doc.get("needsInput")), bool(doc.get("waitingOnAgent"))
            except Exception:
                return False, False
        parent = os.path.dirname(d)
        if parent == d:
            return False, False
        d = parent


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except Exception:
        return False


def intent_live(intent, now=None):
    """(live, why) for a recorded run intent."""
    now = time.time() if now is None else now
    log, marker = intent.get("log") or "", intent.get("done_marker") or ""
    if marker and log:
        try:
            with open(log, errors="replace") as f:
                if marker in f.read():
                    return False, "its log %s already shows %r" % (log, marker)
        except OSError:
            pass
    if intent.get("pid") and _pid_alive(intent["pid"]):
        return True, "pid %s is alive" % intent["pid"]
    try:
        age = now - os.path.getmtime(log)
    except OSError:
        return False, "its log %s is missing" % (log or "(none)")
    if age <= GRACE:
        return True, "log written %ds ago" % age
    return False, "pid %s is not alive and its log %s is %ds old" % (intent.get("pid") or "-", log, age)


def _load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def _save(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f)
    os.replace(tmp, path)


def _identity():
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import handoff_identity
        return handoff_identity
    except Exception:
        return None


def owner_sessions(cwd, intents):
    """Sessions that speak for this tab: those its recorded runs were started
    from, plus the terminal pointer's. Empty when none is known."""
    found = {str(i.get("session") or "").strip() for i in intents.values() if isinstance(i, dict)} \
        if isinstance(intents, dict) else set()
    ident = _identity()
    if ident is not None:
        try:
            found.add(ident.terminal_session(cwd))
        except Exception:
            pass
    found.discard("")
    return found


def check(evt, claim=True):
    """Stop-hook verdict: None (allow) or {"decision": "block", "reason": ...}.
    claim=False evaluates without spending the once-per-state claim."""
    try:
        agent = _agent()
        if not agent or evt.get("stop_hook_active"):
            return None
        cwd = evt.get("cwd") or os.getcwd()
        pending = open_assignments(cwd, agent)
        if not pending:
            return None
        needs_input, waiting = _session_flags(cwd, agent)
        if needs_input or waiting:
            return None
        sdir = _state_dir(cwd)
        intents = _load(os.path.join(sdir, _safe(agent) + ".json"), {})
        # Session match (#214 review gap 2): a nested CLI inheriting this tab's
        # agent id ends turns under its own session; it is neither blocked nor
        # allowed to spend the tab's claim. Unknown owner: gate as before.
        owners = owner_sessions(cwd, intents)
        sid = str(evt.get("session_id") or "").strip()
        if owners and sid and sid not in owners:
            return None
        claims_path = os.path.join(sdir, _safe(agent) + ".claims.json")
        claims = _load(claims_path, {})
        lines = []
        for asg, state, version, title in pending:
            intent = intents.get(asg) if isinstance(intents, dict) else None
            if isinstance(intent, dict):
                live, why = intent_live(intent)
                if live:
                    continue
                detail = "its recorded run is not live (%s)" % why
            else:
                detail = "no run is recorded for it"
            key = "%s@%s" % (state, version)
            if claims.get(asg) == key:
                continue
            lines.append((asg, key, "%s (%s, %r): %s" % (asg, state, title[:80], detail)))
        if not lines:
            return None
        if claim:
            for asg, key, _ in lines:
                claims[asg] = key
            _save(claims_path, claims)
        cmd = "python3 %s running --assignment <asg> --log <path> [--pid N] [--done-marker TEXT]" % os.path.abspath(__file__)
        return {"decision": "block", "reason": (
            "[liveness-gate] This turn is ending while your assignment says work is active, but nothing is "
            "running: " + "; ".join(l for _, _, l in lines) + ". Before ending, do one: assignment_update "
            "submitted with evidence; blocked with blockedOn (what + who); or start a visible run and record "
            "it with `%s`. Waiting on the user or another agent: set needsInput / waitingOnAgent in your "
            "session file. This blocks once per assignment state." % cmd)}
    except Exception:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="liveness_gate.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("running", help="record a live run for an assignment")
    r.add_argument("--assignment", required=True)
    r.add_argument("--log", required=True)
    r.add_argument("--pid", type=int)
    r.add_argument("--done-marker", default="")
    c = sub.add_parser("clear", help="forget recorded runs (all, or one assignment)")
    c.add_argument("--assignment")
    a = ap.parse_args(argv)
    agent = _agent()
    if not agent:
        print("liveness_gate: AGENTSROOM_AGENT_ID is not set; nothing to record", file=sys.stderr)
        return 2
    path = os.path.join(_state_dir(os.getcwd()), _safe(agent) + ".json")
    intents = _load(path, {})
    if not isinstance(intents, dict):
        intents = {}
    if a.cmd == "running":
        ident = _identity()
        try:
            session = ident.default_session(os.getcwd()) if ident else ""
        except Exception:
            session = ""
        intents[a.assignment] = {"log": os.path.abspath(a.log), "pid": a.pid, "done_marker": a.done_marker,
                                 "at": time.time(), "session": session}
    elif a.assignment:
        intents.pop(a.assignment, None)
    else:
        intents = {}
    _save(path, intents)
    print(json.dumps({"outcome": "recorded" if a.cmd == "running" else "cleared", "path": path}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
