import tempfile
import unittest
from pathlib import Path

from tests import _path  # noqa: F401
from ignition import App, Store, clean_settings


class NudgeSettings(unittest.TestCase):
    def test_cleaning_and_defaults(self):
        value = clean_settings({
            "nudges": {
                "apps": [
                    {"id": "com.reddit.frontpage", "label": "Reddit"},
                    {"id": "not a package"},
                    {"id": "com.reddit.frontpage", "label": "Duplicate"},
                ],
                "programs": ["steam", "not a program!", "steam", "vlc"],
                "things": [" Read a chapter ", "Read a chapter", "", "Stretch"],
            },
        })["nudges"]
        self.assertEqual([{"id": "com.reddit.frontpage", "label": "Reddit"}], value["apps"])
        self.assertEqual(["steam", "vlc"], value["programs"])
        self.assertEqual(["Read a chapter", "Stretch"], value["things"])
        self.assertEqual({"apps": [], "programs": [], "things": []}, clean_settings({})["nudges"])

    def test_store_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = App(Store(Path(tmp) / "ignition.db"))
            saved = app.put_settings({
                "nudges": {
                    "apps": [{"id": "org.example.app", "label": "Example"}],
                    "programs": ["steam"],
                    "things": ["Go outside"],
                },
            })
            self.assertEqual(saved["nudges"], app.settings()[0]["nudges"])
            self.assertEqual(saved["nudges"], app.heartbeat({"host": "test-desktop"})["nudges"])


if __name__ == "__main__":
    unittest.main()
