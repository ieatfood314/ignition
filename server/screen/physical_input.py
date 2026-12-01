"""Presence from local evdev input, without retaining keys or coordinates.

Never grabs a device or injects input. Only a timestamp leaves this thread.
Physical devices and the local keyboard/mouse remappers count; arbitrary
virtual input (including agents' ydotool) does not.
"""

import glob
import os
import select
import struct
import threading
import time


EVENT = struct.Struct("@llHHi")


def bitmap(text):
    bits = struct.calcsize("@L") * 8
    return sum(int(word, 16) << (i * bits) for i, word in enumerate(reversed(text.split())))


def trusted_device(path, name):
    if "/virtual/" not in os.path.realpath(path):
        return True
    if name.startswith("ContextScroll virtual: "):
        name = name[len("ContextScroll virtual: "):]
        if name.startswith("key passthrough: "):
            name = name[len("key passthrough: "):]
        return name == "kanata" or not any(s in name.lower() for s in
                                             ("virtual", "ydotool", "uinput", "deskflow"))
    return name == "kanata"


def activity(data):
    for offset in range(0, len(data) - EVENT.size + 1, EVENT.size):
        _, _, kind, code, value = EVENT.unpack_from(data, offset)
        if kind == 1 and value == 1:  # EV_KEY press, not repeat
            return True
        if kind == 2 and value != 0:  # EV_REL movement/wheel
            return True
        if kind == 3 and code == 57 and value >= 0:  # ABS_MT_TRACKING_ID: a new touch
            return True
    return False


def useful_device(events, keys):
    """A power button or headphone jack alone cannot establish input coverage."""
    return bool(events & ((1 << 2) | (1 << 3)) or
                events & (1 << 1) and keys & ((1 << 30) | (1 << 272) | (1 << 304)))


class PhysicalInput(threading.Thread):
    def __init__(self, callback, log=print):
        super().__init__(daemon=True, name="physical-input")
        self.callback, self.log = callback, log
        self.devices = {}
        self.available = False
        self.last_input = 0.0
        self.reported = None

    def _refresh(self):
        paths = set()
        for path in glob.glob("/sys/class/input/event*"):
            try:
                with open(path + "/device/name") as f:
                    name = f.read().strip()
                with open(path + "/device/capabilities/ev") as f:
                    events = bitmap(f.read())
                with open(path + "/device/capabilities/key") as f:
                    keys = bitmap(f.read())
                if not useful_device(events, keys) or not trusted_device(path, name):
                    continue
                node = "/dev/input/" + os.path.basename(path)
                paths.add(node)
                if node not in self.devices:
                    self.devices[node] = os.open(node, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            except (OSError, ValueError):
                continue
        for node in set(self.devices) - paths:
            os.close(self.devices.pop(node))
        available = bool(self.devices)
        self.available = available
        if available != self.reported:
            self.reported = available
            self.log("watching local input for human presence" if available else
                     "local input unavailable; agent sessions excluded (check /dev/input permissions)")

    def run(self):
        refresh = 0
        while True:
            if time.monotonic() >= refresh:
                self._refresh()
                refresh = time.monotonic() + 5
            ready, _, _ = select.select(list(self.devices.values()), [], [], 1)
            touched = False
            for fd in ready:
                try:
                    data = os.read(fd, EVENT.size * 256)
                    if not data:
                        raise OSError("device disconnected")
                    touched = activity(data) or touched
                except BlockingIOError:
                    continue
                except OSError:
                    node = next((n for n, f in self.devices.items() if f == fd), None)
                    if node is not None:
                        os.close(self.devices.pop(node))
            now = time.time()
            if touched and now - self.last_input >= 0.25:
                self.last_input = now
                self.callback(now)
