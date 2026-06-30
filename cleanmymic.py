#!/usr/bin/env python3
"""CleanMyMic — system-weite Echo-/Lautsprecher-Bereinigung mit Tuning-UI.

Orchestriert PipeWire (`module-echo-cancel`, WebRTC-AEC) zu einer bereinigten
virtuellen Quelle „Sauberes Mikrofon", die system-weit als Eingang dient. Zwei
Referenzmodi:

* **PC-Wiedergabe** — das vom PC abgespielte Signal ist die Referenz (Standard-AEC).
* **Mikrofon vorm Lautsprecher** — ein zweites Mic liefert die Referenz, die per
  `module-loopback` in die AEC-Senke gespeist wird (experimentell, für extern
  abgespielten Sound).

Das Ergebnis lässt sich verstärken (Quell-Lautstärke > 100 %) und als Standard-
Eingang setzen. Konfiguration wird als PipeWire-Drop-in persistiert.

Start:  python3 cleanmymic.py
"""

import os
import re
import subprocess
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

APP_ID = "de.geraldhofbauer.CleanMyMic"

# Namen der virtuellen Knoten, die wir anlegen
CLEAN_SOURCE = "cleanmymic_source"   # finale, vom Nutzer gewählte Quelle
AEC_SOURCE = "cleanmymic_aec"        # interne AEC-Quelle, wenn Effekte aktiv sind
REF_SINK = "cleanmymic_ref"
NULL_SINK = "cleanmymic_null"
CLEAN_DESC = "Sauberes Mikrofon (CleanMyMic)"

CONF_DIR = os.path.join(GLib.get_user_config_dir(), "pipewire", "pipewire.conf.d")
CONF_PATH = os.path.join(CONF_DIR, "cleanmymic.conf")

DEFAULT_LABEL = "Systemstandard"

# WebRTC-AEC-Tuning: (Schlüssel, Anzeigename, Default-an)
AEC_PARAMS = [
    ("webrtc.noise_suppression", "Rauschunterdrückung", True),
    ("webrtc.high_pass_filter", "Hochpassfilter", True),
    ("webrtc.transient_suppression", "Transienten-Unterdrückung", True),
    ("webrtc.gain_control", "Auto-Verstärkung (AGC)", False),
    ("webrtc.voice_detection", "Sprecherkennung", False),
]

MODE_PLAYBACK = "playback"
MODE_TWOMIC = "twomic"

# Chainbare Effekte über PipeWires builtin-Filter-Chain (Biquads). In dieser Reihen-
# folge in Reihe geschaltet. Jeder Effekt: key, Label, Hinweis, Biquad-Label,
# feste Zusatz-Controls und die im UI einstellbaren Parameter
# (Name, Min, Max, Default, Schrittweite, Einheit).
EFFECTS = [
    {"key": "hp", "label": "Hochpass", "hint": "entfernt Tieffrequenz-Rumpeln",
     "bq": "bq_highpass", "extra": {"Q": 0.7},
     "params": [("Freq", 20, 400, 90, 5, "Hz")]},
    {"key": "bass", "label": "Bass", "hint": "Tiefen anheben oder absenken",
     "bq": "bq_lowshelf", "extra": {"Freq": 120, "Q": 0.7},
     "params": [("Gain", -12, 12, 0, 1, "dB")]},
    {"key": "mid", "label": "Mitten", "hint": "Präsenz / Stimme",
     "bq": "bq_peaking", "extra": {"Q": 1.0},
     "params": [("Freq", 300, 5000, 2200, 50, "Hz"), ("Gain", -12, 12, 0, 1, "dB")]},
    {"key": "treble", "label": "Höhen", "hint": "Brillanz / Luft",
     "bq": "bq_highshelf", "extra": {"Freq": 6000, "Q": 0.7},
     "params": [("Gain", -12, 12, 0, 1, "dB")]},
    {"key": "lp", "label": "Tiefpass", "hint": "zähmt Zischeln und harte Höhen",
     "bq": "bq_lowpass", "extra": {"Q": 0.7},
     "params": [("Freq", 2000, 20000, 16000, 100, "Hz")]},
]

PARAM_LABELS = {"Freq": "Frequenz", "Gain": "Verstärkung", "Q": "Güte"}


def fmt_num(v):
    """Formatiert eine Zahl für die SPA-JSON-Config (Ganzzahl wenn möglich)."""
    v = float(v)
    return str(int(v)) if v.is_integer() else f"{v:.2f}"


def run(cmd, timeout=15):
    """Führt ein Kommando aus und liefert CompletedProcess (nie werfend)."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return subprocess.CompletedProcess(cmd, 1, "", str(exc))


# ----------------------------------------------------------------- PipeWire ---
class PwController:
    """Kapselt alle PipeWire-Operationen (Geräte, Drop-in, Neustart, Live-Calls)."""

    @staticmethod
    def _parse_list(kind):
        """Liest (node.name, Beschreibung) aus `pactl list <kind>`."""
        out = run(["pactl", "list", kind]).stdout
        items, name, desc = [], None, None
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("Name:"):
                name = s[len("Name:"):].strip()
            elif s.startswith("Description:"):
                desc = s[len("Description:"):].strip()
            elif not s and name:
                items.append((name, desc or name))
                name, desc = None, None
        if name:
            items.append((name, desc or name))
        return items

    @classmethod
    def list_sources(cls):
        result = []
        for name, desc in cls._parse_list("sources"):
            if name.endswith(".monitor") or name in (CLEAN_SOURCE, AEC_SOURCE,
                                                      REF_SINK, NULL_SINK):
                continue
            result.append((name, desc))
        return result

    @classmethod
    def list_sinks(cls):
        result = []
        for name, desc in cls._parse_list("sinks"):
            if name in (REF_SINK, NULL_SINK):
                continue
            result.append((name, desc))
        return result

    @staticmethod
    def is_active():
        out = run(["pactl", "list", "short", "sources"]).stdout
        return CLEAN_SOURCE in out

    @staticmethod
    def default_source():
        return run(["pactl", "get-default-source"]).stdout.strip()

    @staticmethod
    def default_sink():
        return run(["pactl", "get-default-sink"]).stdout.strip()

    # ------------------------------------------------------ Drop-in-Config ---
    @staticmethod
    def build_conf(s):
        """Erzeugt den PipeWire-Drop-in-Text aus den UI-Einstellungen `s`."""
        aec_lines = "\n".join(
            f"          {key} = {'true' if s['aec'].get(key) else 'false'}"
            for key, _label, _d in AEC_PARAMS
        )

        def target(node):
            return f'node.target = "{node}"' if node else "# node.target = (Standard)"

        enabled_fx = [e for e in s.get("effects", []) if e["enabled"]]
        use_fx = bool(enabled_fx)
        # Mit Effekten erzeugt die AEC eine interne (Mono-)Quelle; die Filterkette
        # liefert dann die finale, vom Nutzer gewählte Quelle CLEAN_SOURCE.
        aec_src_name = AEC_SOURCE if use_fx else CLEAN_SOURCE
        aec_src_desc = "CleanMyMic (intern)" if use_fx else CLEAN_DESC
        aec_src_mono = ("\n        audio.channels = 1"
                        "\n        audio.position = [ MONO ]") if use_fx else ""

        objects = ""
        modules = []

        echo = f"""  {{ name = libpipewire-module-echo-cancel
    args = {{
      library.name = aec/libspa-aec-webrtc
      monitor.mode = false
      aec.args = {{
{aec_lines}
      }}
      capture.props = {{
        {target(s['primary_mic'])}
        node.passive = true
      }}
      source.props = {{
        node.name = "{aec_src_name}"
        node.description = "{aec_src_desc}"
        media.class = Audio/Source{aec_src_mono}
      }}
      sink.props = {{
        node.name = "{REF_SINK}"
        node.description = "CleanMyMic Referenz"
      }}
      playback.props = {{
        {target(NULL_SINK if s['mode'] == MODE_TWOMIC else s['playback_sink'])}
        node.passive = true
      }}
    }}
  }}"""
        modules.append(echo)

        if s["mode"] == MODE_TWOMIC:
            # Stumme Senke als Ziel der AEC-Wiedergabe (kein Feedback).
            objects = f"""context.objects = [
  {{ factory = adapter
    args = {{
      factory.name = support.null-audio-sink
      node.name = "{NULL_SINK}"
      node.description = "CleanMyMic Null"
      media.class = Audio/Sink
      audio.position = [ FL FR ]
    }}
  }}
]
"""
            # Loopback speist das Mic vorm Lautsprecher als Referenz in die AEC-Senke.
            loop = f"""  {{ name = libpipewire-module-loopback
    args = {{
      node.description = "CleanMyMic Referenz-Einspeisung"
      capture.props = {{
        {target(s['ref_mic'])}
        node.passive = true
      }}
      playback.props = {{
        node.target = "{REF_SINK}"
      }}
    }}
  }}"""
            modules.append(loop)

        if use_fx:
            modules.append(PwController._build_fx_module(enabled_fx))

        header = "# CleanMyMic – automatisch generiert. Nicht von Hand editieren.\n"
        mod_block = "context.modules = [\n" + "\n".join(modules) + "\n]\n"
        return header + objects + mod_block

    @staticmethod
    def _build_fx_module(enabled_fx):
        """Baut das filter-chain-Modul: AEC-Quelle -> Effektkette -> finale Quelle."""
        node_lines, link_lines, prev = [], [], None
        for e in enabled_fx:
            ctrl = dict(e["extra"])
            ctrl.update(e["values"])
            ctrl_str = " ".join(f'"{k}" = {fmt_num(v)}' for k, v in ctrl.items())
            node_lines.append(
                f'          {{ type = builtin label = {e["bq"]} '
                f'name = {e["key"]} control = {{ {ctrl_str} }} }}')
            if prev is not None:
                link_lines.append(
                    f'          {{ output = "{prev}:Out" input = "{e["key"]}:In" }}')
            prev = e["key"]
        nodes = "\n".join(node_lines)
        links = "\n".join(link_lines)
        return f"""  {{ name = libpipewire-module-filter-chain
    args = {{
      node.description = "CleanMyMic Effekte"
      audio.channels = 1
      audio.position = [ MONO ]
      filter.graph = {{
        nodes = [
{nodes}
        ]
        links = [
{links}
        ]
      }}
      capture.props = {{
        node.target = "{AEC_SOURCE}"
        media.class = Stream/Input/Audio
        node.passive = true
      }}
      playback.props = {{
        node.name = "{CLEAN_SOURCE}"
        node.description = "{CLEAN_DESC}"
        media.class = Audio/Source
      }}
    }}
  }}"""

    @classmethod
    def write_conf(cls, s):
        os.makedirs(CONF_DIR, exist_ok=True)
        with open(CONF_PATH, "w") as fh:
            fh.write(cls.build_conf(s))

    @staticmethod
    def remove_conf():
        try:
            os.remove(CONF_PATH)
        except FileNotFoundError:
            pass

    @staticmethod
    def restart():
        return run(
            ["systemctl", "--user", "restart",
             "pipewire", "pipewire-pulse", "wireplumber"],
            timeout=30,
        )

    @staticmethod
    def wait_for_source(timeout_s=10):
        import time
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if PwController.is_active():
                return True
            time.sleep(0.3)
        return False

    # -------------------------------------------------------------- Live ---
    @staticmethod
    def set_gain(percent):
        run(["pactl", "set-source-volume", CLEAN_SOURCE, f"{int(percent)}%"])

    @staticmethod
    def set_default_source(name):
        run(["pactl", "set-default-source", name])

    @staticmethod
    def set_default_sink(name):
        run(["pactl", "set-default-sink", name])


# -------------------------------------------------------------------- Window ---
class CleanMyMicWindow(Adw.ApplicationWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_title("CleanMyMic")
        self.set_default_size(480, 720)

        self.busy = False
        self._suspend = 0          # unterdrückt Switch-Handler bei programmatischem Setzen
        self._gain_timer = None
        self._prev_default_sink = None
        self._prev_default_source = None
        # parallele Listen zu den ComboRow-Modellen (node.name oder None)
        self.mic_nodes = []
        self.sink_nodes = []

        self._build_ui()
        self._reload_devices()
        self._sync_from_system()

    # --------------------------------------------------------------- UI ---
    def _build_ui(self):
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic")
        self.refresh_btn.set_tooltip_text("Geräte neu einlesen")
        self.refresh_btn.connect("clicked", lambda *_: self._reload_devices())
        header.pack_start(self.refresh_btn)
        toolbar.add_top_bar(header)

        page = Adw.PreferencesPage()

        # --- Status ---
        grp_status = Adw.PreferencesGroup(title="Status")
        self.active_row = Adw.SwitchRow(
            title="Bereinigung aktiv",
            subtitle="Lädt die virtuelle Quelle 'Sauberes Mikrofon' (system-weit, persistent)",
        )
        self.active_row.connect("notify::active", self._on_active_toggled)
        grp_status.add(self.active_row)

        self.default_row = Adw.SwitchRow(
            title="Als Standard-Eingang setzen",
            subtitle="Alle Apps nutzen dann das saubere Mikrofon",
        )
        self.default_row.connect("notify::active", self._on_default_toggled)
        grp_status.add(self.default_row)

        self.status_row = Adw.ActionRow(title="Bereit")
        self.status_row.add_css_class("dim-label")
        grp_status.add(self.status_row)
        page.add(grp_status)

        # --- Quellen ---
        grp_src = Adw.PreferencesGroup(
            title="Quellen",
            description="Änderungen hier mit 'Anwenden' aktiv schalten",
        )
        self.mic_row = Adw.ComboRow(title="Primäres Mikrofon", subtitle="das Mic bei dir")
        grp_src.add(self.mic_row)

        self.mode_row = Adw.ComboRow(title="Referenz")
        mode_model = Gtk.StringList()
        mode_model.append("PC-Wiedergabe")
        mode_model.append("Mikrofon vorm Lautsprecher (experimentell)")
        self.mode_row.set_model(mode_model)
        self.mode_row.connect("notify::selected", self._on_mode_changed)
        grp_src.add(self.mode_row)

        self.refmic_row = Adw.ComboRow(title="Referenz-Mikrofon", subtitle="das Mic vorm Lautsprecher")
        grp_src.add(self.refmic_row)

        self.sink_row = Adw.ComboRow(title="Wiedergabe-Ausgang", subtitle="wo du den Ton weiter hörst")
        grp_src.add(self.sink_row)
        page.add(grp_src)

        # --- Tuning ---
        grp_tune = Adw.PreferencesGroup(title="Bereinigung (Tuning)")
        self.aec_switches = {}
        for key, label, default_on in AEC_PARAMS:
            row = Adw.SwitchRow(title=label)
            row.set_active(default_on)
            grp_tune.add(row)
            self.aec_switches[key] = row
        page.add(grp_tune)

        # --- Verstärkung ---
        grp_gain = Adw.PreferencesGroup(title="Verstärkung")
        gain_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for m in ("top", "bottom", "start", "end"):
            getattr(gain_box, f"set_margin_{m}")(6)
        gain_box.append(Gtk.Image.new_from_icon_name("audio-volume-high-symbolic"))
        self.gain_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 200, 5)
        self.gain_scale.set_value(100)
        self.gain_scale.set_hexpand(True)
        self.gain_scale.set_draw_value(True)
        self.gain_scale.set_value_pos(Gtk.PositionType.RIGHT)
        self.gain_scale.add_mark(100, Gtk.PositionType.BOTTOM, "100%")
        self.gain_scale.connect("value-changed", self._on_gain_changed)
        gain_box.append(self.gain_scale)
        grp_gain.add(gain_box)
        page.add(grp_gain)

        # --- Effekte (chainbare Kette) ---
        grp_fx = Adw.PreferencesGroup(
            title="Effekte (Kette)",
            description="In Reihe geschaltet, von oben nach unten. Einschalten + 'Anwenden'.",
        )
        self.effects = []
        for spec in EFFECTS:
            exp = Adw.ExpanderRow(title=spec["label"], subtitle=spec["hint"])
            exp.set_show_enable_switch(True)
            exp.set_enable_expansion(False)
            scales = {}
            for (pname, pmin, pmax, pdef, step, unit) in spec["params"]:
                prow = Adw.ActionRow(title=f"{PARAM_LABELS.get(pname, pname)} ({unit})")
                scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,
                                                 pmin, pmax, step)
                scale.set_value(pdef)
                scale.set_hexpand(True)
                scale.set_size_request(200, -1)
                scale.set_draw_value(True)
                scale.set_value_pos(Gtk.PositionType.RIGHT)
                prow.add_suffix(scale)
                exp.add_row(prow)
                scales[pname] = scale
            grp_fx.add(exp)
            self.effects.append({"spec": spec, "row": exp, "scales": scales})
        page.add(grp_fx)

        # --- Anwenden ---
        grp_apply = Adw.PreferencesGroup()
        apply_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        apply_box.set_margin_top(8)
        self.apply_btn = Gtk.Button()
        self.apply_btn.set_child(Adw.ButtonContent(
            icon_name="emblem-ok-symbolic", label="Anwenden"))
        self.apply_btn.add_css_class("pill")
        self.apply_btn.add_css_class("suggested-action")
        self.apply_btn.set_halign(Gtk.Align.CENTER)
        self.apply_btn.connect("clicked", lambda *_: self.apply_settings())
        hint = Gtk.Label(label="Anwenden startet die Audiodienste kurz neu (~1 s Aussetzer).")
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")
        apply_box.append(self.apply_btn)
        apply_box.append(hint)
        grp_apply.add(apply_box)
        page.add(grp_apply)

        toolbar.set_content(page)
        self.set_content(toolbar)

    # --------------------------------------------------------- Geräte ---
    def _reload_devices(self):
        sources = PwController.list_sources()
        sinks = PwController.list_sinks()

        # Mikrofone (primär + Referenz): Systemstandard + alle Quellen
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

        # Wiedergabe-Ausgänge: Systemstandard + alle Senken
        prev_sink = self._selected_node(self.sink_row, self.sink_nodes)
        self.sink_nodes = [None] + [n for n, _d in sinks]
        sink_model = Gtk.StringList()
        sink_model.append(DEFAULT_LABEL)
        for _n, d in sinks:
            sink_model.append(d)
        self.sink_row.set_model(sink_model)
        self._restore_selection(self.sink_row, self.sink_nodes, prev_sink)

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

    # ----------------------------------------------- System-Sync / State ---
    def _sync_from_system(self):
        active = PwController.is_active()
        self._set_switch(self.active_row, active)
        self._update_mode_sensitivity()
        if active:
            self._set_status(f"Aktiv — Quelle '{CLEAN_DESC}'")
        else:
            self._set_status("Inaktiv")

    def _set_switch(self, row, value):
        """Setzt eine SwitchRow, ohne ihren notify::active-Handler auszulösen.

        handler_block_by_func ist mit gebundenen Methoden in PyGObject unzuverlässig,
        daher ein einfacher Reentrancy-Zähler.
        """
        self._suspend += 1
        try:
            row.set_active(value)
        finally:
            self._suspend -= 1

    def _set_status(self, text):
        self.status_row.set_title(text)

    def _update_mode_sensitivity(self):
        twomic = self.mode_row.get_selected() == 1
        self.refmic_row.set_sensitive(twomic)
        self.sink_row.set_sensitive(not twomic)

    def _on_mode_changed(self, *_a):
        self._update_mode_sensitivity()

    # Gather current UI state into a settings dict
    def _gather(self):
        return {
            "primary_mic": self._selected_node(self.mic_row, self.mic_nodes),
            "ref_mic": self._selected_node(self.refmic_row, self.mic_nodes),
            "playback_sink": self._selected_node(self.sink_row, self.sink_nodes),
            "mode": MODE_TWOMIC if self.mode_row.get_selected() == 1 else MODE_PLAYBACK,
            "aec": {k: self.aec_switches[k].get_active() for k, _l, _d in AEC_PARAMS},
            "effects": [
                {"key": e["spec"]["key"], "bq": e["spec"]["bq"],
                 "extra": e["spec"]["extra"],
                 "enabled": e["row"].get_enable_expansion(),
                 "values": {p: sc.get_value() for p, sc in e["scales"].items()}}
                for e in self.effects
            ],
        }

    # ----------------------------------------------------- Aktionen ---
    def _on_active_toggled(self, row, _param):
        if self._suspend:
            return
        if row.get_active():
            self.apply_settings()
        else:
            self.disable()

    def _on_default_toggled(self, row, _param):
        if self._suspend:
            return
        if not PwController.is_active():
            return
        if row.get_active():
            PwController.set_default_source(CLEAN_SOURCE)
        elif self._prev_default_source:
            PwController.set_default_source(self._prev_default_source)

    def _on_gain_changed(self, scale):
        if self._gain_timer is not None:
            GLib.source_remove(self._gain_timer)
        value = int(scale.get_value())
        self._gain_timer = GLib.timeout_add(120, self._apply_gain, value)

    def _apply_gain(self, value):
        self._gain_timer = None
        if PwController.is_active():
            PwController.set_gain(value)
        return GLib.SOURCE_REMOVE

    def apply_settings(self):
        if self.busy:
            return
        s = self._gather()
        if s["mode"] == MODE_TWOMIC and not s["ref_mic"]:
            self._set_status("Bitte ein Referenz-Mikrofon wählen.")
            self._set_switch(self.active_row, False)
            return
        # vorherige Defaults merken (für sauberes Zurücksetzen)
        if not PwController.is_active():
            self._prev_default_sink = PwController.default_sink()
            self._prev_default_source = PwController.default_source()
        # PC-Modus: die AEC-Wiedergabe muss auf eine ECHTE Senke zeigen, sonst folgt
        # sie der Default-Sink (= cleanmymic_ref) → Rückkopplung. Standardwahl auflösen.
        if s["mode"] == MODE_PLAYBACK and not s["playback_sink"]:
            real = self._prev_default_sink
            s["playback_sink"] = real if real and real != REF_SINK else None
        self._set_busy(True, "Wird angewendet … Audiodienste starten neu")
        threading.Thread(target=self._apply_worker, args=(s,), daemon=True).start()

    def _apply_worker(self, s):
        PwController.write_conf(s)
        PwController.restart()
        ok = PwController.wait_for_source()
        GLib.idle_add(self._apply_done, s, ok)

    def _apply_done(self, s, ok):
        if ok:
            # In PC-Modus: Programm-Audio über die AEC-Senke leiten (= Referenz)
            if s["mode"] == MODE_PLAYBACK:
                PwController.set_default_sink(REF_SINK)
            if self.default_row.get_active():
                PwController.set_default_source(CLEAN_SOURCE)
            PwController.set_gain(int(self.gain_scale.get_value()))
            self._set_switch(self.active_row, True)
            self._set_status(f"Aktiv — Quelle '{CLEAN_DESC}'")
        else:
            self._set_switch(self.active_row, False)
            self._set_status("Fehlgeschlagen — saubere Quelle erschien nicht.")
        self._reload_devices()
        self._set_busy(False)
        return GLib.SOURCE_REMOVE

    def disable(self):
        if self.busy:
            return
        self._set_busy(True, "Wird deaktiviert …")
        threading.Thread(target=self._disable_worker, daemon=True).start()

    def _disable_worker(self):
        # Defaults zurücksetzen, solange die virtuellen Knoten noch existieren
        if self._prev_default_sink:
            PwController.set_default_sink(self._prev_default_sink)
        if self._prev_default_source:
            PwController.set_default_source(self._prev_default_source)
        PwController.remove_conf()
        PwController.restart()
        GLib.idle_add(self._disable_done)

    def _disable_done(self):
        self._set_switch(self.default_row, False)
        self._set_status("Inaktiv")
        self._reload_devices()
        self._set_busy(False)
        return GLib.SOURCE_REMOVE

    def _set_busy(self, busy, status=None):
        self.busy = busy
        if status:
            self._set_status(status)
        for w in (self.apply_btn, self.mic_row, self.mode_row, self.refmic_row,
                  self.sink_row, self.refresh_btn):
            w.set_sensitive(not busy)
        if not busy:
            self._update_mode_sensitivity()


class CleanMyMicApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        win = self.props.active_window
        if not win:
            win = CleanMyMicWindow(application=self)
        win.present()


def main():
    app = CleanMyMicApp()
    return app.run(None)


if __name__ == "__main__":
    raise SystemExit(main())
