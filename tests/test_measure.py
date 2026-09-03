"""Tests der Echo-Messung mit synthetischen Signalen."""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cmm import measure  # noqa: E402

RATE = 48000


def scene(seconds=8.0, echo_gain=0.8, delay_ms=5.0, near_level=0.05, seed=0):
    """Baut Referenz, rohes und ideal bereinigtes Mikrofonsignal."""
    rng = np.random.default_rng(seed)
    n = int(RATE * seconds)
    far = rng.normal(0, 0.2, n)
    near = rng.normal(0, near_level, n)
    raw = np.roll(far, int(RATE * delay_ms / 1000)) * echo_gain + near
    return far, raw, near


class Coherence(unittest.TestCase):
    def test_echo_is_detected_in_the_raw_mic(self):
        far, raw, _ = scene()
        self.assertGreater(measure.coherence(far, raw, RATE), 0.5)

    def test_own_voice_alone_shows_no_echo(self):
        far, _, near = scene()
        self.assertLess(measure.coherence(far, near, RATE), 0.05)

    def test_coherence_ignores_near_end_speech(self):
        """Das ist der Grund für Kohärenz statt Pegelvergleich: gleichzeitiges
        Sprechen darf das Ergebnis nicht verfälschen."""
        far, _, _ = scene()
        quiet = measure.coherence(far, scene(near_level=0.01)[1], RATE)
        loud = measure.coherence(far, scene(near_level=0.20)[1], RATE)
        self.assertGreater(quiet, 0.3)
        self.assertGreater(loud, 0.1)


class Lag(unittest.TestCase):
    def test_finds_the_echo_delay(self):
        far, raw, _ = scene(delay_ms=20.0)
        expected = int(RATE * 0.020)
        self.assertAlmostEqual(measure.find_lag(far, raw, RATE // 2),
                               expected, delta=5)


class Analyse(unittest.TestCase):
    def test_perfect_cancellation_reports_success(self):
        far, raw, near = scene()
        r = measure.analyse(far, raw, near, RATE)
        self.assertTrue(r["ok"])
        self.assertLess(r["coh_clean"], 0.05)
        self.assertGreater(r["reduction_db"], 10)
        self.assertIn("Echo entfernt", r["verdict"])

    def test_no_cancellation_is_reported_as_remaining_echo(self):
        far, raw, _ = scene()
        r = measure.analyse(far, raw, raw, RATE)
        self.assertTrue(r["ok"])
        self.assertGreater(r["coh_clean"], 0.25)
        self.assertIn("bleibt viel Echo", r["verdict"])

    def test_silent_reference_is_refused_rather_than_guessed(self):
        far, raw, near = scene()
        r = measure.analyse(far * 1e-7, raw, near, RATE)
        self.assertFalse(r["ok"])
        self.assertIn("zu wenig", r["verdict"])

    def test_quiet_reference_is_refused_rather_than_called_echo_free(self):
        """Eine fast stille Referenz belegt NICHT, dass es kein Echo gibt."""
        far, raw, near = scene()
        quiet = far * (10 ** ((measure.MIN_REF_DBFS - 5 - measure.dbfs(far)) / 20))
        r = measure.analyse(quiet, raw, near, RATE)
        self.assertFalse(r["ok"])
        self.assertNotIn("kein Echoproblem", r["verdict"])

    def test_mic_that_never_heard_the_speaker_is_reported_honestly(self):
        far, _, near = scene()
        r = measure.analyse(far, near, near, RATE)
        self.assertIn("kein Echoproblem", r["verdict"])

    def test_identical_reference_and_mic_is_refused(self):
        """Genau dieser Fehler lieferte in der Praxis still eine Traumzahl:
        zeigen beide Aufnahmen auf denselben Knoten, ist die Kohärenz 1."""
        far, _, near = scene()
        r = measure.analyse(far, far, near, RATE)
        self.assertFalse(r["ok"])
        self.assertIn("dieselbe Aufnahme", r["verdict"])

    def test_too_short_recording_is_refused(self):
        far, raw, near = scene(seconds=0.5)
        self.assertFalse(measure.analyse(far, raw, near, RATE)["ok"])

    def test_partial_cancellation_is_flagged_as_still_measurable(self):
        # Restecho deutlich unter der Nahsprache: Kohärenz ist pegelinvariant,
        # entscheidend ist das Verhältnis von Echo zu unkorreliertem Anteil.
        far, raw, _ = scene()
        partial = raw * 0.08 + scene(seed=9)[2]
        r = measure.analyse(far, raw, partial, RATE)
        self.assertTrue(r["ok"])
        self.assertIn("reduziert", r["verdict"])

    def test_reports_levels(self):
        far, raw, near = scene()
        r = measure.analyse(far, raw, near, RATE)
        self.assertLess(r["clean_dbfs"], r["raw_dbfs"])
        self.assertGreater(r["seconds"], 7)


class Dbfs(unittest.TestCase):
    def test_full_scale_sine_is_about_minus_three(self):
        t = np.arange(RATE) / RATE
        self.assertAlmostEqual(measure.dbfs(np.sin(2 * np.pi * 440 * t)),
                               -3.01, places=1)

    def test_silence_does_not_divide_by_zero(self):
        self.assertLess(measure.dbfs(np.zeros(1000)), -200)

    def test_empty_input(self):
        self.assertEqual(measure.dbfs(np.array([])), -np.inf)


if __name__ == "__main__":
    unittest.main()
