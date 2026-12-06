"""Tests des Auto-Umschalters — die Auswahllogik ohne echten Audiostack."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cmm import automove, config, spec  # noqa: E402

RAW = "alsa_input.mein_mic"
OTHER = "alsa_input.anderes_mic"


def fake(streams, sources, raw=RAW, active=True):
    """Baut die Umgebung, in der Mover.reconcile() arbeitet."""
    return [
        mock.patch.object(automove.pwctl, "is_active", return_value=active),
        mock.patch.object(automove.pwctl, "aec_input_source", return_value=raw),
        mock.patch.object(automove.pwctl, "_source_names_by_index",
                          return_value=sources),
        mock.patch.object(automove.pwctl, "capture_streams", return_value=streams),
    ]


class Selection(unittest.TestCase):
    def _run(self, streams, sources, **kw):
        moved = []
        patches = fake(streams, sources, **kw)
        with mock.patch.object(automove.pwctl, "move_capture_stream",
                               side_effect=lambda i, *a: moved.append(i) or True):
            for p in patches:
                p.start()
            try:
                automove.Mover(log=lambda *_: None).reconcile()
            finally:
                for p in patches:
                    p.stop()
        return moved

    def test_moves_a_stream_sitting_on_the_raw_mic(self):
        moved = self._run([{"index": 7, "label": "Discord", "source": "63"}],
                          {"63": RAW})
        self.assertEqual(moved, [7])

    def test_leaves_a_deliberately_chosen_other_mic_alone(self):
        """Der Kern der Regel: nur das bereinigte Mikrofon wird umgeleitet."""
        moved = self._run([{"index": 7, "label": "OBS", "source": "64"}],
                          {"64": OTHER})
        self.assertEqual(moved, [])

    def test_leaves_streams_already_on_the_clean_source(self):
        moved = self._run([{"index": 7, "label": "Discord", "source": "99"}],
                          {"99": spec.CLEAN_SOURCE})
        self.assertEqual(moved, [])

    def test_does_nothing_while_cleanup_is_off(self):
        moved = self._run([{"index": 7, "label": "Discord", "source": "63"}],
                          {"63": RAW}, active=False)
        self.assertEqual(moved, [])

    def test_does_nothing_when_the_aec_input_is_unknown(self):
        moved = self._run([{"index": 7, "label": "Discord", "source": "63"}],
                          {"63": RAW}, raw=None)
        self.assertEqual(moved, [])

    def test_moves_several_apps_at_once(self):
        moved = self._run([{"index": 7, "label": "Discord", "source": "63"},
                           {"index": 8, "label": "Firefox", "source": "63"}],
                          {"63": RAW})
        self.assertEqual(sorted(moved), [7, 8])


class PingPongGuard(unittest.TestCase):
    def test_gives_up_on_an_app_that_keeps_grabbing_the_raw_mic(self):
        """Ohne Bremse duelliert sich der Dienst endlos mit so einer App."""
        mover = automove.Mover(log=lambda *_: None)
        allowed = [mover._allowed(7) for _ in range(automove.MAX_MOVES_PER_STREAM + 3)]
        self.assertTrue(all(allowed[:automove.MAX_MOVES_PER_STREAM]))
        self.assertFalse(any(allowed[automove.MAX_MOVES_PER_STREAM:]))

    def test_the_limit_is_per_stream(self):
        mover = automove.Mover(log=lambda *_: None)
        for _ in range(automove.MAX_MOVES_PER_STREAM):
            mover._allowed(7)
        self.assertFalse(mover._allowed(7))
        self.assertTrue(mover._allowed(8))


class Unit(unittest.TestCase):
    def test_unit_follows_the_main_service(self):
        """Ohne saubere Quelle hat der Umschalter nichts zu tun."""
        unit = config.build_automove_unit("/pfad/automove.py")
        self.assertIn(f"PartOf={spec.SERVICE}", unit)
        self.assertIn(f"BindsTo={spec.SERVICE}", unit)
        self.assertIn("ExecStart=/usr/bin/python3 /pfad/automove.py", unit)
        self.assertIn("WantedBy=default.target", unit)

    def test_unit_comes_back_with_the_main_service(self):
        """Startet der Hauptdienst neu, muss der Umschalter wieder mitkommen."""
        unit = config.build_automove_unit("/pfad/automove.py")
        wanted = unit.split("WantedBy=", 1)[1].split("\n", 1)[0].split()
        self.assertIn(spec.SERVICE, wanted)


if __name__ == "__main__":
    unittest.main()
