#!/bin/sh
# Updates whatever ignition has on this computer to the latest main on GitHub: the app (restarted only when
# its code changed; open pages reload by themselves) and the blocker (reinstalled, settings kept). Made to
# run from topgrade, in ~/.config/topgrade.toml:
#
#   [commands]
#   "ignition" = "curl -fsSL https://raw.githubusercontent.com/ieatfood314/ignition/main/update.sh | sh"
set -eu

repo=https://github.com/ieatfood314/ignition
unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/ignition.service"
state="${XDG_STATE_HOME:-$HOME/.local/state}/ignition/app-commit"

say() { printf 'ignition: %s\n' "$*"; }
die() { say "$*" >&2; exit 1; }

# Brings a checkout up to GitHub's main, if it's on main and hasn't gone its own way.
pull() {
    [ -d "$1/.git" ] || die "$1 isn't a git checkout, so it can't be updated. Install git and run the install command again."
    git -C "$1" fetch -q origin main
    new=$(git -C "$1" rev-parse FETCH_HEAD)
    if [ "$(git -C "$1" symbolic-ref -q --short HEAD)" = main ] && git -C "$1" merge-base --is-ancestor HEAD "$new"; then
        git -C "$1" merge -q --ff-only "$new"
    fi
}

# Everything runs from inside main, which sh has read in full before it starts, because pulling can replace
# this very file.
main() {
    code=
    if [ -f "$unit" ]; then
        # The app runs from the checkout named in its service.
        code=$(sed -n 's|^ExecStart=.* \(/.*\)/server/ignition\.py.*|\1|p' "$unit")
        pull "$code"
        head=$(git -C "$code" rev-parse HEAD)
        last=$(cat "$state" 2>/dev/null || true)
        if [ "$head" != "$last" ]; then
            if [ -z "$last" ] || ! git -C "$code" diff --quiet "$last" "$head" -- server; then
                systemctl --user restart ignition.service
                say "app restarted on $(git -C "$code" log -1 --format='%h %s')"
            fi
            mkdir -p "$(dirname "$state")"
            echo "$head" >"$state"
        fi
    fi

    if [ -f /etc/systemd/system/ignition-enforcer.service ]; then
        if [ -z "$code" ]; then
            code="${XDG_DATA_HOME:-$HOME/.local/share}/ignition/app"
            if [ -e "$code" ]; then pull "$code"; else git clone -q --depth 1 "$repo.git" "$code"; fi
        fi
        head=$(git -C "$code" rev-parse HEAD)
        if [ "$head" != "$(cat /etc/ignition/commit 2>/dev/null || true)" ]; then
            if [ -x /usr/local/lib/ignition/update-blocker ]; then
                # The blocker runs as root, so it updates from its own copy of GitHub's main, not this checkout.
                new=$(sudo /usr/local/lib/ignition/update-blocker) || die "the blocker needs sudo to update. \
For updates without a password, see Updating in docs/advanced.md."
                [ -z "$new" ] || say "blocker updated to $new"
            else
                # Blockers from before update-blocker existed; this installs it for next time.
                sudo sh "$code/enforcer/install.sh" >/dev/null
                echo "$head" | sudo tee /etc/ignition/commit >/dev/null
                say "blocker updated to $(git -C "$code" log -1 --format='%h %s')"
            fi
        fi
    fi

    # The native desktop window installs itself on desktops with WebKitGTK. Web updates need no reinstall:
    # it loads them from the same server as the browser and Android app.
    dmark="$(dirname "$state")/desktop-commit"
    launcher="${XDG_DATA_HOME:-$HOME/.local/share}/applications/ca.heeney.ignition.desktop"
    packaged=
    if command -v pacman >/dev/null 2>&1 && pacman -Q ignition-desktop >/dev/null 2>&1; then
        packaged=1
    fi
    if [ -z "$packaged" ] && [ -n "$code" ] && [ -f "$code/desktop/install.sh" ]; then
        head=$(git -C "$code" rev-parse HEAD)
        last=$(cat "$dmark" 2>/dev/null || true)
        had=
        [ ! -f "$launcher" ] || had=1
        if [ ! -f "$launcher" ] || { [ -n "$last" ] && ! git -C "$code" diff --quiet "$last" "$head" -- desktop; }; then
            if python3 -c 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("WebKit", "6.0"); from gi.repository import Gtk, WebKit' 2>/dev/null; then
                if sh "$code/desktop/install.sh" >/dev/null; then
                    if [ -n "$had" ]; then say "native desktop app updated"
                    else say "native desktop app added (find ignition in your app launcher)"; fi
                else say "couldn't install the native desktop app"; fi
            fi
        fi
        mkdir -p "$(dirname "$dmark")"
        echo "$head" >"$dmark"
    fi

    # The KDE Plasma widgets go in on the first update that finds Plasma, then stay current unless removed.
    widgets="${XDG_DATA_HOME:-$HOME/.local/share}/plasma/plasmoids/ca.heeney.ignition"
    mark="$(dirname "$state")/widgets-commit"
    if [ -n "$code" ] && [ -d "$code/plasma" ] && command -v kpackagetool6 >/dev/null; then
        head=$(git -C "$code" rev-parse HEAD)
        last=$(cat "$mark" 2>/dev/null || true)
        if [ -z "$last" ] || { [ -d "$widgets" ] && ! git -C "$code" diff --quiet "$last" "$head" -- plasma; }; then
            sh "$code/plasma/install.sh" >/dev/null
            if [ -z "$last" ]; then say "added the KDE Plasma widgets (Add Widgets › search for ignition)"
            else say "Plasma widgets updated; they load when Plasma restarts: systemctl --user restart plasma-plasmashell"; fi
        fi
        mkdir -p "$(dirname "$mark")"
        echo "$head" >"$mark"
    fi

    # The screen-time tracker, on Plasma desktops: in on the first update that finds one (taking over from
    # lightcurve's), and restarted when its code changes.
    tmark="$(dirname "$state")/tracker-commit"
    tunit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/ignition-tracker.service"
    if [ -n "$code" ] && [ -f "$code/tracker/install.sh" ] && command -v kpackagetool6 >/dev/null; then
        head=$(git -C "$code" rev-parse HEAD)
        last=$(cat "$tmark" 2>/dev/null || true)
        if [ -z "$last" ] && [ ! -f "$tunit" ]; then
            if sh "$code/tracker/install.sh" >/dev/null; then say "screen-time tracker started"
            else say "couldn't start the screen-time tracker"; fi
        elif [ -f "$tunit" ] && [ "$last" != "$head" ] && ! git -C "$code" diff --quiet "${last:-HEAD}" "$head" -- tracker server/screen; then
            systemctl --user try-restart ignition-tracker.service
            say "screen-time tracker updated"
        fi
        mkdir -p "$(dirname "$tmark")"
        echo "$head" >"$tmark"
    fi

    [ -n "$code" ] || say "not installed on this computer"
}
main "$@"; exit
