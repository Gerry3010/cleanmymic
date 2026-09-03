"""Misst objektiv, wieviel Lautsprechersignal noch im Mikrofon steckt.

Der Trick: was du selbst sprichst, ist mit dem Lautsprechersignal *unkorreliert*;
das Echo ist es perfekt. Die Kohärenz zwischen Referenz und Mikrofon misst daher
genau den Echoanteil — auch dann, wenn gleichzeitig gesprochen wird. Ein reiner
Pegelvergleich könnte das nicht leisten.

Reines NumPy, kein Audiostack — dadurch mit Testsignalen prüfbar.
"""

import wave

import numpy as np

SPEECH_BAND = (200.0, 4000.0)

# Unterhalb dieses Referenzpegels ist zu wenig Signal da, um Echo zuverlässig
# nachzuweisen. Ein Urteil wäre dann geraten, nicht gemessen.
MIN_REF_DBFS = -45.0


def read_wav(path):
    """Liest ein 16-Bit-Mono-WAV als float64 in [-1, 1)."""
    with wave.open(path) as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"{path}: nur 16-Bit-WAV unterstützt")
        data = w.readframes(w.getnframes())
        rate, channels = w.getframerate(), w.getnchannels()
    a = np.frombuffer(data, dtype="<i2").astype(np.float64) / 32768.0
    if channels > 1:
        a = a.reshape(-1, channels).mean(axis=1)
    return a, rate


def dbfs(x):
    if len(x) == 0:
        return -np.inf
    return 20.0 * np.log10(max(float(np.sqrt(np.mean(x ** 2))), 1e-12))


def find_lag(a, b, max_lag):
    """Versatz von `b` gegenüber `a` in Samples (FFT-Kreuzkorrelation).

    Vorzeichenkonvention: `np.roll(b, -find_lag(a, b, ...))` richtet `b` auf `a`
    aus. Die Reihenfolge der Konjugation ist dafür entscheidend — andersherum
    verdoppelt das Ausrichten den Versatz, statt ihn aufzuheben.
    """
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    cc = np.fft.irfft(np.conj(np.fft.rfft(a, n)) * np.fft.rfft(b, n), n)
    window = np.concatenate([cc[-max_lag:], cc[:max_lag + 1]])
    return int(np.argmax(np.abs(window)) - max_lag)


def coherence(x, y, rate, nfft=4096, band=SPEECH_BAND):
    """Mittlere Magnitude-Squared-Coherence im Sprachband (0 = kein Echo, 1 = nur Echo)."""
    n = min(len(x), len(y))
    if n < nfft * 2:
        return None
    hop, win = nfft // 2, np.hanning(nfft)
    pxx = pyy = pxy = 0.0
    for i in range(0, n - nfft, hop):
        fx = np.fft.rfft(x[i:i + nfft] * win)
        fy = np.fft.rfft(y[i:i + nfft] * win)
        pxx = pxx + np.abs(fx) ** 2
        pyy = pyy + np.abs(fy) ** 2
        pxy = pxy + fx * np.conj(fy)
    coh = np.abs(pxy) ** 2 / np.maximum(pxx * pyy, 1e-20)
    freqs = np.fft.rfftfreq(nfft, 1.0 / rate)
    sel = (freqs >= band[0]) & (freqs <= band[1])
    return float(np.mean(coh[sel]))


def analyse(ref, raw, clean, rate):
    """Vergleicht rohes und bereinigtes Mikrofon gegen das Lautsprechersignal.

    Liefert ein Dict mit `verdict` als Klartext-Urteil, oder `ok=False`, wenn
    während der Messung gar nichts über die Lautsprecher lief.
    """
    n = min(len(ref), len(raw), len(clean))
    ref, raw, clean = ref[:n], raw[:n], clean[:n]
    out = {
        "ok": False, "seconds": n / rate,
        "ref_dbfs": dbfs(ref), "raw_dbfs": dbfs(raw), "clean_dbfs": dbfs(clean),
    }
    if n < rate:
        out["verdict"] = "Aufnahme zu kurz."
        return out
    if out["ref_dbfs"] < MIN_REF_DBFS:
        out["verdict"] = ("Über die Lautsprecher kam zu wenig — spiel etwas "
                          "Lautes ab (Musik, Sprache) und miss erneut.")
        return out
    # Schutz vor einer Messung, die das Mikrofon mit sich selbst vergleicht:
    # zeigen Referenz- und Rohaufnahme auf denselben Knoten, ist die Kohärenz
    # zwangsläufig 1 und das Ergebnis wertlos. Das lieber melden als schön rechnen.
    if abs(out["ref_dbfs"] - out["raw_dbfs"]) < 0.01 and np.allclose(ref, raw):
        out["verdict"] = ("Referenz und Mikrofon sind dieselbe Aufnahme — "
                          "die Messung ist ungültig.")
        return out

    max_lag = rate // 2
    raw_a = np.roll(raw, -find_lag(ref, raw, max_lag))
    clean_a = np.roll(clean, -find_lag(ref, clean, max_lag))
    c_raw = coherence(ref, raw_a, rate)
    c_clean = coherence(ref, clean_a, rate)
    if c_raw is None or c_clean is None:
        out["verdict"] = "Aufnahme zu kurz."
        return out

    out.update(ok=True, coh_raw=c_raw, coh_clean=c_clean)
    out["reduction_db"] = 10.0 * np.log10(max(c_raw, 1e-9) / max(c_clean, 1e-9))

    # Pegelabstand nur auf den lautesten Referenzframes — dort ist das Echo,
    # falls vorhanden, am deutlichsten.
    frame = int(rate * 0.02)
    count = n // frame
    if count > 20:
        r = np.sqrt((ref[:count * frame].reshape(count, frame) ** 2).mean(1))
        m = np.sqrt((raw[:count * frame].reshape(count, frame) ** 2).mean(1))
        c = np.sqrt((clean[:count * frame].reshape(count, frame) ** 2).mean(1))
        sel = r > max(np.percentile(r, 75), 1e-4)
        if sel.sum() > 10:
            out["active_frames"] = int(sel.sum())
            out["raw_active_dbfs"] = 20 * np.log10(float(np.median(m[sel])) + 1e-12)
            out["clean_active_dbfs"] = 20 * np.log10(float(np.median(c[sel])) + 1e-12)

    if c_raw < 0.05:
        out["verdict"] = ("Schon das rohe Mikrofon hört den Lautsprecher kaum — "
                          "hier gibt es kein Echoproblem zu lösen.")
    elif c_clean < 0.05:
        out["verdict"] = (f"Echo entfernt: {out['reduction_db']:.0f} dB weniger "
                          f"Lautsprecheranteil.")
    elif c_clean < 0.25:
        out["verdict"] = (f"Echo deutlich reduziert ({out['reduction_db']:.0f} dB), "
                          "aber noch messbar.")
    else:
        out["verdict"] = ("Es bleibt viel Echo. Lautsprecher leiser stellen oder "
                          "den überwachten Ausgang prüfen.")
    return out


def analyse_files(ref_path, raw_path, clean_path):
    ref, rate = read_wav(ref_path)
    raw, _ = read_wav(raw_path)
    clean, _ = read_wav(clean_path)
    return analyse(ref, raw, clean, rate)
