#!/usr/bin/env python3
"""#214: end-of-turn liveness gate. A Stop must not end a turn while this
agent's own AgentsRoom assignment is accepted/in_progress and no recorded run
is live. Blocks once per assignment state; never loops; fails open.

Run: python3 -m pytest tests/test_liveness_gate.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.join(HERE, "..", "skills", "session-handoff", "hooks")
HOOK = os.path.join(HOOKS, "context_watch.py")
GATE = os.path.join(HOOKS, "liveness_gate.py")
AGENT = "agent-test-1"
ASG = "asg-test-0001"
CLEAN = ("HANDOFF_AT", "AUTORESUME", "HANDOFF_AUTO", "HANDOFF_AUTO_RUNNER", "TMUX_PANE",
         "AGENTSROOM_AGENT_ID", "HANDOFF_TERMINAL_ID", "HANDOFF_SESSION_ID", "CLAUDE_CODE_SESSION_ID")


class LivenessGate(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = os.path.realpath(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.sid = "sess-liveness"
        self.codex = False

    # ---- fixtures
    def assignment(self, *states, delegate=AGENT, raw=None):
        d = os.path.join(self.tmp, ".agentsroom", "agent-mail", "assignments")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, ASG + ".json")
        with open(path, "w") as f:
            if raw is not None:
                f.write(raw)
            else:
                json.dump({"v": 1, "id": ASG, "delegate": delegate, "delegator": "agent-chief",
                           "title": "Do the thing", "history": [
                               {"at": i, "by": delegate, "kind": "state", "state": s}
                               for i, s in enumerate(states)]}, f)

    def session_file(self, **fields):
        d = os.path.join(self.tmp, ".agentsroom", "sessions")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, AGENT + ".json"), "w") as f:
            json.dump(fields, f)

    def env(self, agent=True):
        env = {k: v for k, v in os.environ.items() if k not in CLEAN}
        env.update(HOME=self.tmp, TMPDIR=self.tmp, CONTEXT_WATCH_LOG="0", CONTEXT_WATCH_JEV="0",
                   CONTEXT_WATCH_AGENT="codex" if self.codex else "claude")
        if agent:
            env["AGENTSROOM_AGENT_ID"] = AGENT
        return env

    def running(self, *args, agent=True):
        p = subprocess.run([sys.executable, GATE, "running", *args], cwd=self.tmp, env=self.env(agent),
                           capture_output=True, text=True, timeout=30)
        return p

    def stop(self, agent=True, active=False, sid=None):
        evt = {"hook_event_name": "Stop", "session_id": sid or self.sid, "cwd": self.tmp,
               "transcript_path": "", "stop_hook_active": active}
        p = subprocess.run([sys.executable, HOOK], input=json.dumps(evt), env=self.env(agent),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = p.stdout.strip()
        return json.loads(out) if out else {}

    def assertBlocks(self, out):
        self.assertEqual(out.get("decision"), "block", out)
        self.assertIn(ASG, out.get("reason", ""))

    def assertAllows(self, out):
        self.assertNotEqual(out.get("decision"), "block", out)

    # ---- blocking
    def test_in_progress_without_intent_blocks_once(self):
        self.assignment("issued", "in_progress")
        self.assertBlocks(self.stop())
        self.assertAllows(self.stop())  # same state already claimed: no second block

    def test_accepted_blocks(self):
        self.assignment("issued", "accepted")
        self.assertBlocks(self.stop())

    def test_new_state_change_rearms(self):
        self.assignment("issued", "in_progress")
        self.assertBlocks(self.stop())
        self.assignment("issued", "in_progress", "in_progress")
        self.assertBlocks(self.stop())

    def test_codex_blocks_too(self):
        self.codex = True
        self.assignment("issued", "in_progress")
        self.assertBlocks(self.stop())

    def test_stop_hook_active_never_blocks(self):
        self.assignment("issued", "in_progress")
        self.assertAllows(self.stop(active=True))
        self.assertBlocks(self.stop())  # the continuation did not spend the claim

    def test_note_entries_do_not_rearm(self):
        # Review gap 4: only state changes re-arm the claim, not progress notes.
        self.assignment("issued", "in_progress")
        self.assertBlocks(self.stop())
        path = os.path.join(self.tmp, ".agentsroom", "agent-mail", "assignments", ASG + ".json")
        with open(path) as f:
            doc = json.load(f)
        doc["history"].append({"at": 9, "by": AGENT, "kind": "note", "note": "progress"})
        with open(path, "w") as f:
            json.dump(doc, f)
        self.assertAllows(self.stop())

    def test_intent_recorded_in_worktree_counts_from_main_checkout(self):
        # Review gap 1: run intents live at the common root, so a run recorded
        # from a linked worktree is seen by a Stop whose cwd is elsewhere.
        self.assignment("issued", "in_progress")
        git = ["git", "-C", self.tmp, "-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "init"], check=True)
        wt = os.path.join(self.tmp, "wt")
        subprocess.run(git + ["worktree", "add", "-q", wt], check=True)
        log = os.path.join(self.tmp, "run.log")
        with open(log, "w") as f:
            f.write("working\n")
        p = subprocess.run([sys.executable, GATE, "running", "--assignment", ASG, "--log", log],
                           cwd=wt, env=self.env(), capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertAllows(self.stop())

    def test_child_cli_session_neither_blocks_nor_spends_claim(self):
        # Ben's decision on review gap 2 (session match): a nested CLI that
        # inherits AGENTSROOM_AGENT_ID ends turns under its own session id.
        self.assignment("issued", "in_progress")
        log = os.path.join(self.tmp, "old.log")
        with open(log, "w") as f:
            f.write("x\n")
        os.utime(log, (time.time() - 3600, time.time() - 3600))
        env = dict(self.env(), HANDOFF_SESSION_ID=self.sid)
        p = subprocess.run([sys.executable, GATE, "running", "--assignment", ASG, "--log", log],
                           cwd=self.tmp, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertAllows(self.stop(sid="child-session"))
        self.assertBlocks(self.stop())  # the owner's claim was not spent by the child

    # ---- allowing
    def test_submitted_or_blocked_allows(self):
        for st in ("submitted", "blocked", "verified", "closed", "rejected"):
            self.assignment("issued", "in_progress", st)
            self.assertAllows(self.stop())

    def test_other_delegate_allows(self):
        self.assignment("issued", "in_progress", delegate="agent-someone-else")
        self.assertAllows(self.stop())

    def test_no_agentsroom_env_allows(self):
        self.assignment("issued", "in_progress")
        self.assertAllows(self.stop(agent=False))

    def test_needs_input_allows(self):
        self.assignment("issued", "in_progress")
        self.session_file(needsInput=True, waitingOnAgent=False)
        self.assertAllows(self.stop())

    def test_waiting_on_agent_allows(self):
        self.assignment("issued", "in_progress")
        self.session_file(needsInput=False, waitingOnAgent=True)
        self.assertAllows(self.stop())

    def test_live_pid_allows(self):
        self.assignment("issued", "in_progress")
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(proc.kill)
        log = os.path.join(self.tmp, "run.log")
        open(log, "w").close()
        os.utime(log, (time.time() - 3600, time.time() - 3600))  # stale log, live pid
        p = self.running("--assignment", ASG, "--log", log, "--pid", str(proc.pid))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertAllows(self.stop())

    def test_fresh_log_allows_and_done_marker_or_stale_blocks(self):
        self.assignment("issued", "in_progress")
        log = os.path.join(self.tmp, "run.log")
        with open(log, "w") as f:
            f.write("step 1\n")
        self.assertEqual(self.running("--assignment", ASG, "--log", log, "--done-marker", "ALL-DONE").returncode, 0)
        self.assertAllows(self.stop())
        with open(log, "a") as f:
            f.write("ALL-DONE\n")
        self.assertBlocks(self.stop())  # run finished: re-state the assignment

    def test_stale_log_dead_pid_blocks(self):
        self.assignment("issued", "in_progress")
        log = os.path.join(self.tmp, "run.log")
        open(log, "w").close()
        os.utime(log, (time.time() - 3600, time.time() - 3600))
        self.assertEqual(self.running("--assignment", ASG, "--log", log, "--pid", "999999").returncode, 0)
        out = self.stop()
        self.assertBlocks(out)
        self.assertIn("run.log", out["reason"])

    def test_running_requires_agentsroom_and_log(self):
        self.assertNotEqual(self.running("--assignment", ASG, "--log", "x.log", agent=False).returncode, 0)
        self.assertNotEqual(self.running("--assignment", ASG).returncode, 0)

    # ---- fail open
    def test_unreadable_assignment_fails_open(self):
        self.assignment(raw="{not json")
        self.assertAllows(self.stop())

    def test_unknown_schema_fails_open(self):
        self.assignment(raw=json.dumps({"v": 99, "delegate": AGENT, "history": "?"}))
        self.assertAllows(self.stop())

    # ---- #180 coexistence
    def test_promise_guard_block_wins_and_gate_claim_survives(self):
        """#180 block (threshold notice, no checkpoint) takes the Stop; the gate
        neither blocks nor spends its claim, so it blocks on the next Stop."""
        self.assignment("issued", "in_progress")
        os.makedirs(os.path.join(self.tmp, ".handoffs"), exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in self.sid)
        with open(os.path.join(self.tmp, "context-watch-%s.fired" % safe), "w") as f:
            f.write("150000/130000/140000\n")
        out = self.stop()
        self.assertEqual(out.get("decision"), "block", out)
        self.assertIn("checkpoint", out["reason"])
        self.assertNotIn(ASG, out["reason"])
        out = self.stop()  # #180 band spent: its warning stays, the gate now blocks
        self.assertBlocks(out)
        self.assertIn("[context-watch]", out.get("systemMessage", ""))


if __name__ == "__main__":
    unittest.main()


class CodexDetection(unittest.TestCase):
    """Review gap 3: AgentsRoom Codex transcripts have no '.codex' in their path."""

    def setUp(self):
        import importlib.util
        self._saved = os.environ.pop("CONTEXT_WATCH_AGENT", None)
        self.addCleanup(lambda: self._saved is not None and os.environ.__setitem__("CONTEXT_WATCH_AGENT", self._saved))
        spec = importlib.util.spec_from_file_location("cw_detect_under_test", HOOK)
        self.cw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cw)

    def test_agentsroom_codex_path_is_codex(self):
        evt = {"transcript_path": "/Users/x/.agentsroom/codex/proj/sessions/2026/11/01/rollout-abc.jsonl"}
        self.assertEqual(self.cw.detect_agent(evt, []), "codex")

    def test_turn_id_payload_is_codex(self):
        evt = {"transcript_path": "/somewhere/rollout.jsonl", "turn_id": "t-1"}
        self.assertEqual(self.cw.detect_agent(evt, []), "codex")

    def test_claude_path_stays_claude(self):
        evt = {"transcript_path": "/Users/x/.claude/projects/p/s.jsonl"}
        self.assertEqual(self.cw.detect_agent(evt, []), "claude")
