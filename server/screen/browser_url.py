"""Read only the host of the active browser page through AT-SPI.

KWin can see a window's title but not its address. Browsers expose the loaded
page's DocURL through their accessibility tree, which keeps document and post
titles out of the screen-time record. The optional address-bar fallback is for
browsers that don't expose DocURL. No page text or URL path leaves this module.
"""

import os
import re
import socket
import time

from . import core

_ADDRESS_BAR = re.compile(
    r"address(?: and search)?(?: bar)?|location bar|url bar|omnibox|search or enter address", re.I)
_DOCUMENT_ROLES = ("ROLE_DOCUMENT_WEB", "ROLE_DOCUMENT_FRAME")
_TEXT_ROLES = ("ROLE_ENTRY", "ROLE_TEXT")
_MAX_NODES = 600  # a malformed accessibility tree must not stall focus tracking


def _children(node):
    try:
        return [node.getChildAtIndex(i) for i in range(node.childCount)]
    except Exception:
        return []


def _document_url(node):
    try:
        return node.queryDocument().getAttributeValue("DocURL") or ""
    except Exception:
        return ""


def _text(node):
    try:
        return node.queryText().getText(0, -1)
    except Exception:
        return ""


def _caption_title(caption):
    """The page part of 'Page — Zen Browser', for matching a document to the active window."""
    title = str(caption or "").strip()
    for sep in core.TITLE_SEPARATORS:
        for suffix in core.BROWSER_SUFFIXES:
            ending = sep + suffix
            if title.lower().endswith(ending):
                title = title[:-len(ending)].rstrip()
                return re.sub(r"^\(\d+\+?\)\s*|\s*\(\d+\+?\)$", "", title).strip()
    return re.sub(r"^\(\d+\+?\)\s*|\s*\(\d+\+?\)$", "", title).strip()


def _host_in_window(root, atspi, caption=""):
    """The active document's host, or the address bar's host when the documents are ambiguous.

    Zen can expose background tabs alongside the selected one. Never just take the first DocURL: that can
    attribute a whole session to whichever background tab happens to come first in the tree.
    """
    stack, seen, address, documents = [root], 0, "", []
    document_roles = {getattr(atspi, role) for role in _DOCUMENT_ROLES if hasattr(atspi, role)}
    text_roles = {getattr(atspi, role) for role in _TEXT_ROLES if hasattr(atspi, role)}
    current_states = {getattr(atspi, role) for role in ("STATE_ACTIVE", "STATE_FOCUSED") if hasattr(atspi, role)}
    while stack and seen < _MAX_NODES:
        node = stack.pop()
        seen += 1
        try:
            role = node.getRole()
            if role in document_roles:
                host = core.host_from_url(_document_url(node))
                if host:
                    states = node.getState()
                    current = any(states.contains(state) for state in current_states)
                    documents.append((host, str(node.name or "").strip(), current))
            elif role in text_roles and _ADDRESS_BAR.search(str(node.name or "")):
                address = address or core.host_from_url(_text(node))
        except Exception:
            pass
        # Depth-first, in the browser's own order: browser chrome comes before page contents.
        stack.extend(reversed(_children(node)))

    current = {host for host, _, active in documents if active}
    if len(current) == 1:
        return current.pop()
    # The document's accessible name is its page title. It is compared locally and never recorded.
    titles = {_caption_title(caption), _caption_title(getattr(root, "name", ""))} - {""}
    named = {host for host, name, _ in documents if name and _caption_title(name) in titles}
    if len(named) == 1:
        return named.pop()
    hosts = {host for host, _, _ in documents}
    if len(hosts) == 1:
        return hosts.pop()
    return address


def active_host(desktop, atspi, pid, caption):
    """The host loaded in process *pid*'s active (or caption-matching) browser window."""
    if not pid:
        return ""
    app = None
    for candidate in _children(desktop):
        try:
            if candidate.get_process_id() == pid:
                app = candidate
                break
        except Exception:
            continue
    if app is None:
        return ""

    windows = _children(app)
    matching, active = [], []
    for window in windows:
        try:
            if caption and str(window.name or "") == caption:
                matching.append(window)
            if window.getState().contains(atspi.STATE_ACTIVE):
                active.append(window)
        except Exception:
            continue
    roots = matching + active
    if not roots and len(windows) == 1:
        roots = windows
    visited = set()
    for root in roots:
        if id(root) in visited:
            continue
        visited.add(id(root))
        host = _host_in_window(root, atspi, caption)
        if host:
            return host
    return ""


class Reader:
    """Lazy, optional pyatspi connection; a failure simply enables title fallback in the tracker."""

    def __init__(self):
        self.atspi = None
        self.desktop = None
        self.error = ""
        self.retry_at = 0
        self._connect()

    def _connect(self):
        self.retry_at = time.monotonic() + 30
        try:
            # A stale AT-SPI socket can make libatspi abort the whole process, not raise a Python error.
            runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
            paths = [os.path.join(runtime, "at-spi", name) for name in ("bus", "bus_0")]
            connected = False
            for path in paths:
                if not os.path.exists(path):
                    continue
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.settimeout(0.25)
                    sock.connect(path)
                connected = True
                break
            if not connected:
                raise RuntimeError("the AT-SPI bus is not accepting connections")
            import pyatspi
            self.desktop = pyatspi.Registry.getDesktop(0)
            self.atspi = pyatspi
            self.error = ""
        except Exception as e:
            self.error = str(e)

    @property
    def available(self):
        return self.desktop is not None

    def host(self, pid, caption):
        if not self.available:
            if time.monotonic() < self.retry_at:
                return ""
            self._connect()
        if not self.available:
            return ""
        try:
            return active_host(self.desktop, self.atspi, pid, caption)
        except Exception as e:
            # Accessibility calls can fail as windows and browser processes go away.
            self.error = str(e)
            return ""
