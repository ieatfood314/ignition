import os
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
import json
import threading

from tests import _path  # noqa: F401
from screen import core, tracker
from screen.tracker import BrowserFocus, Recorder
from screen.physical_input import EVENT, activity, bitmap, trusted_device, useful_device

T = 1_780_000_000.0  # an arbitrary moment


class BrowserFocusTest(unittest.TestCase):
    def test_browser_urls_are_read_afresh_instead_of_cached_with_the_caption(self):
        reader = Mock()
        reader.host.side_effect = ["duckduckgo.com", "reddit.com"]
        focus = BrowserFocus(reader)
        focus.report("zen", "Reddit — Zen Browser", 42)
        self.assertEqual(focus.read(), ("zen", "duckduckgo.com"))
        self.assertEqual(focus.read(), ("zen", "reddit.com"))

    def test_a_transient_empty_read_keeps_the_last_good_site(self):
        reader = Mock()
        reader.host.side_effect = ["reddit.com", ""]
        focus = BrowserFocus(reader)
        focus.report("zen", "Reddit — Zen Browser", 42)
        self.assertEqual(focus.read(), ("zen", "reddit.com"))
        self.assertEqual(focus.read(), ("zen", "reddit.com"))

    def test_a_different_caption_does_not_inherit_the_previous_site(self):
        reader = Mock()
        reader.host.side_effect = ["reddit.com", ""]
        focus = BrowserFocus(reader)
        focus.report("zen", "Reddit — Zen Browser", 42)
        self.assertEqual(focus.read(), ("zen", "reddit.com"))
        focus.report("zen", "An unknown page — Zen Browser", 42)
        self.assertEqual(focus.read(), ("zen", ""))

    def test_a_known_site_in_the_caption_remains_the_fallback(self):
        reader = Mock()
        reader.host.return_value = ""
        focus = BrowserFocus(reader)
        focus.report("zen", "Reddit — Zen Browser", 42)
        self.assertEqual(focus.read(), ("zen", "Reddit"))


class RecorderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = core.open_db(os.path.join(self.tmp.name, "t.db"))
        self.r = Recorder(self.db, "desk-1")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def spans(self):
        return [(round((s - T * 1000) / 1000), round((e - T * 1000) / 1000), app, site)
                for s, e, app, site in self.db.execute("SELECT start, end, app, site FROM spans ORDER BY start")]

    def run_for(self, start, seconds):
        """Heartbeats every five seconds, as the daemon gives."""
        t = start
        while t < start + seconds:
            t += 5
            self.r.beat(t)
        return t

    def test_focus_changes_make_spans(self):
        self.r.set_focus("kitty", "", T)
        self.run_for(T, 60)
        self.r.set_focus("zen", "YouTube", T + 60)
        self.run_for(T + 60, 30)
        self.r.stop(T + 90)
        self.assertEqual(self.spans(), [(0, 60, "kitty", ""), (60, 90, "zen", "YouTube")])

    def test_a_tab_change_is_a_new_span(self):
        self.r.set_focus("zen", "YouTube", T)
        self.run_for(T, 40)
        self.r.set_focus("zen", "Reddit", T + 40)
        self.run_for(T + 40, 10)
        self.r.stop(T + 50)
        self.assertEqual(self.spans(), [(0, 40, "zen", "YouTube"), (40, 50, "zen", "Reddit")])

    def test_passing_through_a_window_leaves_no_trace(self):
        self.r.set_focus("kitty", "", T)
        self.run_for(T, 10)
        self.r.set_focus("dolphin", "", T + 10)
        self.r.set_focus("zen", "Reddit", T + 10.4)
        self.run_for(T + 10.4, 10)
        self.r.stop(T + 20.4)
        self.assertEqual([s[2] for s in self.spans()], ["kitty", "zen"])

    def test_the_desktop_itself_is_nobody(self):
        self.r.set_focus("kitty", "", T)
        self.run_for(T, 30)
        self.r.set_focus("plasmashell", "", T + 30)
        self.run_for(T + 30, 600)
        self.r.stop(T + 630)
        self.assertEqual(self.spans(), [(0, 30, "kitty", "")])

    def test_lock_stops_the_clock(self):
        self.r.set_focus("kitty", "", T)
        self.run_for(T, 100)
        self.r.set_locked(True, T + 100)
        self.run_for(T + 100, 300)
        self.r.set_locked(False, T + 400)
        self.run_for(T + 400, 50)
        self.r.stop(T + 450)
        self.assertEqual(self.spans(), [(0, 100, "kitty", ""), (400, 450, "kitty", "")])

    def test_agent_use_stops_the_clock(self):
        self.r.set_focus("kitty", "", T)
        self.run_for(T, 30)
        self.r.set_agent(True, T + 30)
        self.run_for(T + 30, 600)
        self.r.set_agent(False, T + 630)
        self.run_for(T + 630, 50)
        self.r.stop(T + 680)
        self.assertEqual(self.spans(), [(0, 30, "kitty", ""), (630, 680, "kitty", "")])

    def test_walking_away_is_dated_back_to_the_last_input(self):
        self.r.set_focus("kitty", "", T)
        t = self.run_for(T, 400)
        self.r.set_idle(True, t, since=t - 180)   # the compositor says: nothing for three minutes
        self.run_for(t, 1200)
        self.r.set_idle(False, t + 1200)
        self.run_for(t + 1200, 60)
        self.r.stop(t + 1260)
        self.assertEqual(self.spans(), [(0, 220, "kitty", ""), (1600, 1660, "kitty", "")])

    def test_a_few_minutes_of_reading_is_not_walking_away(self):
        self.r.set_focus("zen", "Wikipedia", T)
        t = self.run_for(T, 400)
        self.r.set_idle(True, t, since=t - 180)
        self.r.set_idle(False, t + 60)            # back four minutes after the last touch
        self.run_for(t + 60, 40)
        self.r.stop(t + 100)
        self.assertEqual(self.spans(), [(0, 500, "zen", "Wikipedia")])

    def test_coming_back_somewhere_else_does_not_stitch(self):
        self.r.set_focus("zen", "Wikipedia", T)
        t = self.run_for(T, 400)
        self.r.set_idle(True, t, since=t - 180)
        self.r.set_focus("kitty", "", t + 30)
        self.r.set_idle(False, t + 60)
        self.run_for(t + 60, 40)
        self.r.stop(t + 100)
        self.assertEqual(self.spans(), [(0, 220, "zen", "Wikipedia"), (460, 500, "kitty", "")])

    def test_an_inhibitor_change_does_not_restart_an_idle_night(self):
        inhibited = [True]
        idle = tracker.IdleGate(self.r, lambda: inhibited[0])
        self.r.set_focus("kitty", "", T)
        t = self.run_for(T, 120)
        idle.raw(True, t)                         # the input-only watch has decided nobody is there
        inhibited[0] = False
        idle.normal(False, t + 60)                # an inhibitor change, not keyboard or pointer input
        idle.apply(t + 60)
        t = self.run_for(t + 60, 420)
        idle.normal(False, t)
        idle.raw(False, t)                        # actual input returns
        self.run_for(t, 60)
        self.r.stop(t + 60)
        self.assertEqual(self.spans(), [(0, 120, "kitty", ""), (600, 660, "kitty", "")])

    def test_long_idle_never_stitches_back_into_active_time(self):
        idle = tracker.IdleGate(self.r, lambda: True)
        self.r.set_focus("zen", "Proton Mail", T)
        t = self.run_for(T, 120)
        idle.raw(True, t)                         # stands in for the two-hour input-only timeout
        idle.raw(False, t + 60)
        self.run_for(t + 60, 60)
        self.r.stop(t + 120)
        self.assertEqual(self.spans(), [(0, 120, "zen", "Proton Mail"), (180, 240, "zen", "Proton Mail")])

    def test_short_agent_session_stays_paused_until_fresh_input(self):
        agents = tracker.AgentGate(self.r)
        self.r.set_focus("zen", "Proton Mail", T)
        self.run_for(T, 30)
        agents.note_remote(T + 30)                # SessionNew catches a session the next poll could miss
        agents.update(False, False, T + 31)
        agents.input(T + 32)                      # trailing synthetic input still belongs to the agent
        self.run_for(T + 31, 1269)
        self.assertFalse(self.r.active)
        agents.input(T + 1300)                    # input after a genuine 20-minute agent-free gap
        self.run_for(T + 1300, 50)
        self.r.stop(T + 1350)
        self.assertEqual(self.spans(), [(0, 30, "zen", "Proton Mail"), (1300, 1350, "zen", "Proton Mail")])

    def test_recurring_agent_sessions_do_not_release_the_pause(self):
        agents = tracker.AgentGate(self.r)
        self.r.set_focus("zen", "Proton Mail", T)
        agents.note_remote(T + 30)
        for t in (900, 1800):                     # nas's observed agent sessions recur every 15 minutes
            agents.note_remote(T + t)
            agents.update(False, False, T + t + 1)
            agents.input(T + t + 100)
            self.assertTrue(self.r.agent)
            self.assertFalse(self.r.active)
        agents.input(T + 3001)
        self.assertFalse(self.r.agent)

    def test_person_can_work_while_agents_and_ssh_sessions_run(self):
        agents = tracker.AgentGate(self.r)
        self.r.set_focus("zen", "Wikipedia", T)
        agents.update(True, True, T)
        self.assertFalse(self.r.active)
        agents.physical_input(T + 10)
        self.assertTrue(self.r.active)
        self.run_for(T + 10, 120)
        agents.note_remote(T + 130)
        agents.update(True, True, T + 130)
        self.assertTrue(self.r.active)
        self.run_for(T + 130, 70)
        agents.physical_input(T + 200)
        self.run_for(T + 200, 100)
        self.r.stop(T + 300)
        self.assertEqual(self.spans(), [(10, 300, "zen", "Wikipedia")])

    def test_human_presence_expires_even_if_agent_keeps_moving_mouse(self):
        agents = tracker.AgentGate(self.r)
        self.r.set_focus("kitty", "", T)
        agents.update(True, True, T)
        agents.physical_input(T + 1)
        self.run_for(T + 1, 300)
        agents.update(True, True, T + 301)
        agents.input(T + 302)  # compositor/synthetic input is not hardware evidence
        self.assertFalse(self.r.active)
        agents.physical_input(T + 350)
        self.assertTrue(self.r.active)

    def test_person_watching_video_is_not_hidden_by_background_agents(self):
        agents = tracker.AgentGate(self.r, lambda: True)
        self.r.set_focus("zen", "YouTube", T)
        agents.update(True, False, T)
        agents.physical_input(T + 1)
        agents.update(True, False, T + 600)
        self.assertTrue(self.r.active)
        agents.update(True, False, T + tracker.WATCHING_LIMIT + 1)
        self.assertFalse(self.r.active)

    def test_suspend_ends_the_span_at_the_last_heartbeat(self):
        self.r.set_focus("kitty", "", T)
        t = self.run_for(T, 100)
        self.r.beat(t + 8 * 3600)                 # the lid was shut for eight hours
        self.run_for(t + 8 * 3600, 20)
        self.r.stop(t + 8 * 3600 + 20)
        self.assertEqual(self.spans(), [(0, 100, "kitty", ""), (28900, 28920, "kitty", "")])

    def test_every_change_is_queued_for_the_hub(self):
        self.r.set_focus("kitty", "", T)
        self.run_for(T, 20)
        self.r.set_focus("zen", "Reddit", T + 20)
        self.run_for(T + 20, 20)
        self.r.stop(T + 40)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 2)


class IdleWatchTest(unittest.TestCase):
    def test_reconnect_is_not_evidence_of_real_input(self):
        calls = []
        watch = tracker.IdleWatch([
            (180, False, lambda quiet: calls.append("normal")),
            (1, True, lambda quiet: calls.append("input"), True),
        ])
        watch._all_awake()
        self.assertEqual(calls, ["normal"])


class UploaderTest(unittest.TestCase):
    setUp = RecorderTest.setUp
    tearDown = RecorderTest.tearDown
    run_for = RecorderTest.run_for

    def test_unacknowledged_rows_stay_in_outbox(self):
        self.r.set_focus("kitty", "", T)
        self.run_for(T, 20)
        uploader = tracker.Uploader(self.db, threading.RLock(), "desk-1", "desk", "http://example.invalid")
        uploader.names.index = {}
        for answer in ({}, {"ok": True, "spans": 0, "legacy": 0}, ["unexpected"]):
            with patch.object(tracker.urllib.request, "urlopen") as request:
                request.return_value.__enter__.return_value.read.return_value = json.dumps(answer).encode()
                self.assertFalse(uploader.push(False))
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)
        with patch.object(tracker.urllib.request, "urlopen") as request:
            request.return_value.__enter__.return_value.read.return_value = b'{"ok":true,"spans":1,"legacy":0}'
            self.assertTrue(uploader.push(False))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)


class AgentProcessTest(unittest.TestCase):
    def test_disappearing_session_does_not_hide_other_remote_sessions(self):
        class Gone(Exception):
            def get_dbus_name(self):
                return "org.freedesktop.DBus.Error.UnknownObject"

        class Session:
            def __init__(self, gone):
                self.gone = gone

            def Get(self, *args, **kwargs):
                if self.gone:
                    raise Gone()
                return True

        class Bus:
            def get_object(self, service, path, **kwargs):
                if path == "/org/freedesktop/login1":
                    return self
                return Session(path == "/gone")

            def ListSessions(self, **kwargs):
                return [("1", 1000, "user", "", "/gone"), ("2", 1000, "user", "", "/live")]

        self.assertTrue(tracker.remote_agent_session(Bus()))

    def process(self, root, pid, command, cgroup):
        directory = os.path.join(root, str(pid))
        os.makedirs(directory)
        with open(os.path.join(directory, "comm"), "w") as f:
            f.write(command + "\n")
        with open(os.path.join(directory, "cgroup"), "w") as f:
            f.write(cgroup + "\n")

    def test_only_an_agent_turn_counts_not_the_t3_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.process(tmp, 10, "node-MainThread", "0::/user.slice/user@1000.service/app.slice/t3code.service\n")
            self.assertFalse(tracker.t3_agent_running(tmp))
            self.process(tmp, 11, "opencode", "0::/user.slice/user@1000.service/app.slice/other.service\n")
            self.assertFalse(tracker.t3_agent_running(tmp))
            self.process(tmp, 12, "claude", "0::/user.slice/user@1000.service/app.slice/t3code.service\n")
            self.assertTrue(tracker.t3_agent_running(tmp))

    def test_agent_scopes_used_by_current_t3_are_recognized(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.process(tmp, 12, "opencode", "0::/user.slice/app-t3code.slice/app-t3code-agents.slice/t3code-opencode-123.scope")
            self.assertTrue(tracker.t3_agent_running(tmp))


class PhysicalInputTest(unittest.TestCase):
    def test_sysfs_bitmap_words_keep_their_zero_padding(self):
        import struct
        self.assertEqual(bitmap("1 0"), 1 << (struct.calcsize("@L") * 8))

    def test_power_button_alone_is_not_input_coverage(self):
        self.assertFalse(useful_device(1 << 1, 1 << 116))
        self.assertTrue(useful_device(1 << 1, 1 << 30))
        self.assertTrue(useful_device(1 << 2, 0))
        self.assertTrue(useful_device(1 << 3, 0))

    def test_virtual_agent_input_is_not_human(self):
        base = "/sys/devices/virtual/input/input1/event1"
        for name in ("ydotoold virtual device", "Deskflow", "unknown", "ContextScroll virtual: ydotoold virtual device"):
            self.assertFalse(trusted_device(base, name), name)
        for name in ("kanata", "ContextScroll virtual: kanata", "ContextScroll virtual: key passthrough: Razer Keyboard"):
            self.assertTrue(trusted_device(base, name), name)
        self.assertTrue(trusted_device("/sys/devices/pci0000/usb/input1/event1", "Razer Keyboard"))

    def test_only_presence_events_count_and_no_contents_are_returned(self):
        def event(kind, code, value):
            return EVENT.pack(0, 0, kind, code, value)
        self.assertTrue(activity(event(1, 30, 1)))
        self.assertTrue(activity(event(2, 0, 2)))
        self.assertTrue(activity(event(3, 57, 12)))
        for data in (event(0, 0, 0), event(1, 30, 0), event(1, 30, 2), event(3, 0, 100), event(3, 57, -1), b"x"):
            self.assertFalse(activity(data))


class ImportTest(unittest.TestCase):
    def test_waytime_history_comes_over_once_without_the_desktop(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_path = os.path.join(tmp, "waytime.db")
            old = sqlite3.connect(old_path)
            old.execute("CREATE TABLE usage (date TEXT, app TEXT, seconds REAL)")
            old.execute("CREATE TABLE sites (date TEXT, site TEXT, seconds REAL)")
            old.executemany("INSERT INTO usage VALUES (?,?,?)", [
                ("2026-07-04", "zen", 3600), ("2026-07-04", "plasmashell", 50000), ("2026-07-05", "kitty", 60)])
            old.execute("INSERT INTO sites VALUES ('2026-07-04', 'YouTube', 1800)")
            old.commit()
            old.close()
            db = core.open_db(os.path.join(tmp, "new.db"))
            self.assertEqual(tracker.import_waytime(db, "desk-1", old_path), 3)
            self.assertEqual(tracker.import_waytime(db, "desk-1", old_path), 0)
            rows = db.execute("SELECT date, app, seconds FROM legacy ORDER BY date, app").fetchall()
            self.assertEqual(rows, [("2026-07-04", "site:YouTube", 1800.0), ("2026-07-04", "zen", 3600.0),
                                    ("2026-07-05", "kitty", 60.0)])
            db.close()


if __name__ == "__main__":
    unittest.main()
