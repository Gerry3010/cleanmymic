"""Konstanten und Beschreibungen — kennt weder GTK noch PipeWire.

Alles hier ist reine Datenbeschreibung, damit Config-Erzeugung und UI dieselbe
Quelle der Wahrheit teilen und beides ohne Audiostack testbar bleibt.
"""

APP_ID = "de.geraldhofbauer.CleanMyMic"
SERVICE = "cleanmymic.service"
AUTOMOVE_SERVICE = "cleanmymic-automove.service"

# --- Knotennamen im PipeWire-Graph -------------------------------------------
CLEAN_SOURCE = "cleanmymic_source"   # finale Quelle, die Apps auswählen
AEC_SOURCE = "cleanmymic_aec"        # Zwischenquelle, wenn Effekte aktiv sind
CAPTURE_NODE = "cleanmymic_capture"  # AEC-Aufnahmestream (Mic -> AEC)
REFIN_NODE = "cleanmymic_refin"      # AEC-Referenzstream (Monitor/Sink -> AEC)
REF_SINK = "cleanmymic_ref"          # virtuelle Sink (nur Sink-/Zwei-Mic-Modus)
NULL_SINK = "cleanmymic_null"        # stumme Senke (nur Zwei-Mic-Modus)
FX_NODE = "cleanmymic_fx"
RECORD_NODE = "cleanmymic_record"    # eigene Aufnahmen (Messung, Probe)

CLEAN_DESC = "Sauberes Mikrofon (CleanMyMic)"

# Interne Knoten: nie in Geräteliste anbieten, nie als App-Stream umschalten.
INTERNAL_NODES = frozenset({
    CLEAN_SOURCE, AEC_SOURCE, CAPTURE_NODE, REFIN_NODE,
    REF_SINK, NULL_SINK, FX_NODE, RECORD_NODE,
})

DEFAULT_LABEL = "Systemstandard"

# --- Referenzmodi -------------------------------------------------------------
MODE_MONITOR = "monitor"   # Referenz = Monitor des Ausgangs (Standard, robust)
MODE_SINK = "sink"         # Referenz = virtuelle Sink, Apps werden umgeroutet
MODE_TWOMIC = "twomic"     # Referenz = zweites Mikrofon vor dem Lautsprecher

MODES = [
    (MODE_MONITOR, "Lautsprecher mithören (empfohlen)",
     "Nichts wird umgeroutet — Apps behalten ihren Ausgang"),
    (MODE_SINK, "Apps über CleanMyMic leiten",
     "Setzt eine virtuelle Ausgabe als Standard (Altverhalten)"),
    (MODE_TWOMIC, "Mikrofon vorm Lautsprecher (experimentell)",
     "Für Sound, den der PC nicht selbst abspielt"),
]

# --- WebRTC-AEC-Schalter: (Schlüssel, Anzeigename, Default, Erklärung) --------
AEC_PARAMS = [
    ("webrtc.noise_suppression", "Rauschunterdrückung", True,
     "Dämpft gleichförmige Geräusche (Lüfter, Rauschen)"),
    ("webrtc.high_pass_filter", "Hochpassfilter", True,
     "Entfernt Trittschall und Netzbrummen"),
    ("webrtc.transient_suppression", "Transienten-Unterdrückung", True,
     "Dämpft Tastaturklicken"),
    ("webrtc.gain_control", "Auto-Verstärkung (AGC)", False,
     "Regelt deine Lautstärke automatisch nach"),
    ("webrtc.voice_detection", "Sprecherkennung", False,
     "Markiert Sprachpausen"),
]

# --- Effektkette (PipeWire-Biquads, in dieser Reihenfolge in Reihe) ----------
# key, Label, Hinweis, Biquad-Label, feste Controls, einstellbare Parameter
# (Name, Min, Max, Default, Schritt, Einheit)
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

SAMPLE_RATE = 48000

# --- Vorher/Nachher-Probe -----------------------------------------------------
PROBE_MIN_SECONDS = 3
PROBE_MAX_SECONDS = 15
PROBE_DEFAULT_SECONDS = 5
