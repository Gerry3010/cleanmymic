"""GTK4/libadwaita-Oberfläche."""

import os
import tempfile
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from . import config, pwctl, service, settings as settings_mod  # noqa: E402
# Der Auto-Umschalter läuft als eigener Dienst und braucht daher einen festen
# Pfad zu seinem Startskript.
_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUTOMOVE_SCRIPT = os.path.join(_REPO, "automove.py")
TRAY_SCRIPT = os.path.join(_REPO, "tray.py")
from .spec import (AEC_PARAMS, CLEAN_DESC, CLEAN_SOURCE, DEFAULT_LABEL, EFFECTS,
                   MODE_MONITOR, MODE_SINK, MODE_TWOMIC, MODES, PARAM_LABELS,
                   REF_SINK)  # noqa: E402

MEASURE_SECONDS = 12


class CleanMyMicWindow(Adw.ApplicationWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_title("CleanMyMic")
        self.set_default_size(520, 780)

        self.busy = False
        self._suspend = 0       # unterdrückt Handler beim programmatischen Setzen
        self._gain_timer = None
        self._prev_default_sink = None
        self._prev_default_source = None
        self.mic_nodes = []
        self.sink_nodes = []

        self.settings = settings_mod.load()
        self._build_ui()
        self._reload_devices()
        self._apply_settings_to_ui()
        self._sync_from_system()

    # ------------------------------------------------------------------ UI ---
    def _build_ui(self):
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic")
        self.refresh_btn.set_tooltip_text("Geräte neu einlesen")
        self.refresh_btn.connect("clicked", lambda *_: self._reload_devices())
        header.pack_start(self.refresh_btn)
        toolbar.add_top_bar(header)

        self.toasts = Adw.ToastOverlay()
        page = Adw.PreferencesPage()

        # --- Status ---
        grp = Adw.PreferencesGroup(title="Status")
        self.active_row = Adw.SwitchRow(
            title="Bereinigung aktiv",
            subtitle="Startet die Quelle „Sauberes Mikrofon“ (bleibt nach Neustart an)")
        self.active_row.connect("notify::active", self._on_active_toggled)
        grp.add(self.active_row)

        self.default_row = Adw.SwitchRow(
            title="Als Standard-Eingang setzen",
            subtitle="Neue Aufnahmen nutzen dann das saubere Mikrofon")
        self.default_row.connect("notify::active", self._on_default_toggled)
        grp.add(self.default_row)

        self.automove_row = Adw.SwitchRow(
            title="Neue Aufnahmen automatisch umschalten",
            subtitle="Greift eine App zum rohen Mikrofon, bekommt sie die "
                     "saubere Quelle — auch ohne offenes Fenster")
        self.automove_row.connect("notify::active", self._on_automove_toggled)
        grp.add(self.automove_row)

        self.tray_row = Adw.SwitchRow(
            title="Symbol in der Statusleiste",
            subtitle="Startet mit der Sitzung — Zugriff ohne die App zu öffnen")
        self.tray_row.connect("notify::active", self._on_tray_toggled)
        grp.add(self.tray_row)

        self.status_row = Adw.ActionRow(title="Bereit")
        self.status_row.add_css_class("dim-label")
        grp.add(self.status_row)
        page.add(grp)

        # --- laufende Apps ---
        grp_apps = Adw.PreferencesGroup(
            title="Laufende Apps",
            description="Bereits offene Programme wechseln nicht von selbst — "
                        "hier umschalten, ohne den Call zu verlassen.")
        self.apps_row = Adw.ActionRow(title="Keine aufnehmende App gefunden")
        self.move_btn = Gtk.Button(label="Umschalten")
        self.move_btn.add_css_class("suggested-action")
        self.move_btn.set_valign(Gtk.Align.CENTER)
        self.move_btn.connect("clicked", lambda *_: self._move_apps())
        self.apps_row.add_suffix(self.move_btn)
        grp_apps.add(self.apps_row)
        page.add(grp_apps)

        # --- Geräte ---
        grp_src = Adw.PreferencesGroup(
            title="Geräte",
            description="Änderungen mit „Anwenden“ übernehmen")
        self.mic_row = Adw.ComboRow(title="Mikrofon", subtitle="das Mic bei dir")
        grp_src.add(self.mic_row)

        self.mode_row = Adw.ComboRow(title="Referenz")
        mode_model = Gtk.StringList()
        for _key, label, _hint in MODES:
            mode_model.append(label)
        self.mode_row.set_model(mode_model)
        self.mode_row.connect("notify::selected", self._on_mode_changed)
        grp_src.add(self.mode_row)

        self.refmic_row = Adw.ComboRow(title="Referenz-Mikrofon",
                                       subtitle="das Mic vorm Lautsprecher")
        grp_src.add(self.refmic_row)

        self.sink_row = Adw.ComboRow(title="Zu entstörender Ausgang",
                                     subtitle="der Lautsprecher, den dein Mic hört")
        grp_src.add(self.sink_row)
        page.add(grp_src)

        # --- Tuning ---
        grp_tune = Adw.PreferencesGroup(title="Bereinigung (Tuning)")
        self.aec_switches = {}
        for key, label, default_on, hint in AEC_PARAMS:
            row = Adw.SwitchRow(title=label, subtitle=hint)
            row.set_active(default_on)
            grp_tune.add(row)
            self.aec_switches[key] = row
        page.add(grp_tune)

        # --- Verstärkung ---
        grp_gain = Adw.PreferencesGroup(title="Verstärkung")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(6)
        box.append(Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic"))
        self.gain_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 200, 5)
        self.gain_scale.set_value(100)
        self.gain_scale.set_hexpand(True)
        self.gain_scale.set_draw_value(True)
        self.gain_scale.set_value_pos(Gtk.PositionType.RIGHT)
        self.gain_scale.add_mark(100, Gtk.PositionType.BOTTOM, "100%")
        self.gain_scale.connect("value-changed", self._on_gain_changed)
        box.append(self.gain_scale)
        grp_gain.add(box)
        page.add(grp_gain)

        # --- Effekte ---
        grp_fx = Adw.PreferencesGroup(
            title="Effekte (Kette)",
            description="In Reihe von oben nach unten. Einschalten und „Anwenden“.")
        self.effects = []
        for spec in EFFECTS:
            exp = Adw.ExpanderRow(title=spec["label"], subtitle=spec["hint"])
            exp.set_show_enable_switch(True)
            exp.set_enable_expansion(False)
            scales = {}
            for (pname, pmin, pmax, pdef, step, unit) in spec["params"]:
                row = Adw.ActionRow(title=f"{PARAM_LABELS.get(pname, pname)} ({unit})")
                scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,
                                                 pmin, pmax, step)
                scale.set_value(pdef)
                scale.set_hexpand(True)
                scale.set_size_request(200, -1)
                scale.set_draw_value(True)
                scale.set_value_pos(Gtk.PositionType.RIGHT)
                row.add_suffix(scale)
                exp.add_row(row)
                scales[pname] = scale
            grp_fx.add(exp)
            self.effects.append({"spec": spec, "row": exp, "scales": scales})
        page.add(grp_fx)

        # --- Aktionen ---
        grp_apply = Adw.PreferencesGroup()
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        actions.set_margin_top(8)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.CENTER)

        self.apply_btn = Gtk.Button()
        self.apply_btn.set_child(Adw.ButtonContent(icon_name="emblem-ok-symbolic",
                                                   label="Anwenden"))
        self.apply_btn.add_css_class("pill")
        self.apply_btn.add_css_class("suggested-action")
        self.apply_btn.connect("clicked", lambda *_: self.apply_settings())
        buttons.append(self.apply_btn)

        self.measure_btn = Gtk.Button()
        self.measure_btn.set_child(Adw.ButtonContent(
            icon_name="utilities-system-monitor-symbolic", label="Echo messen"))
        self.measure_btn.add_css_class("pill")
        self.measure_btn.set_tooltip_text(
            "Vergleicht rohes und bereinigtes Mikrofon gegen das Lautsprechersignal")
        self.measure_btn.connect("clicked", lambda *_: self.measure())
        buttons.append(self.measure_btn)

        actions.append(buttons)
        hint = Gtk.Label(label="„Anwenden“ startet nur CleanMyMic neu — "
                               "anderes Audio läuft ununterbrochen weiter.")
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")
        hint.set_wrap(True)
        hint.set_justify(Gtk.Justification.CENTER)
        actions.append(hint)
        grp_apply.add(actions)
        page.add(grp_apply)

        toolbar.set_content(page)
        self.toasts.set_child(toolbar)
        self.set_content(self.toasts)

    # -------------------------------------------------------------- Geräte ---
    def _reload_devices(self):
        sources = pwctl.list_sources()
        sinks = pwctl.list_sinks()

        prev_mic = self._selected_node(self.mic_row, self.mic_nodes)
        prev_ref = self._selected_node(self.refmic_row, self.mic_nodes)
        self.mic_nodes = [None] + [n for n, _d in sources]
        mic_model = Gtk.StringList()
        mic_model.append(DEFAULT_LABEL)
        for _n, d in sources:
            mic_model.append(d)
        self.mic_row.set_model(mic_model)
        self.refmic_row.set_model(self._clone_model(mic_model))
        self._restore_selection(self.mic_row, self.mic_nodes, prev_mic)
        self._restore_selection(self.refmic_row, self.mic_nodes, prev_ref)

        prev_sink = self._selected_node(self.sink_row, self.sink_nodes)
        self.sink_nodes = [None] + [n for n, _d in sinks]
        sink_model = Gtk.StringList()
        sink_model.append(DEFAULT_LABEL)
        for _n, d in sinks:
            sink_model.append(d)
        self.sink_row.set_model(sink_model)
        self._restore_selection(self.sink_row, self.sink_nodes, prev_sink)
        self._refresh_apps()

    def _refresh_apps(self):
        self._streams = [s for s in pwctl.capture_streams()
                         if s["source"] != self._clean_source_index()]
        if not self._streams:
            self.apps_row.set_title("Keine aufnehmende App gefunden")
            self.apps_row.set_subtitle("")
            self.move_btn.set_sensitive(False)
            return
        names = ", ".join(dict.fromkeys(s["label"] for s in self._streams))
        self.apps_row.set_title(names)
        self.apps_row.set_subtitle("nimmt noch am rohen Mikrofon auf")
        self.move_btn.set_sensitive(pwctl.is_active() and not self.busy)

    def _clean_source_index(self):
        for index, name in pwctl._source_names_by_index().items():
            if name == CLEAN_SOURCE:
                return index
        return None

    @staticmethod
    def _clone_model(model):
        new = Gtk.StringList()
        for i in range(model.get_n_items()):
            new.append(model.get_string(i))
        return new

    @staticmethod
    def _selected_node(row, nodes):
        idx = row.get_selected()
        return nodes[idx] if 0 <= idx < len(nodes) else None

    @staticmethod
    def _restore_selection(row, nodes, node):
        if node in nodes:
            row.set_selected(nodes.index(node))

    # ------------------------------------------------------ Zustand <-> UI ---
    def _apply_settings_to_ui(self):
        s = self.settings
        self._suspend += 1
        try:
            modes = [key for key, _l, _h in MODES]
            self.mode_row.set_selected(modes.index(s["mode"])
                                       if s["mode"] in modes else 0)
            self._restore_selection(self.mic_row, self.mic_nodes, s["primary_mic"])
            self._restore_selection(self.refmic_row, self.mic_nodes, s["ref_mic"])
            self._restore_selection(self.sink_row, self.sink_nodes, s["playback_sink"])
            for key, row in self.aec_switches.items():
                row.set_active(s["aec"].get(key, row.get_active()))
            self.gain_scale.set_value(s["gain"])
            self.default_row.set_active(s["set_default_source"])
            self.automove_row.set_active(s["auto_move"])
            self.tray_row.set_active(s["tray"])
            stored = {e["key"]: e for e in s["effects"]}
            for eff in self.effects:
                data = stored.get(eff["spec"]["key"])
                if not data:
                    continue
                eff["row"].set_enable_expansion(bool(data["enabled"]))
                for pname, scale in eff["scales"].items():
                    if pname in data["values"]:
                        scale.set_value(data["values"][pname])
        finally:
            self._suspend -= 1
        self._update_mode_sensitivity()

    def _gather(self):
        modes = [key for key, _l, _h in MODES]
        idx = self.mode_row.get_selected()
        return {
            "mode": modes[idx] if 0 <= idx < len(modes) else MODE_MONITOR,
            "primary_mic": self._selected_node(self.mic_row, self.mic_nodes),
            "ref_mic": self._selected_node(self.refmic_row, self.mic_nodes),
            "playback_sink": self._selected_node(self.sink_row, self.sink_nodes),
            "gain": int(self.gain_scale.get_value()),
            "set_default_source": self.default_row.get_active(),
            "auto_move": self.automove_row.get_active(),
            "tray": self.tray_row.get_active(),
            "aec": {k: row.get_active() for k, row in self.aec_switches.items()},
            "effects": [
                {"key": e["spec"]["key"], "bq": e["spec"]["bq"],
                 "extra": e["spec"]["extra"],
                 "enabled": e["row"].get_enable_expansion(),
                 "values": {p: sc.get_value() for p, sc in e["scales"].items()}}
                for e in self.effects
            ],
        }

    def _sync_from_system(self):
        active = pwctl.is_active()
        self._set_switch(self.active_row, active)
        if active:
            self._set_status(f"Aktiv — Quelle „{CLEAN_DESC}“")
            self._set_switch(self.default_row,
                             pwctl.default_source() == CLEAN_SOURCE)
            self._set_switch(self.automove_row, pwctl.automove_enabled())
        else:
            self._set_status("Inaktiv")
        # Das Symbol hängt nicht an der Bereinigung — Zustand immer spiegeln.
        self._set_switch(self.tray_row, pwctl.autostart_enabled())
        self._update_mode_sensitivity()

    def _set_switch(self, row, value):
        """Setzt eine SwitchRow ohne ihren Handler auszulösen.

        `handler_block_by_func` ist mit gebundenen Methoden in PyGObject
        unzuverlässig, daher ein einfacher Reentranz-Zähler.
        """
        self._suspend += 1
        try:
            row.set_active(value)
        finally:
            self._suspend -= 1

    def _set_status(self, text):
        self.status_row.set_title(text)

    def _toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text))

    def _current_mode(self):
        modes = [key for key, _l, _h in MODES]
        idx = self.mode_row.get_selected()
        return modes[idx] if 0 <= idx < len(modes) else MODE_MONITOR

    def _update_mode_sensitivity(self):
        mode = self._current_mode()
        self.refmic_row.set_sensitive(mode == MODE_TWOMIC)
        self.sink_row.set_sensitive(mode in (MODE_MONITOR, MODE_SINK))
        self.sink_row.set_subtitle(
            "der Lautsprecher, den dein Mic hört" if mode == MODE_MONITOR
            else "wo du den Ton weiter hörst")
        for key, label, hint in MODES:
            if key == mode:
                self.mode_row.set_subtitle(hint)

    def _on_mode_changed(self, *_a):
        if self._suspend:
            return
        self._update_mode_sensitivity()

    # ------------------------------------------------------------ Aktionen ---
    def _on_active_toggled(self, row, _param):
        if self._suspend:
            return
        self.apply_settings() if row.get_active() else self.disable()

    def _on_default_toggled(self, row, _param):
        if self._suspend:
            return
        self.settings["set_default_source"] = row.get_active()
        settings_mod.save(self.settings)
        if not pwctl.is_active():
            return
        if row.get_active():
            pwctl.set_default_source(CLEAN_SOURCE)
        elif self._prev_default_source:
            pwctl.set_default_source(self._prev_default_source)

    def _on_tray_toggled(self, row, _param):
        if self._suspend:
            return
        want = row.get_active()
        self.settings["tray"] = want
        settings_mod.save(self.settings)
        pwctl.set_autostart(want, config.build_autostart_desktop(TRAY_SCRIPT))
        if want and pwctl.start_tray(TRAY_SCRIPT):
            self._toast("Symbol gestartet — es erscheint in der Statusleiste.")
        elif not want:
            self._toast("Symbol startet künftig nicht mehr mit. "
                        "Laufendes Symbol über sein Menü beenden.")

    def _on_automove_toggled(self, row, _param):
        if self._suspend:
            return
        self.settings["auto_move"] = row.get_active()
        settings_mod.save(self.settings)
        if not pwctl.is_active():
            return
        if not pwctl.set_automove(row.get_active()):
            self._toast("Auto-Umschalten ließ sich nicht ändern.")
        elif row.get_active():
            self._toast("Neue Aufnahmen werden ab jetzt automatisch umgeschaltet.")

    def _on_gain_changed(self, scale):
        if self._gain_timer is not None:
            GLib.source_remove(self._gain_timer)
        self._gain_timer = GLib.timeout_add(150, self._apply_gain,
                                            int(scale.get_value()))

    def _apply_gain(self, value):
        self._gain_timer = None
        self.settings["gain"] = value
        settings_mod.save(self.settings)
        if pwctl.is_active():
            pwctl.set_gain(value)
        return GLib.SOURCE_REMOVE

    def _move_apps(self):
        moved = [s["label"] for s in getattr(self, "_streams", [])
                 if pwctl.move_capture_stream(s["index"])]
        self._toast(f"Umgeschaltet: {', '.join(dict.fromkeys(moved))}" if moved
                    else "Umschalten fehlgeschlagen")
        self._refresh_apps()

    # -------------------------------------------------------------- Anwenden ---
    def apply_settings(self):
        if self.busy:
            return
        s = self._gather()
        if s["mode"] == MODE_TWOMIC and not s["ref_mic"]:
            self._set_status("Bitte ein Referenz-Mikrofon wählen.")
            self._set_switch(self.active_row, False)
            return

        self.settings = s
        settings_mod.save(s)

        if not pwctl.is_active():
            self._prev_default_sink = pwctl.default_sink()
            self._prev_default_source = pwctl.default_source()

        # Im Sink-Modus muss die AEC-Wiedergabe auf eine ECHTE Senke zeigen,
        # sonst folgt sie der Standard-Senke (= unserer eigenen) und koppelt zurück.
        if s["mode"] == MODE_SINK and not s["playback_sink"]:
            real = self._prev_default_sink
            s = dict(s, playback_sink=real if real and real != REF_SINK else None)

        self._set_busy(True, "Wird angewendet …")
        threading.Thread(target=self._apply_worker, args=(s,), daemon=True).start()

    def _apply_worker(self, s):
        GLib.idle_add(self._apply_done, s, service.apply(s, AUTOMOVE_SCRIPT))

    def _apply_done(self, s, result):
        ok, migrated, log = result["ok"], result["migrated"], result.get("log", "")
        if ok:
            if result["default_source_set"] is False:
                self._toast("Standard-Eingang ließ sich nicht setzen — "
                            "in der App direkt „Sauberes Mikrofon“ wählen.")
            self._set_switch(self.active_row, True)
            self._set_status(f"Aktiv — Quelle „{CLEAN_DESC}“")
            if migrated:
                self._toast("Alte v1-Konfiguration entfernt")
        else:
            self._set_switch(self.active_row, False)
            self._set_status("Fehlgeschlagen — saubere Quelle erschien nicht.")
            if log:
                self._show_text("Start fehlgeschlagen", log)
        self._reload_devices()
        self._set_busy(False)
        if ok and getattr(self, "_streams", []):
            self._toast("Laufende Apps nutzen noch das rohe Mikrofon — "
                        "oben „Umschalten“.")
        return GLib.SOURCE_REMOVE

    def disable(self):
        if self.busy:
            return
        self._set_busy(True, "Wird deaktiviert …")
        threading.Thread(target=self._disable_worker, daemon=True).start()

    def _disable_worker(self):
        service.disable(self._prev_default_sink, self._prev_default_source)
        GLib.idle_add(self._disable_done)

    def _disable_done(self):
        self._set_switch(self.default_row, False)
        self._set_status("Inaktiv")
        self._reload_devices()
        self._set_busy(False)
        return GLib.SOURCE_REMOVE

    # --------------------------------------------------------------- Messung ---
    def measure(self):
        if self.busy:
            return
        if not pwctl.is_active():
            self._toast("Erst die Bereinigung einschalten.")
            return
        mic, ref = pwctl.aec_input_source(), pwctl.aec_reference_source()
        if not mic or not ref:
            self._toast("AEC noch nicht verbunden — kurz warten und erneut messen.")
            return
        self._set_busy(True, f"Messe {MEASURE_SECONDS} s — bitte Ton abspielen …")
        threading.Thread(target=self._measure_worker, args=(mic, ref),
                         daemon=True).start()

    def _measure_worker(self, mic, ref):
        try:
            from . import measure as measure_mod
        except ImportError:
            GLib.idle_add(self._measure_failed,
                          "Für die Messung wird NumPy benötigt (python-numpy).")
            return
        try:
            with tempfile.TemporaryDirectory(prefix="cleanmymic-") as tmp:
                paths = pwctl.record_triplet(mic, ref, tmp, MEASURE_SECONDS)
                result = measure_mod.analyse_files(paths["ref"], paths["raw"],
                                                   paths["clean"])
        except Exception as exc:  # noqa: BLE001
            GLib.idle_add(self._measure_failed, str(exc))
            return
        GLib.idle_add(self._measure_done, result)

    def _measure_failed(self, message):
        self._set_busy(False)
        self._set_status("Messung fehlgeschlagen")
        self._toast(message)
        return GLib.SOURCE_REMOVE

    def _measure_done(self, r):
        self._set_busy(False)
        lines = [r["verdict"], ""]
        lines.append(f"Lautsprecher-Referenz : {r['ref_dbfs']:6.1f} dBFS")
        lines.append(f"Mikrofon roh          : {r['raw_dbfs']:6.1f} dBFS")
        lines.append(f"Mikrofon bereinigt    : {r['clean_dbfs']:6.1f} dBFS")
        if r["ok"]:
            lines += [
                "",
                "Echoanteil (0 = kein Echo, 1 = nur Echo)",
                f"  roh       : {r['coh_raw']:.3f}",
                f"  bereinigt : {r['coh_clean']:.3f}",
                f"  Reduktion : {r['reduction_db']:.1f} dB",
            ]
            if "raw_active_dbfs" in r:
                lines += [
                    "",
                    "Bei aktivem Lautsprecher",
                    f"  roh       : {r['raw_active_dbfs']:6.1f} dBFS",
                    f"  bereinigt : {r['clean_active_dbfs']:6.1f} dBFS",
                ]
        self._set_status(r["verdict"])
        self._show_text("Echo-Messung", "\n".join(lines))
        return GLib.SOURCE_REMOVE

    def _show_text(self, title, body):
        dialog = Adw.MessageDialog(transient_for=self, heading=title)
        label = Gtk.Label(label=body)
        label.add_css_class("monospace")
        label.set_xalign(0)
        label.set_selectable(True)
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(label)
        scroll.set_min_content_height(240)
        scroll.set_min_content_width(380)
        scroll.set_propagate_natural_height(True)
        dialog.set_extra_child(scroll)
        dialog.add_response("ok", "Schließen")
        dialog.present()

    def _set_busy(self, busy, status=None):
        self.busy = busy
        if status:
            self._set_status(status)
        for w in (self.apply_btn, self.measure_btn, self.mic_row, self.mode_row,
                  self.refmic_row, self.sink_row, self.refresh_btn, self.move_btn):
            w.set_sensitive(not busy)
        if not busy:
            self._update_mode_sensitivity()
            self._refresh_apps()
