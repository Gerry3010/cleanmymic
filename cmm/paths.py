"""Dateipfade nach XDG — bewusst ohne GLib, damit Tests ohne GTK laufen."""

import os

_CONFIG_HOME = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")

# Eigene PipeWire-Config. Bewusst NICHT in pipewire.conf.d/: dort würde sie der
# Haupt-Daemon laden und jede Änderung bräuchte einen Neustart des ganzen
# Audiostacks. So lädt sie stattdessen unsere eigene `pipewire -c`-Instanz.
PW_CONFIG_DIR = os.path.join(_CONFIG_HOME, "pipewire")
CONF_NAME = "cleanmymic.conf"
CONF_PATH = os.path.join(PW_CONFIG_DIR, CONF_NAME)

# Altlast aus v1: lag als Drop-in beim Haupt-Daemon und muss weg, sonst wird die
# AEC doppelt geladen.
LEGACY_CONF_PATH = os.path.join(PW_CONFIG_DIR, "pipewire.conf.d", "cleanmymic.conf")

UNIT_DIR = os.path.join(_CONFIG_HOME, "systemd", "user")
UNIT_PATH = os.path.join(UNIT_DIR, "cleanmymic.service")
AUTOMOVE_UNIT_PATH = os.path.join(UNIT_DIR, "cleanmymic-automove.service")

AUTOSTART_DIR = os.path.join(_CONFIG_HOME, "autostart")
AUTOSTART_PATH = os.path.join(AUTOSTART_DIR,
                              "de.geraldhofbauer.CleanMyMicTray.desktop")

SETTINGS_DIR = os.path.join(_CONFIG_HOME, "cleanmymic")
SETTINGS_PATH = os.path.join(SETTINGS_DIR, "settings.json")
