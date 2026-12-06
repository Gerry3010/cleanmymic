#!/usr/bin/env bash
# CleanMyMic als Benutzer installieren (kein sudo, kein root).
#
#   ./install.sh              installieren bzw. aktualisieren
#   ./install.sh --uninstall  wieder entfernen
#
# Der Launcher zeigt auf dieses Repo, kopiert also nichts: Änderungen am Code
# wirken sofort. Wird das Repo verschoben, install.sh einfach erneut ausführen.
set -euo pipefail

APP_ID="de.geraldhofbauer.CleanMyMic"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$DATA_HOME/applications"
ICON_ROOT="$DATA_HOME/icons/hicolor"
LAUNCHER="$BIN_DIR/cleanmymic"
DESKTOP_FILE="$APPS_DIR/$APP_ID.desktop"
ICON_SVG="$REPO_DIR/data/icons/$APP_ID.svg"
PNG_SIZES=(16 24 32 48 64 128 256 512)

# System-Python, nicht das erste python3 im PATH: PyGObject/GTK4/libadwaita
# kommen aus den Distro-Paketen, ein venv oder pyenv hätte sie nicht.
PYTHON=/usr/bin/python3

refresh_caches() {
    update-desktop-database "$APPS_DIR" 2>/dev/null || true
    gtk-update-icon-cache -f -t "$ICON_ROOT" >/dev/null 2>&1 || true
}

uninstall() {
    rm -f "$LAUNCHER" "$DESKTOP_FILE" "$ICON_ROOT/scalable/apps/$APP_ID.svg"
    for s in "${PNG_SIZES[@]}"; do
        rm -f "$ICON_ROOT/${s}x${s}/apps/$APP_ID.png"
    done
    refresh_caches
    echo "CleanMyMic entfernt."
}

if [[ "${1:-}" == "--uninstall" ]]; then
    uninstall
    exit 0
fi

"$PYTHON" -c "import gi; gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1')" \
    || { echo "Fehlt: PyGObject mit GTK 4 und libadwaita für $PYTHON" >&2; exit 1; }

# Launcher
mkdir -p "$BIN_DIR"
cat > "$LAUNCHER" <<EOF
#!/bin/sh
# CleanMyMic-Launcher – erzeugt von install.sh
cd "$REPO_DIR" || exit 1
exec $PYTHON "$REPO_DIR/cleanmymic.py" "\$@"
EOF
chmod 755 "$LAUNCHER"

# Icons
mkdir -p "$ICON_ROOT/scalable/apps"
install -m 644 "$ICON_SVG" "$ICON_ROOT/scalable/apps/$APP_ID.svg"
if command -v rsvg-convert >/dev/null; then
    for s in "${PNG_SIZES[@]}"; do
        mkdir -p "$ICON_ROOT/${s}x${s}/apps"
        rsvg-convert -w "$s" -h "$s" "$ICON_SVG" -o "$ICON_ROOT/${s}x${s}/apps/$APP_ID.png"
    done
else
    echo "Hinweis: rsvg-convert fehlt, nur das SVG-Icon wird installiert." >&2
fi

# Desktop-Eintrag aus der Vorlage
mkdir -p "$APPS_DIR"
sed -e "s|^Exec=.*|Exec=$LAUNCHER|" \
    -e "s|^Icon=.*|Icon=$APP_ID|" \
    "$REPO_DIR/data/$APP_ID.desktop" > "$DESKTOP_FILE"
cat >> "$DESKTOP_FILE" <<EOF
TryExec=$LAUNCHER
StartupNotify=true
StartupWMClass=$APP_ID
EOF
chmod 644 "$DESKTOP_FILE"

# Prüfen ist nützlich, aber kein Grund, eine fertige Installation abzubrechen.
if command -v desktop-file-validate >/dev/null; then
    desktop-file-validate "$DESKTOP_FILE" \
        || echo "Warnung: desktop-file-validate meldet Fehler in $DESKTOP_FILE" >&2
else
    echo "Hinweis: desktop-file-validate fehlt, der Menüeintrag wird nicht geprüft." >&2
fi
refresh_caches

echo "CleanMyMic installiert:"
echo "  Launcher:  $LAUNCHER"
echo "  Eintrag:   $DESKTOP_FILE"
echo "  Icons:     $ICON_ROOT/{scalable,<größe>}/apps/$APP_ID.*"
