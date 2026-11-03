"""Tests des A/B-Players — echtes GStreamer, aber `fakesink` statt Soundkarte."""

import math
import os
import struct
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from gi.repository import GLib

    from cmm import player
    HAVE_GST = all(player.Gst.ElementFactory.find(e) for e in
                   ("filesrc", "wavparse", "audiomixer", "volume", "fakesink"))
except (ImportError, ValueError):
    HAVE_GST = False

RATE = 48000
SECONDS = 0.3
SINK = "fakesink sync=true"


def write_tone(path, freq):
    n = int(RATE * SECONDS)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / RATE)))
            for i in range(n)))


def spin(seconds):
    """Lässt die GLib-Hauptschleife laufen, damit Bus-Meldungen ankommen."""
    loop = GLib.MainLoop()
    GLib.timeout_add(int(seconds * 1000), loop.quit)
    loop.run()


@unittest.skipUnless(HAVE_GST, "GStreamer mit den nötigen Elementen fehlt")
class ABPlayerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = {"raw": os.path.join(self.tmp.name, "raw.wav"),
                      "clean": os.path.join(self.tmp.name, "clean.wav")}
        write_tone(self.paths["raw"], 440)
        write_tone(self.paths["clean"], 880)
        self.errors = []
        self.p = player.ABPlayer(sink=SINK, on_error=self.errors.append)

    def tearDown(self):
        self.p.unload()
        self.tmp.cleanup()

    def _muted(self):
        return {t: self.p._pipeline.get_by_name(f"vol_{t}").get_property("mute")
                for t in player.TRACKS}

    def test_only_the_selected_track_is_audible(self):
        self.p.load(self.paths, SECONDS)
        self.assertEqual(self._muted(), {"raw": False, "clean": True})
        self.p.set_track("clean")
        self.assertEqual(self._muted(), {"raw": True, "clean": False})

    def test_track_choice_survives_a_new_probe(self):
        """Wer auf „Bereinigt“ steht, soll nach neuer Aufnahme nicht plötzlich roh hören."""
        self.p.set_track("clean")
        self.p.load(self.paths, SECONDS)
        self.assertEqual(self._muted(), {"raw": True, "clean": False})

    def test_switching_while_playing_keeps_both_tracks_running(self):
        """Der Kern des nahtlosen Umschaltens: es wird nur stummgeschaltet,
        nicht neu gestartet — die Position läuft einfach weiter."""
        self.p.load(self.paths, SECONDS)
        self.assertTrue(self.p.play())
        spin(0.15)
        before = self.p.position()
        self.p.set_track("clean")
        spin(0.05)
        self.assertTrue(self.p.playing)
        self.assertGreater(self.p.position(), before)
        self.assertEqual(self.errors, [])

    def test_plays_in_a_loop_until_stopped(self):
        self.p.load(self.paths, SECONDS)
        self.p.play()
        spin(SECONDS * 3.5)
        self.assertGreaterEqual(self.p.loops, 2)
        self.assertTrue(self.p.playing)
        self.assertLessEqual(self.p.position(), SECONDS + 0.05)
        self.p.stop()
        self.assertFalse(self.p.playing)
        self.assertEqual(self.p.position(), 0.0)

    def test_starts_at_the_requested_position(self):
        self.p.load(self.paths, SECONDS)
        self.p.play(start=0.2)
        spin(0.02)
        self.assertGreaterEqual(self.p.position(), 0.19)

    def test_missing_file_reports_an_error_instead_of_hanging(self):
        self.p.load({"raw": "/gibt/es/nicht.wav", "clean": self.paths["clean"]},
                    SECONDS)
        self.assertFalse(self.p.play())
        spin(0.1)   # die Bus-Meldung darf den Fehler nicht ein zweites Mal melden
        self.assertFalse(self.p.playing)
        self.assertEqual(len(self.errors), 1)

    def test_unload_releases_the_pipeline(self):
        self.p.load(self.paths, SECONDS)
        self.p.play()
        self.p.unload()
        self.assertFalse(self.p.loaded)
        self.assertFalse(self.p.playing)
        self.assertFalse(self.p.play())

    def test_unknown_track_is_refused(self):
        with self.assertRaises(ValueError):
            self.p.set_track("mitte")


if __name__ == "__main__":
    unittest.main()
