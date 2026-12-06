"""Erzeugt die PipeWire-Config und die systemd-Unit — reine Textfunktionen.

Drei am laufenden System verifizierte Eigenheiten von `module-echo-cancel`
stecken hier drin:

1. Im Monitor-Modus (`monitor.mode = true`) wählt **`sink.props node.target`**
   den überwachten Ausgang. `playback.props node.target` wird dort ignoriert —
   der Referenzstream folgt sonst stillschweigend dem Standard-Ausgang.
2. Der Modus legt **keine** virtuelle Sink an. Der Standard-Ausgang bleibt
   unangetastet, Apps müssen nicht umgeroutet werden.
3. Ohne `audio.channels = 1` liefert die AEC eine Stereo-Quelle, obwohl das
   Mikrofon mono ist.
"""

from .spec import (AEC_PARAMS, AEC_SOURCE, CAPTURE_NODE, CLEAN_DESC,
                   SERVICE as SERVICE_NAME,
                   CLEAN_SOURCE, FX_NODE, MODE_MONITOR, MODE_TWOMIC,
                   NULL_SINK, REF_SINK, REFIN_NODE, SAMPLE_RATE)

HEADER = "# CleanMyMic – automatisch generiert. Nicht von Hand editieren.\n"

# Basismodule, die eine eigenständige `pipewire -c`-Instanz braucht, um sich mit
# dem Haupt-Daemon zu verbinden (analog /usr/share/pipewire/filter-chain.conf).
BASE = """context.properties = {
    log.level = 0
}
context.spa-libs = {
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}
"""

BASE_MODULES = [
    "  { name = libpipewire-module-rt args = { } flags = [ ifexists nofail ] }",
    "  { name = libpipewire-module-protocol-native }",
    "  { name = libpipewire-module-client-node }",
    "  { name = libpipewire-module-adapter }",
]


def fmt_num(v):
    """Formatiert eine Zahl für SPA-JSON (Ganzzahl, wenn verlustfrei möglich)."""
    v = float(v)
    return str(int(v)) if v.is_integer() else f"{v:.2f}"


def _target(node):
    """`node.target`-Zeile — oder ein Kommentar, wenn Systemstandard gelten soll."""
    return f'node.target = "{node}"' if node else "# node.target = (Standard)"


def build_conf(s):
    """Baut den Text der PipeWire-Config aus dem Einstellungs-Dict `s`."""
    mode = s.get("mode", MODE_MONITOR)
    monitor_mode = mode == MODE_MONITOR

    aec_lines = "\n".join(
        f"        {key} = {'true' if s.get('aec', {}).get(key) else 'false'}"
        for key, _label, _default, _hint in AEC_PARAMS
    )

    enabled_fx = [e for e in s.get("effects", []) if e.get("enabled")]
    # Mit Effekten ist die AEC-Quelle nur eine Zwischenstufe; die Filterkette
    # liefert dann die Quelle, die der Nutzer in seinen Apps sieht.
    aec_src = AEC_SOURCE if enabled_fx else CLEAN_SOURCE
    aec_desc = "CleanMyMic (intern)" if enabled_fx else CLEAN_DESC

    if monitor_mode:
        # Referenz = Monitor des gewählten Ausgangs. Siehe Punkt 1 im Modul-Docstring.
        ref_target = _target(s.get("playback_sink"))
    elif mode == MODE_TWOMIC:
        ref_target = "# Referenz kommt per Loopback vom zweiten Mikrofon"
    else:
        ref_target = "# Referenz kommt von Apps, die auf diese Sink spielen"

    # Wohin die AEC ihr Referenzsignal weiterreicht. Im Monitor-Modus gibt es
    # keinen solchen Pfad; im Zwei-Mic-Modus muss er ins Leere laufen, sonst
    # landet das Referenz-Mic wieder auf den Lautsprechern.
    if monitor_mode:
        playback_target = "# im Monitor-Modus ungenutzt"
    elif mode == MODE_TWOMIC:
        playback_target = _target(NULL_SINK)
    else:
        playback_target = _target(s.get("playback_sink"))

    echo = f"""  {{ name = libpipewire-module-echo-cancel
    args = {{
      library.name = aec/libspa-aec-webrtc
      monitor.mode = {'true' if monitor_mode else 'false'}
      audio.rate = {SAMPLE_RATE}
      audio.channels = 1
      audio.position = [ MONO ]
      aec.args = {{
{aec_lines}
      }}
      capture.props = {{
        node.name = "{CAPTURE_NODE}"
        node.description = "CleanMyMic Aufnahme"
        {_target(s.get('primary_mic'))}
        audio.position = [ MONO ]
      }}
      source.props = {{
        node.name = "{aec_src}"
        node.description = "{aec_desc}"
        media.class = Audio/Source
        audio.position = [ MONO ]
      }}
      sink.props = {{
        node.name = "{REFIN_NODE if monitor_mode else REF_SINK}"
        node.description = "CleanMyMic Referenz"
        {ref_target}
      }}
      playback.props = {{
        {playback_target}
      }}
    }}
  }}"""

    modules = list(BASE_MODULES) + [echo]
    objects = ""

    if mode == MODE_TWOMIC:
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
        modules.append(f"""  {{ name = libpipewire-module-loopback
    args = {{
      node.description = "CleanMyMic Referenz-Einspeisung"
      capture.props = {{
        {_target(s.get('ref_mic'))}
        node.passive = true
      }}
      playback.props = {{
        node.target = "{REF_SINK}"
      }}
    }}
  }}""")

    if enabled_fx:
        modules.append(build_fx_module(enabled_fx))

    return HEADER + BASE + objects + "context.modules = [\n" + "\n".join(modules) + "\n]\n"


def build_fx_module(enabled_fx):
    """Filterkette: AEC-Zwischenquelle -> Biquads in Reihe -> finale Quelle."""
    node_lines, link_lines, prev = [], [], None
    for e in enabled_fx:
        controls = dict(e.get("extra", {}))
        controls.update(e.get("values", {}))
        ctrl = " ".join(f'"{k}" = {fmt_num(v)}' for k, v in controls.items())
        node_lines.append(
            f'          {{ type = builtin label = {e["bq"]} '
            f'name = {e["key"]} control = {{ {ctrl} }} }}')
        if prev is not None:
            link_lines.append(
                f'          {{ output = "{prev}:Out" input = "{e["key"]}:In" }}')
        prev = e["key"]

    return f"""  {{ name = libpipewire-module-filter-chain
    args = {{
      node.name = "{FX_NODE}"
      node.description = "CleanMyMic Effekte"
      audio.channels = 1
      audio.position = [ MONO ]
      filter.graph = {{
        nodes = [
{chr(10).join(node_lines)}
        ]
        links = [
{chr(10).join(link_lines)}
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


def build_automove_unit(script_path):
    """Unit des Auto-Umschalters.

    Hängt an cleanmymic.service statt an pipewire: ohne saubere Quelle hat der
    Dienst nichts zu tun, und so startet und stoppt er automatisch mit ihr.
    `WantedBy` auf den Hauptdienst holt ihn nach jedem Neustart des Hauptdienstes
    zurück, nicht nur beim Anmelden.
    """
    return f"""# CleanMyMic – automatisch generiert. Nicht von Hand editieren.
[Unit]
Description=CleanMyMic schaltet neue Aufnahmen automatisch um
After={SERVICE_NAME}
BindsTo={SERVICE_NAME}
PartOf={SERVICE_NAME}

[Service]
Type=simple
ExecStart=/usr/bin/python3 {script_path}
Restart=on-failure
RestartSec=2
Slice=session.slice

[Install]
WantedBy=default.target {SERVICE_NAME}
"""


def build_autostart_desktop(script_path):
    """XDG-Autostart-Eintrag für das Statusleisten-Symbol.

    Bewusst XDG-Autostart statt systemd-Unit: das Symbol braucht eine
    Grafiksitzung mit vorhandenem Tray, und darauf wartet XDG-Autostart von
    sich aus.
    """
    return f"""[Desktop Entry]
Type=Application
Name=CleanMyMic (Statusleiste)
Comment=Echobereinigung aus der Statusleiste steuern
Exec=/usr/bin/python3 {script_path}
Icon=audio-input-microphone
Terminal=false
Categories=AudioVideo;Audio;Utility;GTK;
X-GNOME-Autostart-enabled=true
"""


def build_unit(conf_name):
    """systemd-User-Unit nach dem Muster von PipeWires filter-chain.service.

    `PartOf` sorgt dafür, dass ein Neustart von PipeWire unsere Instanz mitnimmt —
    ohne das läuft sie nach einem PipeWire-Neustart als Leiche weiter.

    `WantedBy=pipewire.service` holt sie zurück, wenn PipeWire neu startet. Ohne
    das stoppt `BindsTo` die Instanz beim Abmelden mit, und bei einer schnellen
    Neuanmeldung bleibt sie aus: Der User-Manager läuft dann weiter und erreicht
    `default.target` nicht noch einmal (passiert am 04.12.2026).
    """
    return f"""# CleanMyMic – automatisch generiert. Nicht von Hand editieren.
[Unit]
Description=CleanMyMic Echobereinigung
After=pipewire.service pipewire-session-manager.service
BindsTo=pipewire.service
PartOf=pipewire.service

[Service]
Type=simple
ExecStart=/usr/bin/pipewire -c {conf_name}
Restart=on-failure
RestartSec=1
Slice=session.slice

[Install]
WantedBy=default.target pipewire.service
"""
