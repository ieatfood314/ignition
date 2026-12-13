import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ignition_desktop", ROOT / "desktop" / "ignition-desktop.py")
desktop = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(desktop)


class ServerTests(unittest.TestCase):
    def test_normalizes_host_and_origin(self):
        self.assertEqual(desktop.normalize_server("nas:8445/"), "http://nas:8445")
        self.assertEqual(desktop.normalize_server("https://ignition.example/"), "https://ignition.example")
        self.assertEqual(desktop.app_url("http://nas:8445"), "http://nas:8445/?desktop=1#ignite")

    def test_rejects_non_server_urls(self):
        for value in ("file:///tmp/app", "javascript:alert(1)", "https://example.test/path"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                desktop.normalize_server(value)

    def test_origin_comparison_includes_scheme_host_and_port(self):
        self.assertTrue(desktop.same_origin("https://example.test/api/ignite", "https://example.test"))
        self.assertFalse(desktop.same_origin("http://example.test/api/ignite", "https://example.test"))
        self.assertFalse(desktop.same_origin("https://other.test/", "https://example.test"))
        self.assertFalse(desktop.same_origin("https://example.test:444/", "https://example.test:443"))

    def test_offline_page_escapes_server_and_error(self):
        page = desktop.offline_html("https://example.test", "<script>alert('x')</script>")
        self.assertIn("https://example.test", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>alert", page)
        self.assertIn('href="https://example.test/?desktop=1&amp;retry=1#ignite"', page)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = {name: os.environ.get(name) for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME")}
        os.environ["XDG_CONFIG_HOME"] = str(Path(self.temp.name) / "config")
        os.environ["XDG_STATE_HOME"] = str(Path(self.temp.name) / "state")

    def tearDown(self):
        for name, value in self.old.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        self.temp.cleanup()

    def test_server_defaults_without_configuration(self):
        with mock.patch.object(desktop.Path, "read_text", side_effect=OSError("missing")):
            self.assertEqual(desktop.load_server(), desktop.DEFAULT_SERVER)

    def test_server_is_persistent_and_private(self):
        desktop.save_server("https://ignition.example")
        path = desktop.config_path()
        self.assertEqual(json.loads(path.read_text()), {"server": "https://ignition.example"})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(desktop.load_server(), "https://ignition.example")

    def test_window_state_defaults_and_round_trip(self):
        self.assertEqual(desktop.load_window(), {"width": 1180, "height": 820, "maximized": False, "zoom": 1.0})
        desktop.save_window({"width": 1440, "height": 900, "maximized": True, "zoom": 1.2})
        self.assertEqual(desktop.load_window(), {"width": 1440, "height": 900, "maximized": True, "zoom": 1.2})


if __name__ == "__main__":
    unittest.main()
