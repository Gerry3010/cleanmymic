"""Vorher/Nachher-Probe: rohes und bereinigtes Mikrofon zum Anhören.

Beide Spuren werden gleichzeitig aufgenommen (`pwctl.record_probe`). Hier
werden sie nur noch so zugeschnitten, dass sie an derselben Stelle beginnen und
gleich lang sind. Sonst stockt der Umschalter beim Wechsel um den Versatz, und
in der Schleife liefe die längere Spur der kürzeren davon.

Kennt weder GTK noch GStreamer; NumPy ist optional.
"""

import wave

# Weiter liegen die beiden Aufnahmen praktisch nie auseinander. Ein größerer
# Versatz wäre eher ein Zufallstreffer der Korrelation als ein echter.
MAX_SHIFT_S = 0.1

# Ab dieser Ähnlichkeit gilt der gefundene Versatz als belastbar. Darunter, etwa
# bei Stille, die die Rauschunterdrückung wegfiltert, wird nur gekürzt.
MIN_MATCH = 0.5


def _read(path):
    with wave.open(path) as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError(f"{path}: erwartet 16-Bit-Mono-WAV")
        return w.getframerate(), w.readframes(w.getnframes())


def _write(path, rate, frames):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def find_shift(raw, clean, rate):
    """Versatz der bereinigten gegenüber der rohen Spur in Samples.

    Positiv heißt: die bereinigte Spur hinkt hinterher. Liefert 0, wenn sich
    kein eindeutiger Versatz finden lässt — lieber nicht verschieben als um
    einen geratenen Wert.
    """
    import numpy as np

    from .measure import find_lag

    n = min(len(raw), len(clean))
    if n < rate // 2:
        return 0
    a, b = raw[:n], clean[:n]
    shift = find_lag(a, b, int(rate * MAX_SHIFT_S))
    if shift >= 0:
        a, b = a[:n - shift], b[shift:]
    else:
        a, b = a[-shift:], b[:n + shift]
    norm = float(np.linalg.norm(a) * np.linalg.norm(b))
    if norm == 0.0 or abs(float(np.dot(a, b))) / norm < MIN_MATCH:
        return 0
    return shift


def align_pair(raw_path, clean_path):
    """Schneidet beide Aufnahmen auf gemeinsamen Anfang und gleiche Länge.

    Schreibt die Dateien an Ort und Stelle um. Liefert die Dauer in Sekunden
    und den ausgeglichenen Versatz in Millisekunden.
    """
    rate, raw = _read(raw_path)
    clean_rate, clean = _read(clean_path)
    if rate != clean_rate:
        raise ValueError("Die beiden Aufnahmen haben verschiedene Abtastraten.")
    try:
        import numpy as np
    except ImportError:
        # Ohne NumPy nur kürzen; der Versatz liegt ohnehin im Bereich weniger ms.
        shift = 0
    else:
        shift = find_shift(np.frombuffer(raw, "<i2").astype(np.float64),
                           np.frombuffer(clean, "<i2").astype(np.float64), rate)
    if shift > 0:
        clean = clean[2 * shift:]
    elif shift < 0:
        raw = raw[-2 * shift:]
    size = min(len(raw), len(clean)) // 2 * 2
    _write(raw_path, rate, raw[:size])
    _write(clean_path, rate, clean[:size])
    return {"seconds": size / 2 / rate, "shift_ms": 1000.0 * shift / rate}
