#!/usr/bin/env python3
"""Subagent notice at subagent_at with a configurable firmer repeat (G28).

G28 replaces G1: an Agent-tool subagent gets its context-watch notice from its
own transcript at subagent_at (G23) and hands over per G24. One firmer repeat
fires subagent_repeat_after tokens later, 20000 by default and settable in the
thresholds files (project over user). No notice says /clear or touches the
parent checkpoint.

Run: python3 -m pytest -q tests/test_subagent_repeat.py"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_context_watch_subagent_notice as notice  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "session-handoff", "hooks"))
import context_watch  # noqa: E402


class SubagentRepeat(notice.SubagentCase):
    def user_file(self, data):
        path = os.path.join(self.tmp, ".context-watch", "thresholds.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(data, f)

    def project_file(self, data):
        with open(os.path.join(self.tmp, ".context-watch.json"), "w") as f:
            json.dump(data, f)

    def assert_repeat_at(self, limit, lead):
        self.write_sub([20000, limit])
        first = self.context(self.run_hook())
        self.assertIn("handover point", first)
        self.write_sub([20000, limit + lead - 1])
        self.assertEqual(self.run_hook(), "")
        self.write_sub([20000, limit + lead])
        second = self.context(self.run_hook())
        self.assertIn("stop now", second.lower())
        self.assertIn("planned handover", second.lower())
        for msg in (first, second):
            self.assertNotIn("/clear", msg)
            self.assertIn("never claim, supersede or edit the parent", msg.lower())
        self.write_sub([20000, limit + 3 * lead])
        self.assertEqual(self.run_hook(), "")  # one repeat only
        self.assertEqual(self.parent_latches(), [])
        self.assertFalse(os.path.isdir(os.path.join(self.tmp, ".handoffs")))

    def test_default_repeat_after_is_20000(self):
        self.assertEqual(context_watch.SUBAGENT_REPEAT_AFTER_DEFAULT, 20000)
        self.assert_repeat_at(160000, 20000)

    def test_user_file_sets_repeat_after(self):
        self.user_file({"subagent_repeat_after": 5000})
        self.assert_repeat_at(160000, 5000)

    def test_project_file_wins_over_user_file(self):
        self.user_file({"subagent_repeat_after": 5000, "subagent_at": 100000})
        self.project_file({"subagent_repeat_after": 8000})
        self.assert_repeat_at(100000, 8000)

    def test_invalid_repeat_after_falls_back_to_default(self):
        for bad in (0, -1, True, "9000"):
            with self.subTest(bad=bad):
                self.user_file({"subagent_repeat_after": bad})
                with mock.patch.dict(os.environ, {"HOME": self.tmp}):
                    self.assertEqual(context_watch.subagent_repeat_after(self.tmp), 20000)

    def test_repeat_after_is_not_a_model_threshold(self):
        self.user_file({"subagent_repeat_after": 5000})
        with mock.patch.dict(os.environ, {"HOME": self.tmp}):
            self.assertNotIn("subagent_repeat_after", context_watch._load_config_files(self.tmp))


if __name__ == "__main__":
    unittest.main()
