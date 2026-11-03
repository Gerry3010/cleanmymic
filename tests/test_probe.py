"""Tests des Zuschnitts der Vorher/Nachher-Probe mit synthetischen WAVs."""

import os
import sys
import tempfile
import unittest
import wave
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cmm import probe  # noqa: E402

RATE = 48000


def write_wav(path, samples, rate=RATE, channels=1):
    data = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())


def read_wav(path):
    with wave.open(path) as w:
        frames = w.readframes(w.getnframes())
    return np.frombuffer(frames, "<i2").astype(np.float64) / 32768.0


def voice(seconds=2.0, seed=0):
    return np.random.default_rng(seed).normal(0, 0.1, int(RATE * seconds))


class Align(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = os.path.join(self.tmp.name, "raw.wav")
        self.clean = os.path.join(self.tmp.name, "clean.wav")

    def tearDown(self):
        self.tmp.cleanup()

    def _pair(self, raw, clean):
        write_wav(self.raw, raw)
        write_wav(self.clean, clean)
        return probe.align_pair(self.raw, self.clean)

    def _match(self):
        a, b = read_wav(self.raw), read_wav(self.clean)
        return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))

    def test_delayed_clean_track_is_pulled_forward(self):
        """Der Normalfall: die AEC-Spur kommt ein paar Millisekunden später."""
        src = voice()
        delay = int(RATE * 0.008)
        clean = np.concatenate([np.zeros(delay), src[:-delay] * 0.6])
        info = self._pair(src, clean)
        self.assertAlmostEqual(info["shift_ms"], 8.0, delta=0.1)
        self.assertGreater(self._match(), 0.99)

    def test_delayed_raw_track_is_pulled_forward(self):
        src = voice()
        delay = int(RATE * 0.005)
        raw = np.concatenate([np.zeros(delay), src[:-delay]])
        info = self._pair(raw, src * 0.6)
        self.assertAlmostEqual(info["shift_ms"], -5.0, delta=0.1)
        self.assertGreater(self._match(), 0.99)

    def test_both_tracks_end_up_equally_long(self):
        """Sonst liefe in der Schleife die längere Spur der kürzeren davon."""
        src = voice()
        info = self._pair(src, src[:-4000] * 0.5)
        self.assertEqual(len(read_wav(self.raw)), len(read_wav(self.clean)))
        self.assertAlmostEqual(info["seconds"], (len(src) - 4000) / RATE, places=3)

    def test_unrelated_tracks_are_only_trimmed(self):
        """Ohne gemeinsamen Inhalt wäre jeder Versatz geraten."""
        info = self._pair(voice(seed=1), voice(seed=2)[:-1000])
        self.assertEqual(info["shift_ms"], 0.0)
        self.assertEqual(len(read_wav(self.raw)), len(read_wav(self.clean)))

    def test_implausibly_large_offset_is_not_applied(self):
        src = voice()
        delay = int(RATE * 0.3)
        clean = np.concatenate([np.zeros(delay), src[:-delay]])
        self.assertEqual(self._pair(src, clean)["shift_ms"], 0.0)

    def test_silence_does_not_crash_and_is_not_shifted(self):
        info = self._pair(np.zeros(RATE * 2), np.zeros(RATE * 2))
        self.assertEqual(info["shift_ms"], 0.0)
        self.assertAlmostEqual(info["seconds"], 2.0)

    def test_works_without_numpy(self):
        """NumPy ist optional: dann wird nur gekürzt, nicht verschoben."""
        src = voice()
        delay = int(RATE * 0.008)
        clean = np.concatenate([np.zeros(delay), src[:-delay]])
        write_wav(self.raw, src)
        write_wav(self.clean, clean[:-500])
        with mock.patch.dict(sys.modules, {"numpy": None}):
            info = probe.align_pair(self.raw, self.clean)
        self.assertEqual(info["shift_ms"], 0.0)
        self.assertEqual(len(read_wav(self.raw)), len(read_wav(self.clean)))

    def test_rejects_mismatched_sample_rates(self):
        write_wav(self.raw, voice(), rate=48000)
        write_wav(self.clean, voice(), rate=44100)
        with self.assertRaises(ValueError):
            probe.align_pair(self.raw, self.clean)

    def test_rejects_stereo(self):
        write_wav(self.raw, voice(), channels=2)
        write_wav(self.clean, voice())
        with self.assertRaises(ValueError):
            probe.align_pair(self.raw, self.clean)


if __name__ == "__main__":
    unittest.main()
