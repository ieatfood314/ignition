import importlib.util
import unittest
from pathlib import Path
from unittest import mock


spec = importlib.util.spec_from_file_location("ignition_enforcer", Path(__file__).parents[1] / "enforcer/ignition-enforcer.py")
enforcer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(enforcer)


class OfflineBurn(unittest.TestCase):
    def test_cached_countdown_locks_on_time(self):
        obj = enforcer.Enforcer.__new__(enforcer.Enforcer)
        obj.session = {"session_id": "burn", "active": False, "started_at": 1100, "ends_at": 1900}
        obj.limits = {"limits": [{"id": "l-burning", "burn": True, "starts_at": 1100, "until": 1900,
                                  "sites": ["example.com"], "programs": ["vlc"], "games": False}]}
        with mock.patch.object(enforcer.time, "time", return_value=1000):
            self.assertFalse(obj.active())
            self.assertEqual(obj.closed_limits(), [])
        with mock.patch.object(enforcer.time, "time", return_value=1100):
            self.assertTrue(obj.active())
            self.assertEqual(obj.closed_limits()[0]["sites"], ["example.com"])
        with mock.patch.object(enforcer.time, "time", return_value=1900):
            self.assertFalse(obj.active())
            self.assertEqual(obj.closed_limits(), [])

    def test_legacy_cached_blocks_hold_until_unified_sync(self):
        obj = enforcer.Enforcer.__new__(enforcer.Enforcer)
        obj.session = {"session_id": "burn", "active": False, "started_at": 1100, "ends_at": 1900}
        obj.limits = {"limits": []}
        obj.legacy_block = {"sites": ["example.com"], "programs": ["vlc"], "games": False}
        obj.local_block = []
        obj.limit_since = {}
        with mock.patch.object(enforcer.time, "time", return_value=1100):
            wanted = obj.wanted()
            self.assertEqual(wanted["vlc"][0], 1100)


class DesktopNudges(unittest.TestCase):
    def test_only_first_process_of_a_new_launch_nudges(self):
        obj = enforcer.Enforcer.__new__(enforcer.Enforcer)
        obj.nudges = {"programs": ["steam"], "things": ["Read a chapter", "Go outside"]}
        obj.nudge_running = None
        obj.notify = mock.Mock()
        obj.scan = mock.Mock(side_effect=[
            ([(10, "steam", 1000, 1000)], {}),  # already running at startup: baseline only
            ([(10, "steam", 1000, 1000), (11, "steam", 1001, 1000)], {}),  # a helper isn't a new launch
            ([], {}),
            ([(12, "steam", 1002, 1000)], {}),
        ])
        obj.nudge_processes()
        obj.nudge_processes()
        obj.nudge_processes()
        obj.nudge_processes()
        obj.notify.assert_called_once_with(
            "Maybe do something else.", "You opened Steam.\n\n• Read a chapter\n• Go outside",
            urgency="normal", throttle=False,
        )

    def test_no_targets_means_no_process_scan(self):
        obj = enforcer.Enforcer.__new__(enforcer.Enforcer)
        obj.nudges = {"programs": [], "things": []}
        obj.nudge_running = {"steam"}
        obj.scan = mock.Mock()
        obj.nudge_processes()
        obj.scan.assert_not_called()
        self.assertEqual(obj.nudge_running, set())


if __name__ == "__main__":
    unittest.main()
