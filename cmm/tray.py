"""Symbol in der Statusleiste — eigener Prozess, GTK 3.

AppIndicator verlangt ein `Gtk.Menu`, das es in GTK 4 nicht mehr gibt, und GTK 3
und 4 lassen sich nicht in einem Prozess laden. Der Tray läuft deshalb getrennt
vom Einstellungsfenster und teilt sich mit ihm nur die GTK-freien Module.
"""

import os
import subprocess
import sys
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3 as AppIndicator  # noqa: E402
from gi.repository import GLib, Gtk  # noqa: E402

from . import pwctl, service, settings as settings_mod  # noqa: E402
from .spec import CLEAN_SOURCE  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WINDOW_SCRIPT = os.path.join(REPO, "cleanmymic.py")
AUTOMOVE_SCRIPT = os.path.join(REPO, "automove.py")

ICON_ON = "audio-input-microphone-symbolic"
ICON_OFF = "microphone-disabled-symbolic"
REFRESH_MS = 5000
MEASURE_SECONDS = 15


def notify(title, body, icon=ICON_ON):
    subprocess.Popen(["notify-send", "-a", "CleanMyMic", "-i", icon, title, body],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Tray:
    def __init__(self):
        self.settings = settings_mod.load()
        self.busy = False
        self._suspend = 0    # unterdrückt Handler beim programmatischen Setzen

        self.indicator = AppIndicator.Indicator.new(
            "cleanmymic", ICON_OFF, AppIndicator.IndicatorCategory.HARDWARE)
        self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        self.indicator.set_title("CleanMyMic")
        self.indicator.set_menu(self._build_menu())

        self.refresh()
        GLib.timeout_add(REFRESH_MS, self._tick)

    # ----------------------------------------------------------------- Menü ---
    def _build_menu(self):
        menu = Gtk.Menu()

        self.status_item = Gtk.MenuItem(label="…")
        self.status_item.set_sensitive(False)
        menu.append(self.status_item)
        menu.append(Gtk.SeparatorMenuItem())

        self.active_item = Gtk.CheckMenuItem(label="Bereinigung aktiv")
        self.active_item.connect("toggled", self._on_active)
        menu.append(self.active_item)

        self.default_item = Gtk.CheckMenuItem(label="Als Standard-Eingang")
        self.default_item.connect("toggled", self._on_default)
        menu.append(self.default_item)

        self.automove_item = Gtk.CheckMenuItem(
            label="Neue Aufnahmen automatisch umschalten")
        self.automove_item.connect("toggled", self._on_automove)
        menu.append(self.automove_item)

        menu.append(Gtk.SeparatorMenuItem())

        self.move_item = Gtk.MenuItem(label="Laufende Apps umschalten")
        self.move_item.connect("activate", self._on_move)
        menu.append(self.move_item)

        self.measure_item = Gtk.MenuItem(label=f"Echo messen ({MEASURE_SECONDS} s)")
        self.measure_item.connect("activate", self._on_measure)
        menu.append(self.measure_item)

        menu.append(Gtk.SeparatorMenuItem())

        open_item = Gtk.MenuItem(label="Einstellungen öffnen …")
        open_item.connect("activate", self._on_open)
        menu.append(open_item)

        quit_item = Gtk.MenuItem(label="Symbol beenden")
        quit_item.connect("activate", lambda *_: Gtk.main_quit())
        menu.append(quit_item)

        menu.show_all()
        return menu

    # ---------------------------------------------------------------- Status ---
    def _tick(self):
        if not self.busy:
            self.refresh()
        return GLib.SOURCE_CONTINUE

    def refresh(self):
        active = pwctl.is_active()
        streams = self._raw_streams() if active else []
        self._suspend += 1
        try:
            self.indicator.set_icon_full(ICON_ON if active else ICON_OFF,
                                         "CleanMyMic")
            self.active_item.set_active(active)
            self.default_item.set_active(pwctl.default_source() == CLEAN_SOURCE)
            self.automove_item.set_active(pwctl.automove_enabled())
            if active:
                text = "Aktiv — Echo wird entfernt"
                if streams:
                    names = ", ".join(dict.fromkeys(s["label"] for s in streams))
                    text = f"Aktiv — {names} noch am rohen Mikrofon"
            else:
                text = "Inaktiv"
            self.status_item.set_label(text)
            for item in (self.default_item, self.automove_item, self.move_item,
                         self.measure_item):
                item.set_sensitive(active and not self.busy)
            self.move_item.set_sensitive(bool(streams) and not self.busy)
        finally:
            self._suspend -= 1

    def _raw_streams(self):
        """Aufnahmen, die noch am rohen Mikrofon der AEC hängen."""
        raw = pwctl.aec_input_source()
        if not raw:
            return []
        names = pwctl._source_names_by_index()
        return [s for s in pwctl.capture_streams()
                if names.get(s["source"]) == raw]

    def _set_busy(self, busy, text=None):
        self.busy = busy
        if text:
            self.status_item.set_label(text)
        for item in (self.active_item, self.default_item, self.automove_item,
                     self.move_item, self.measure_item):
            item.set_sensitive(not busy)

    def _in_thread(self, work, done):
        def run():
            result = work()
            GLib.idle_add(done, result)
        threading.Thread(target=run, daemon=True).start()

    # -------------------------------------------------------------- Aktionen ---
    def _on_active(self, item):
        if self._suspend or self.busy:
            return
        want = item.get_active()
        if want == pwctl.is_active():
            return
        self._set_busy(True, "Wird eingeschaltet …" if want else "Wird ausgeschaltet …")
        if want:
            self.settings = settings_mod.load()
            self._in_thread(lambda: service.apply(self.settings, AUTOMOVE_SCRIPT),
                            self._applied)
        else:
            self._in_thread(lambda: service.disable(), self._disabled)

    def _applied(self, result):
        self._set_busy(False)
        if result["ok"]:
            notify("Bereinigung aktiv", "Das saubere Mikrofon steht bereit.")
        else:
            notify("Start fehlgeschlagen",
                   "Details siehe: journalctl --user -u cleanmymic.service",
                   ICON_OFF)
        self.refresh()
        return GLib.SOURCE_REMOVE

    def _disabled(self, _ok):
        self._set_busy(False)
        notify("Bereinigung aus", "Das rohe Mikrofon ist wieder in Benutzung.", ICON_OFF)
        self.refresh()
        return GLib.SOURCE_REMOVE

    def _on_default(self, item):
        if self._suspend or self.busy:
            return
        self.settings["set_default_source"] = item.get_active()
        settings_mod.save(self.settings)
        if item.get_active():
            pwctl.set_default_source(CLEAN_SOURCE)
        self.refresh()

    def _on_automove(self, item):
        if self._suspend or self.busy:
            return
        self.settings["auto_move"] = item.get_active()
        settings_mod.save(self.settings)
        pwctl.set_automove(item.get_active())
        self.refresh()

    def _on_move(self, _item):
        if self.busy:
            return
        moved = [s["label"] for s in self._raw_streams()
                 if pwctl.move_capture_stream(s["index"])]
        notify("Umgeschaltet", ", ".join(dict.fromkeys(moved)) if moved
               else "Nichts umzuschalten.")
        self.refresh()

    def _on_measure(self, _item):
        if self.busy:
            return
        mic, ref = pwctl.aec_input_source(), pwctl.aec_reference_source()
        if not mic or not ref:
            notify("Messung nicht möglich", "AEC noch nicht verbunden.", ICON_OFF)
            return
        self._set_busy(True, f"Messe {MEASURE_SECONDS} s …")
        notify("Echo-Messung läuft",
               f"{MEASURE_SECONDS} s — bitte etwas über die Lautsprecher abspielen.")
        self._in_thread(lambda: self._measure(mic, ref), self._measured)

    def _measure(self, mic, ref):
        import tempfile
        try:
            from . import measure as measure_mod
        except ImportError:
            return {"verdict": "Für die Messung wird NumPy benötigt.", "ok": False}
        try:
            with tempfile.TemporaryDirectory(prefix="cleanmymic-") as tmp:
                paths = pwctl.record_triplet(mic, ref, tmp, MEASURE_SECONDS)
                return measure_mod.analyse_files(paths["ref"], paths["raw"],
                                                 paths["clean"])
        except Exception as exc:  # noqa: BLE001
            return {"verdict": f"Messung fehlgeschlagen: {exc}", "ok": False}

    def _measured(self, r):
        self._set_busy(False)
        detail = r["verdict"]
        if r.get("ok"):
            detail += (f"\nEchoanteil roh {r['coh_raw']:.3f} → "
                       f"bereinigt {r['coh_clean']:.3f}")
        notify("Echo-Messung", detail, ICON_ON if r.get("ok") else ICON_OFF)
        self.refresh()
        return GLib.SOURCE_REMOVE

    def _on_open(self, _item):
        subprocess.Popen([sys.executable, WINDOW_SCRIPT],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    Tray()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
