#!/usr/bin/env python3
"""ignition's native Linux desktop window, using GTK 4 and WebKitGTK 6."""

from __future__ import annotations

import argparse
import html
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit, urlunsplit

APP_ID = "ca.heeney.ignition"
DEFAULT_SERVER = "http://127.0.0.1:4580"
APP_NAME = "ignition"


def normalize_server(value: str | None) -> str:
    """Return an HTTP(S) origin, rejecting paths and browser-only URLs."""
    value = (value or DEFAULT_SERVER).strip()
    if "://" not in value:
        value = "http://" + value
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("the server must be an http:// or https:// address")
    if parts.username or parts.password:
        raise ValueError("put credentials in the server's sign-in page, not its address")
    try:
        parts.port
    except ValueError as exc:
        raise ValueError("the server has an invalid port") from exc
    path = parts.path.rstrip("/")
    if path not in ("", "/"):
        raise ValueError("use the server's address without a path")
    return urlunsplit((parts.scheme, parts.netloc, "", "", ""))


def app_url(server: str) -> str:
    return normalize_server(server) + "/?desktop=1#ignite"


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ignition"


def state_dir() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "ignition"


def data_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "ignition" / "desktop"


def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ignition" / "desktop"


def config_path() -> Path:
    return config_dir() / "desktop.json"


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream, indent=2, sort_keys=True)
            stream.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def load_server() -> str:
    configured = read_json(config_path()).get("server")
    if not configured:
        # Computers installed with --join already keep their hub address here.
        try:
            configured = json.loads(Path("/etc/ignition/enforcer.json").read_text()).get("server_url")
        except (OSError, ValueError, AttributeError):
            pass
    try:
        return normalize_server(configured)
    except ValueError:
        return DEFAULT_SERVER


def save_server(server: str) -> str:
    server = normalize_server(server)
    path = config_path()
    value = read_json(path)
    value["server"] = server
    atomic_json(path, value)
    return server


def load_window() -> dict:
    value = read_json(state_dir() / "desktop-window.json")
    try:
        width = max(760, min(3840, int(value.get("width", 1180))))
        height = max(600, min(2160, int(value.get("height", 820))))
    except (TypeError, ValueError):
        width, height = 1180, 820
    try:
        zoom = max(.5, min(2.0, float(value.get("zoom", 1.0))))
    except (TypeError, ValueError):
        zoom = 1.0
    return {"width": width, "height": height, "maximized": value.get("maximized") is True, "zoom": zoom}


def save_window(window: dict) -> None:
    atomic_json(state_dir() / "desktop-window.json", load_window() | {
        "width": int(window["width"]),
        "height": int(window["height"]),
        "maximized": bool(window.get("maximized")),
        "zoom": float(window.get("zoom", 1.0)),
    })


def same_origin(uri: str, server: str) -> bool:
    try:
        target, origin = urlsplit(uri), urlsplit(normalize_server(server))
        return (target.scheme.lower(), target.hostname, target.port) == (
            origin.scheme.lower(), origin.hostname, origin.port)
    except (ValueError, TypeError):
        return False


def offline_html(server: str, detail: str = "") -> str:
    address = html.escape(normalize_server(server))
    # The error document uses app_url as its base; a changed query makes Retry a real navigation,
    # not a same-document fragment jump.
    retry = html.escape(normalize_server(server) + "/?desktop=1&retry=1#ignite", quote=True)
    detail = html.escape(detail.strip())
    explanation = detail or "Start ignition on that computer, then try again."
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="color-scheme" content="dark">
<title>ignition — offline</title><style>
*{{box-sizing:border-box}}html,body{{margin:0;background:#000;color:#fff;font-family:system-ui,sans-serif}}
body{{min-height:100vh;display:grid;place-items:center;padding:32px}}main{{max-width:420px;text-align:center}}
.flame{{width:42px;height:52px;fill:#e23a29;filter:drop-shadow(0 0 14px rgba(226,58,41,.45))}}
h1{{font-size:36px;font-weight:500;letter-spacing:-.04em;margin:22px 0 8px}}p{{color:#8e8e8e;line-height:1.55}}
.address{{font:12px ui-monospace,monospace;overflow-wrap:anywhere;color:#fff;margin:20px 0 26px}}
a{{display:inline-block;background:#e23a29;color:#fff;text-decoration:none;font-weight:600;padding:12px 24px;border-radius:9px}}
a:focus-visible{{outline:2px solid #fff;outline-offset:4px}}small{{display:block;color:#4f4f4f;margin-top:24px;line-height:1.5}}
</style></head><body><main>
<svg class="flame" viewBox="0 0 512 512" aria-hidden="true"><path d="M256 0c20 88-50 112-50 188 0 31 19 55 45 62-8-51 37-78 49-124 60 56 100 125 100 198 0 106-64 188-144 188S112 430 112 324C112 182 241 145 256 0z"/></svg>
<h1>Offline</h1><p>ignition can't reach its server.</p><p class="address">{address}</p>
<a href="{retry}">Try again</a><small>{explanation}</small>
</main></body></html>"""


def ensure_local_server(server: str) -> None:
    """Start an installed local app service; remote servers are left alone."""
    if urlsplit(server).hostname not in ("127.0.0.1", "localhost", "::1"):
        return
    unit = config_dir().parent / "systemd" / "user" / "ignition.service"
    if not unit.exists():
        return
    try:
        subprocess.run(["systemctl", "--user", "start", "ignition.service"],
                       check=False, timeout=8, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def run_desktop(server: str) -> int:
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        gi.require_version("WebKit", "6.0")
        from gi.repository import Gdk, Gio, Gtk, WebKit
    except (ImportError, ValueError) as exc:
        print("ignition-desktop needs GTK 4, WebKitGTK 6 and Python GObject.", file=sys.stderr)
        print(str(exc), file=sys.stderr)
        return 1

    class IgnitionDesktop(Gtk.Application):
        def __init__(self):
            super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
            self.server = server
            self.window = None
            self.web = None
            self.fullscreen = False
            self.zoom = 1.0

        def do_activate(self):
            if self.window:
                self.window.present()
                return
            state = load_window()
            self.zoom = state["zoom"]
            window = Gtk.ApplicationWindow(application=self, title=APP_NAME)
            self.window = window
            window.set_default_size(state["width"], state["height"])
            window.set_size_request(760, 600)

            css = Gtk.CssProvider()
            css.load_from_data(b"""
                window, headerbar { background: #000000; color: #ffffff; }
                headerbar { border-bottom: 1px solid #191919; min-height: 42px; padding: 0 8px; }
                headerbar label { font-weight: 600; letter-spacing: .08em; }
                headerbar button { background: transparent; border: 0; box-shadow: none; }
            """)
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

            header = Gtk.HeaderBar()
            self.back_button = Gtk.Button.new_from_icon_name("go-previous-symbolic")
            self.back_button.set_tooltip_text("Back (Alt+Left)")
            self.back_button.connect("clicked", lambda _button: self.web.go_back())
            header.pack_start(self.back_button)
            self.forward_button = Gtk.Button.new_from_icon_name("go-next-symbolic")
            self.forward_button.set_tooltip_text("Forward (Alt+Right)")
            self.forward_button.connect("clicked", lambda _button: self.web.go_forward())
            header.pack_start(self.forward_button)
            reload_button = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
            reload_button.set_tooltip_text("Reload (Ctrl+R)")
            reload_button.connect("clicked", lambda _button: self.web.reload())
            header.pack_end(reload_button)
            brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
            icon_path = Path(__file__).resolve().parent.parent / "web" / "icon.svg"
            icon = Gtk.Image.new_from_file(str(icon_path)) if icon_path.exists() else Gtk.Image.new_from_icon_name("applications-utilities")
            icon.set_pixel_size(19)
            brand.append(icon)
            brand.append(Gtk.Label(label=APP_NAME))
            header.set_title_widget(brand)
            window.set_titlebar(header)

            data_dir().mkdir(parents=True, exist_ok=True)
            cache_dir().mkdir(parents=True, exist_ok=True)
            session = WebKit.NetworkSession.new(str(data_dir() / "webkit"), str(cache_dir() / "webkit"))
            self.web = WebKit.WebView(network_session=session)
            self.web.set_zoom_level(self.zoom)
            background = Gdk.RGBA()
            background.parse("#000000")
            self.web.set_background_color(background)
            self.web.connect("decide-policy", self.on_policy)
            self.web.connect("load-failed", self.on_load_failed)
            self.web.connect("load-changed", self.update_navigation)
            self.web.connect("notify::uri", self.update_navigation)
            self.web.get_back_forward_list().connect("changed", self.update_navigation)
            self.update_navigation()
            window.set_child(self.web)

            keys = Gtk.EventControllerKey()
            keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            keys.connect("key-pressed", self.on_key)
            window.add_controller(keys)
            window.connect("close-request", self.on_close)
            if state["maximized"]:
                window.maximize()
            window.present()
            self.load_home()

        def load_home(self):
            self.web.load_uri(app_url(self.server))

        def update_navigation(self, *_args):
            self.back_button.set_sensitive(self.web.can_go_back())
            self.forward_button.set_sensitive(self.web.can_go_forward())

        def on_policy(self, _web, decision, kind):
            if kind not in (WebKit.PolicyDecisionType.NAVIGATION_ACTION,
                            WebKit.PolicyDecisionType.NEW_WINDOW_ACTION):
                return False
            action = decision.get_navigation_action()
            uri = action.get_request().get_uri()
            if same_origin(uri, self.server) or uri.startswith(("about:", "data:")):
                return False
            if uri.startswith(("http://", "https://", "mailto:")):
                Gtk.show_uri(self.window, uri, Gdk.CURRENT_TIME)
                decision.ignore()
                return True
            decision.ignore()
            return True

        def on_load_failed(self, _web, _event, uri, error):
            if uri and not same_origin(uri, self.server):
                return False
            self.web.load_html(offline_html(self.server, error.message), app_url(self.server))
            return True

        def on_key(self, _controller, key, _code, modifiers):
            control = bool(modifiers & Gdk.ModifierType.CONTROL_MASK)
            alt = bool(modifiers & Gdk.ModifierType.ALT_MASK)
            if alt and key in (Gdk.KEY_Left, Gdk.KEY_Right):
                if key == Gdk.KEY_Left:
                    self.web.go_back()
                else:
                    self.web.go_forward()
                return True
            if key == Gdk.KEY_F11:
                if self.fullscreen:
                    self.window.unfullscreen()
                else:
                    self.window.fullscreen()
                self.fullscreen = not self.fullscreen
                return True
            if not control:
                return False
            pages = {Gdk.KEY_1: "ignite", Gdk.KEY_2: "screen", Gdk.KEY_3: "rules"}
            if key in pages:
                self.web.evaluate_javascript(f"location.hash = '{pages[key]}'", -1, None, None, None, None)
            elif key == Gdk.KEY_comma:
                self.web.evaluate_javascript("location.hash = 'settings'", -1, None, None, None, None)
            elif key == Gdk.KEY_r:
                self.web.reload()
            elif key in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self.set_zoom(self.zoom + .1)
            elif key in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self.set_zoom(self.zoom - .1)
            elif key in (Gdk.KEY_0, Gdk.KEY_KP_0):
                self.set_zoom(1)
            elif key == Gdk.KEY_q:
                self.window.close()
            else:
                return False
            return True

        def set_zoom(self, value):
            self.zoom = max(.5, min(2.0, round(value, 1)))
            self.web.set_zoom_level(self.zoom)

        def on_close(self, _window):
            maximized = self.window.is_maximized()
            state = load_window()
            if not maximized and not self.fullscreen:
                state.update(width=self.window.get_width(), height=self.window.get_height())
            state["maximized"] = maximized
            state["zoom"] = self.zoom
            save_window(state)
            return False

    app = IgnitionDesktop()
    return app.run([])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open ignition in its native desktop window")
    parser.add_argument("--server", help="ignition server address (saved for future launches)")
    parser.add_argument("--set-server", metavar="URL", help=argparse.SUPPRESS)
    parser.add_argument("--print-server", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.print_server:
        print(load_server())
        return 0
    try:
        if args.set_server:
            save_server(args.set_server)
            return 0
        server = save_server(args.server) if args.server else load_server()
    except ValueError as exc:
        parser.error(str(exc))
    ensure_local_server(server)
    return run_desktop(server)


if __name__ == "__main__":
    raise SystemExit(main())
