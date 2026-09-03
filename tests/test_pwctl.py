"""Tests des Parsings und der Prozesserkennung — ohne echten Audiostack.

Genau hier wohnen die stillen Fehler: falsch geparste Ausgaben liefern kein
Krachen, sondern ein plausibel aussehendes falsches Ergebnis.
"""

import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cmm import pwctl, spec  # noqa: E402


def result(stdout="", rc=0):
    return subprocess.CompletedProcess([], rc, stdout, "")


SOURCE_OUTPUTS = """Source Output #836
\tDriver: PipeWire
\tSource: 63
\tProperties:
\t\tnode.name = "cleanmymic_capture"
\t\tmedia.name = "CleanMyMic Aufnahme"
Source Output #853
\tDriver: PipeWire
\tSource: 63
\tProperties:
\t\tapplication.name = "WEBRTC VoiceEngine"
\t\tapplication.process.binary = "Discord"
\t\tmedia.name = "recStream"
\t\tnode.name = "WEBRTC VoiceEngine"
"""

SHORT_SOURCES = (
    "63\talsa_input.yeti\tPipeWire\ts24le 1ch 48000Hz\tRUNNING\n"
    "971\tcleanmymic_source\tPipeWire\tfloat32le 1ch 48000Hz\tIDLE\n"
)


class IsActive(unittest.TestCase):
    def test_detects_the_clean_source(self):
        with mock.patch.object(pwctl, "run", return_value=result(SHORT_SOURCES)):
            self.assertTrue(pwctl.is_active())

    def test_absent_clean_source(self):
        with mock.patch.object(pwctl, "run",
                               return_value=result("63\talsa_input.yeti\tx\n")):
            self.assertFalse(pwctl.is_active())

    def test_does_not_match_on_a_similar_prefix(self):
        """Ein Teilstring-Vergleich hielte cleanmymic_aec fälschlich für die Quelle."""
        line = f"5\t{spec.AEC_SOURCE}\tPipeWire\tfloat32le\tIDLE\n"
        with mock.patch.object(pwctl, "run", return_value=result(line)):
            self.assertFalse(pwctl.is_active())


class CaptureStreams(unittest.TestCase):
    def test_lists_apps_and_hides_our_own_streams(self):
        """Würde der eigene AEC-Aufnahmestream mitgelistet und umgeschaltet,
        entstünde eine Rückkopplungsschleife."""
        with mock.patch.object(pwctl, "run", return_value=result(SOURCE_OUTPUTS)):
            streams = pwctl.capture_streams()
        self.assertEqual([s["label"] for s in streams], ["Discord"])
        self.assertEqual(streams[0]["index"], 853)
        self.assertEqual(streams[0]["source"], "63")

    def test_prefers_the_process_name_as_label(self):
        with mock.patch.object(pwctl, "run", return_value=result(SOURCE_OUTPUTS)):
            self.assertEqual(pwctl.capture_streams()[0]["label"], "Discord")


class SourceIndexMap(unittest.TestCase):
    def test_maps_indices_to_node_names(self):
        with mock.patch.object(pwctl, "run", return_value=result(SHORT_SOURCES)):
            self.assertEqual(pwctl._source_names_by_index(),
                             {"63": "alsa_input.yeti", "971": "cleanmymic_source"})


class StreamInput(unittest.TestCase):
    def test_resolves_what_the_aec_captures(self):
        def fake(cmd, **kw):
            if "source-outputs" in cmd:
                return result(SOURCE_OUTPUTS)
            return result(SHORT_SOURCES)
        with mock.patch.object(pwctl, "run", side_effect=fake):
            self.assertEqual(pwctl.aec_input_source(), "alsa_input.yeti")


class TrayDetection(unittest.TestCase):
    SCRIPT = "/home/x/cleanmymic/tray.py"

    def _running(self, listing):
        with mock.patch.object(pwctl, "run", return_value=result(listing)):
            return pwctl.tray_running(self.SCRIPT)

    def test_finds_the_running_tray(self):
        self.assertTrue(self._running(f"4711 /usr/bin/python3 {self.SCRIPT}\n"))

    def test_ignores_an_editor_holding_the_file_open(self):
        """Ein loses Muster wie "tray.py" schlüge hier fälschlich an."""
        self.assertFalse(self._running(f"4711 /usr/bin/python3 -m editor {self.SCRIPT} --edit\n"))

    def test_ignores_a_different_projects_tray(self):
        self.assertFalse(self._running("4711 /usr/bin/python3 /anderes/tray.py\n"))

    def test_ignores_itself(self):
        """Sonst hält sich der Prozess für schon laufend und startet nie."""
        own = f"{os.getpid()} /usr/bin/python3 {self.SCRIPT}\n"
        self.assertFalse(self._running(own))


if __name__ == "__main__":
    unittest.main()
