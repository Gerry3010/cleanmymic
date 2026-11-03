"""Alles, was mit PipeWire, pactl und systemd spricht.

Gegenüber v1 zwei wesentliche Änderungen:

* **Kein Neustart des Audiostacks mehr.** v1 rief
  `systemctl --user restart pipewire pipewire-pulse wireplumber` — das riss jeden
  laufenden Stream ab, also genau den Voice-Chat, den man gerade tunen will.
  Stattdessen läuft die AEC in einer eigenen `pipewire -c`-Instanz als
  User-Service; „Anwenden" startet nur diesen einen Prozess neu.
* **Geräte werden über `pw-dump` (JSON) gelesen**, nicht durch Textparsing von
  `pactl list`. Letzteres bricht, sobald pactl übersetzt ausgegeben wird.
"""

import json
import os
import subprocess
import time

from .paths import (AUTOMOVE_UNIT_PATH, AUTOSTART_DIR, AUTOSTART_PATH,
                    CONF_NAME, CONF_PATH, LEGACY_CONF_PATH, PW_CONFIG_DIR,
                    UNIT_DIR, UNIT_PATH)
from .spec import (AUTOMOVE_SERVICE, CAPTURE_NODE, CLEAN_SOURCE, INTERNAL_NODES,
                   RECORD_NODE, REFIN_NODE, SERVICE)

# Reproduzierbare, unübersetzte Ausgaben — sonst scheitert jedes Parsing auf
# einem lokalisierten System.
_ENV = dict(os.environ, LC_ALL="C", LANG="C")


def run(cmd, timeout=15):
    """Führt ein Kommando aus; wirft nie, sondern liefert immer CompletedProcess."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, env=_ENV)
    except Exception as exc:  # noqa: BLE001
        return subprocess.CompletedProcess(cmd, 1, "", str(exc))


def _nodes():
    res = run(["pw-dump"])
    try:
        dump = json.loads(res.stdout)
    except ValueError:
        return []
    out = []
    for obj in dump:
        if obj.get("type") != "PipeWire:Interface:Node":
            continue
        props = obj.get("info", {}).get("props", {})
        if props.get("node.name"):
            out.append(props)
    return out


def _devices(media_class):
    seen, out = set(), []
    for props in _nodes():
        if props.get("media.class") != media_class:
            continue
        name = props["node.name"]
        if name in INTERNAL_NODES or name.endswith(".monitor") or name in seen:
            continue
        seen.add(name)
        out.append((name, props.get("node.description") or name))
    return sorted(out, key=lambda x: x[1].lower())


def list_sources():
    return _devices("Audio/Source")


def list_sinks():
    return _devices("Audio/Sink")


def is_active():
    """Ob die saubere Quelle gerade existiert.

    Bewusst über die Kurzliste statt über pw-dump: der Tray fragt das laufend
    ab, und die Kurzliste kostet rund ein Viertel. Exakter Feldvergleich, damit
    kein Knoten mit ähnlichem Präfix fälschlich zählt.
    """
    for line in run(["pactl", "list", "short", "sources"]).stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1].strip() == CLEAN_SOURCE:
            return True
    return False


def default_source():
    return run(["pactl", "get-default-source"]).stdout.strip()


def default_sink():
    return run(["pactl", "get-default-sink"]).stdout.strip()


def set_default_source(name, attempts=5):
    """Setzt den Standard-Eingang und prüft nach, dass er auch hält.

    Direkt nach dem Dienststart ist der neue Knoten dem Session-Manager teils
    noch nicht bekannt: `pactl` meldet dann Erfolg, der Standard springt aber
    gleich wieder zurück. Ohne Nachkontrolle scheitert das lautlos.
    """
    for attempt in range(attempts):
        run(["pactl", "set-default-source", name])
        time.sleep(0.2 * (attempt + 1))
        if default_source() == name:
            return True
    return False


def set_default_sink(name):
    return run(["pactl", "set-default-sink", name]).returncode == 0


def set_gain(percent):
    return run(["pactl", "set-source-volume", CLEAN_SOURCE,
                f"{int(percent)}%"]).returncode == 0


# ------------------------------------------------------- laufende App-Streams ---
def _parse_blocks(text, head):
    """Zerlegt `pactl list`-Ausgaben in (Index, {Eigenschaft: Wert})."""
    blocks, index, props = [], None, {}
    for line in text.splitlines():
        if line.startswith(head):
            if index is not None:
                blocks.append((index, props))
            props = {}
            try:
                index = int(line.split("#", 1)[1].strip())
            except (IndexError, ValueError):
                index = None
        elif index is not None:
            stripped = line.strip()
            if "=" in stripped:
                key, _, val = stripped.partition("=")
                props[key.strip()] = val.strip().strip('"')
            elif stripped.startswith("Source:"):
                props["_source"] = stripped.split(":", 1)[1].strip()
    if index is not None:
        blocks.append((index, props))
    return blocks


def capture_streams():
    """Aufnehmende App-Streams, die auf das saubere Mikrofon umgelegt werden können.

    Eigene Streams müssen zwingend draußen bleiben: würde man den AEC-Aufnahme-
    stream auf die saubere Quelle legen, entstünde eine Schleife.
    """
    out = []
    text = run(["pactl", "list", "source-outputs"]).stdout
    for index, props in _parse_blocks(text, "Source Output #"):
        if props.get("node.name") in INTERNAL_NODES:
            continue
        if props.get("media.class") == "Audio/Sink":
            continue
        label = (props.get("application.process.binary")
                 or props.get("application.name")
                 or props.get("node.name") or f"Stream {index}")
        out.append({"index": index, "label": label,
                    "media": props.get("media.name", ""),
                    "source": props.get("_source", "")})
    return out


def move_capture_stream(index, target=CLEAN_SOURCE):
    return run(["pactl", "move-source-output", str(index), target]).returncode == 0


def _source_names_by_index():
    out = {}
    for line in run(["pactl", "list", "short", "sources"]).stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0].strip().isdigit():
            out[parts[0].strip()] = parts[1].strip()
    return out


def _stream_input(node_name):
    """Von welcher Quelle nimmt unser Stream `node_name` gerade auf?"""
    text = run(["pactl", "list", "source-outputs"]).stdout
    by_index = _source_names_by_index()
    for _index, props in _parse_blocks(text, "Source Output #"):
        if props.get("node.name") == node_name:
            return by_index.get(props.get("_source", ""))
    return None


def aec_input_source():
    """Das Mikrofon, das die AEC gerade wirklich abgreift."""
    return _stream_input(CAPTURE_NODE)


def aec_reference_source():
    """Die Referenz (i.d.R. ein `.monitor`), die die AEC gerade wirklich nutzt."""
    return _stream_input(REFIN_NODE)


# --------------------------------------------------------------- Dienst/Config ---
def migrate_legacy():
    """Entfernt das v1-Drop-in; sonst lädt der Haupt-Daemon die AEC ein zweites Mal."""
    try:
        os.remove(LEGACY_CONF_PATH)
        return True
    except FileNotFoundError:
        return False


def write_conf(text):
    os.makedirs(PW_CONFIG_DIR, exist_ok=True)
    with open(CONF_PATH, "w") as fh:
        fh.write(text)


def write_unit(text):
    os.makedirs(UNIT_DIR, exist_ok=True)
    old = None
    try:
        with open(UNIT_PATH) as fh:
            old = fh.read()
    except OSError:
        pass
    if old == text:
        return False
    with open(UNIT_PATH, "w") as fh:
        fh.write(text)
    run(["systemctl", "--user", "daemon-reload"])
    return True


def write_automove_unit(text):
    os.makedirs(UNIT_DIR, exist_ok=True)
    try:
        with open(AUTOMOVE_UNIT_PATH) as fh:
            if fh.read() == text:
                return False
    except OSError:
        pass
    with open(AUTOMOVE_UNIT_PATH, "w") as fh:
        fh.write(text)
    run(["systemctl", "--user", "daemon-reload"])
    return True


def automove_enabled():
    return run(["systemctl", "--user", "is-enabled",
                AUTOMOVE_SERVICE]).stdout.strip() == "enabled"


def automove_active():
    return run(["systemctl", "--user", "is-active",
                AUTOMOVE_SERVICE]).stdout.strip() == "active"


def set_automove(enabled):
    if enabled:
        run(["systemctl", "--user", "enable", AUTOMOVE_SERVICE], timeout=30)
        return run(["systemctl", "--user", "restart", AUTOMOVE_SERVICE],
                   timeout=30).returncode == 0
    return run(["systemctl", "--user", "disable", "--now", AUTOMOVE_SERVICE],
               timeout=30).returncode == 0


def autostart_enabled():
    return os.path.exists(AUTOSTART_PATH)


def set_autostart(enabled, text=None):
    if not enabled:
        try:
            os.remove(AUTOSTART_PATH)
        except FileNotFoundError:
            pass
        return True
    os.makedirs(AUTOSTART_DIR, exist_ok=True)
    with open(AUTOSTART_PATH, "w") as fh:
        fh.write(text)
    return True


def tray_running(script_path):
    """Läuft das Symbol bereits?

    Verglichen wird die vollständige Kommandozeile gegen den absoluten
    Skriptpfad. Ein lockeres Muster wie "tray.py" träfe sonst auch einen
    Editor, der die Datei offen hat, oder dieses Programm selbst.
    """
    own = str(os.getpid())
    result = run(["pgrep", "-af", "python"])
    for line in result.stdout.splitlines():
        pid, _, cmdline = line.partition(" ")
        if pid != own and cmdline.rstrip().endswith(script_path):
            return True
    return False


def start_tray(script_path):
    """Startet das Symbol, falls es nicht schon läuft."""
    if tray_running(script_path):
        return False
    subprocess.Popen(["/usr/bin/python3", script_path],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return True


def service_active():
    return run(["systemctl", "--user", "is-active", SERVICE]).stdout.strip() == "active"


def service_enabled():
    return run(["systemctl", "--user", "is-enabled", SERVICE]).stdout.strip() == "enabled"


def start_service():
    """Startet nur unsere eigene Instanz neu — andere Audiostreams laufen weiter."""
    return run(["systemctl", "--user", "restart", SERVICE], timeout=30)


def stop_service():
    return run(["systemctl", "--user", "disable", "--now", SERVICE], timeout=30)


def enable_service():
    return run(["systemctl", "--user", "enable", SERVICE], timeout=30)


def service_log(lines=20):
    return run(["journalctl", "--user", "-u", SERVICE, "-n", str(lines),
                "--no-pager"]).stdout


def unit_command():
    return f"/usr/bin/pipewire -c {CONF_NAME}"


def wait_for_source(timeout_s=10.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if is_active():
            return True
        time.sleep(0.25)
    return False


# ------------------------------------------------------------------- Messung ---
def record(target, path, rate=48000):
    """Nimmt von `target` als 16-Bit-Mono-WAV auf, bis der Prozess beendet wird.

    Bewusst `parec` statt `pw-record`: Monitore heißen in Pulse-Notation
    `<sink>.monitor`, und dahinter steckt in PipeWire gar kein eigener Knoten.
    `pw-record --target` kann diesen Namen deshalb nicht auflösen und landet
    still auf der Standardquelle — die Messung vergliche dann das Mikrofon
    mit sich selbst.

    Zwei Zusätze, beide aus stillen Fehlern gelernt:

    * `--latency-msec`: ohne Vorgabe liefert der Server in Blöcken von rund
      1,4 s, und `parec` verwirft beim Beenden den angefangenen Block. Aus
      5 s Aufnahme wurden so 3,4 s.
    * `node.name`: macht den Stream als unseren kenntlich. Sonst hält der
      Auto-Umschalter die Rohaufnahme für eine App am rohen Mikrofon und legt
      sie nach einem Augenblick auf die saubere Quelle — „roh“ wäre dann
      ebenfalls bereinigt.
    """
    return subprocess.Popen(
        ["parec", "-d", target, "--file-format=wav", f"--rate={rate}",
         "--channels=1", "--format=s16le", "--latency-msec=20",
         f"--property=node.name={RECORD_NODE}", path],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_ENV)


def record_together(targets, directory, seconds):
    """Nimmt mehrere Quellen gleichzeitig auf; `targets` ist {Name: Quelle}.

    Gleichzeitig ist wesentlich: nur so beschreiben alle Aufnahmen dieselbe
    akustische Situation und sind vergleichbar.
    """
    paths = {name: os.path.join(directory, f"{name}.wav") for name in targets}
    procs = [record(targets[n], paths[n]) for n in paths]
    time.sleep(seconds)
    for proc in procs:
        proc.terminate()
    for proc in procs:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    return paths


def record_triplet(mic, ref, directory, seconds):
    """Referenz, rohes und bereinigtes Mikrofon — für die Echo-Messung."""
    return record_together({"ref": ref, "raw": mic, "clean": CLEAN_SOURCE},
                           directory, seconds)


def record_probe(mic, directory, seconds):
    """Rohes und bereinigtes Mikrofon — für die Vorher/Nachher-Probe."""
    return record_together({"raw": mic, "clean": CLEAN_SOURCE},
                           directory, seconds)
