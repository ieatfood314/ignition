#!/bin/sh
# Install ignition's native desktop launcher. The server and blocker are installed separately.
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
server=
while [ $# -gt 0 ]; do
    case $1 in
        --server) [ $# -ge 2 ] || { echo "usage: $0 [--server URL]" >&2; exit 2; }; server=$2; shift 2 ;;
        *) echo "usage: $0 [--server URL]" >&2; exit 2 ;;
    esac
done

[ "$(id -u)" -ne 0 ] || { echo "ignition-desktop: run the installer as yourself, not root" >&2; exit 1; }
command -v python3 >/dev/null || { echo "ignition-desktop: needs Python 3" >&2; exit 1; }
python3 - <<'PY'
try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gtk, WebKit
except (ImportError, ValueError) as exc:
    raise SystemExit("ignition-desktop: needs GTK 4, WebKitGTK 6 and Python GObject\n" + str(exc))
PY

bin="${XDG_BIN_HOME:-$HOME/.local/bin}"
applications="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
icons="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
mkdir -p "$bin" "$applications" "$icons"

cat >"$bin/ignition-desktop" <<EOF
#!/bin/sh
exec $(command -v python3) "$here/ignition-desktop.py" "\$@"
EOF
chmod 755 "$bin/ignition-desktop" "$here/ignition-desktop.py"
cp "$here/../web/icon.svg" "$icons/ca.heeney.ignition.svg"

cat >"$applications/ca.heeney.ignition.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ignition
Comment=Focus, without a way out
Exec=$bin/ignition-desktop
Icon=ca.heeney.ignition
Terminal=false
Categories=Utility;
Keywords=focus;timer;productivity;blocker;
StartupNotify=true
StartupWMClass=ca.heeney.ignition
EOF
chmod 644 "$applications/ca.heeney.ignition.desktop"

# An explicit address replaces the saved one; updates otherwise preserve it.
if [ -n "$server" ]; then
    python3 -I "$here/ignition-desktop.py" --set-server "$server"
elif [ ! -f "${XDG_CONFIG_HOME:-$HOME/.config}/ignition/desktop.json" ]; then
    python3 -I "$here/ignition-desktop.py" --set-server "$(python3 -I "$here/ignition-desktop.py" --print-server)"
fi

if command -v update-desktop-database >/dev/null; then
    update-desktop-database "$applications" >/dev/null 2>&1 || true
fi
if command -v desktop-file-validate >/dev/null; then
    desktop-file-validate "$applications/ca.heeney.ignition.desktop"
fi

printf '%s\n' "ignition desktop is installed. Find ignition in your app launcher."
