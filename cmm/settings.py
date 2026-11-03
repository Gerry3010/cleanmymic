"""Laden/Speichern der Einstellungen als JSON.

v1 hatte keine Persistenz: nach einem App-Neustart standen alle Schalter wieder
auf Default, und das nächste „Anwenden" hat die eingestellte Effektkette
überschrieben. Deshalb wird der komplette UI-Zustand hier abgelegt.
"""

import json
import os

from .paths import SETTINGS_DIR, SETTINGS_PATH
from .spec import (AEC_PARAMS, EFFECTS, MODE_MONITOR, MODE_SINK, MODE_TWOMIC,
                   PROBE_DEFAULT_SECONDS, PROBE_MAX_SECONDS, PROBE_MIN_SECONDS)

VALID_MODES = (MODE_MONITOR, MODE_SINK, MODE_TWOMIC)


def defaults():
    return {
        "mode": MODE_MONITOR,
        "primary_mic": None,
        "ref_mic": None,
        "playback_sink": None,
        "gain": 100,
        "set_default_source": True,
        "auto_move": False,
        "tray": False,
        "probe_seconds": PROBE_DEFAULT_SECONDS,
        "aec": {key: default for key, _l, default, _h in AEC_PARAMS},
        "effects": [
            {
                "key": spec["key"],
                "bq": spec["bq"],
                "extra": dict(spec["extra"]),
                "enabled": False,
                "values": {p[0]: p[3] for p in spec["params"]},
            }
            for spec in EFFECTS
        ],
    }


def normalize(raw):
    """Führt gespeicherte Werte mit den Defaults zusammen.

    Unbekannte oder kaputte Felder werden verworfen statt zu werfen — eine
    beschädigte Datei darf die App nicht am Starten hindern.
    """
    s = defaults()
    if not isinstance(raw, dict):
        return s

    if raw.get("mode") in VALID_MODES:
        s["mode"] = raw["mode"]

    for key in ("primary_mic", "ref_mic", "playback_sink"):
        val = raw.get(key)
        if val is None or isinstance(val, str):
            s[key] = val or None

    gain = raw.get("gain")
    if isinstance(gain, (int, float)):
        s["gain"] = int(max(0, min(200, gain)))

    probe = raw.get("probe_seconds")
    if isinstance(probe, (int, float)) and not isinstance(probe, bool):
        s["probe_seconds"] = int(max(PROBE_MIN_SECONDS,
                                     min(PROBE_MAX_SECONDS, probe)))

    for key in ("set_default_source", "auto_move", "tray"):
        if isinstance(raw.get(key), bool):
            s[key] = raw[key]

    raw_aec = raw.get("aec")
    if isinstance(raw_aec, dict):
        for key in s["aec"]:
            if isinstance(raw_aec.get(key), bool):
                s["aec"][key] = raw_aec[key]

    raw_fx = {e.get("key"): e for e in raw.get("effects", [])
              if isinstance(e, dict)} if isinstance(raw.get("effects"), list) else {}
    for eff, spec in zip(s["effects"], EFFECTS):
        stored = raw_fx.get(eff["key"])
        if not stored:
            continue
        if isinstance(stored.get("enabled"), bool):
            eff["enabled"] = stored["enabled"]
        vals = stored.get("values")
        if not isinstance(vals, dict):
            continue
        # Regler nur innerhalb ihrer im Spec definierten Grenzen übernehmen.
        for pname, pmin, pmax, _pdef, _step, _unit in spec["params"]:
            v = vals.get(pname)
            if isinstance(v, (int, float)):
                eff["values"][pname] = float(max(pmin, min(pmax, v)))
    return s


def load():
    try:
        with open(SETTINGS_PATH) as fh:
            return normalize(json.load(fh))
    except (OSError, ValueError):
        return defaults()


def save(s):
    os.makedirs(SETTINGS_DIR, exist_ok=True)
    tmp = SETTINGS_PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(s, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, SETTINGS_PATH)   # atomar: nie eine halb geschriebene Datei
