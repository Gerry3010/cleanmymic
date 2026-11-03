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
Source Output #870
\tDriver: PipeWire
\tSource: 63
\tProperties:
\t\tapplication.name = "parec"
\t\tapplication.process.binary = "pacat"
\t\tnode.name = "cleanmymic_record"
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

    def test_hides_our_own_recordings(self):
        """Sonst legt der Auto-Umschalter die Rohaufnahme von Messung und
        Probe auf die saubere Quelle — „roh“ wäre dann ebenfalls bereinigt."""
        with mock.patch.object(pwctl, "run", return_value=result(SOURCE_OUTPUTS)):
            labels = [s["label"] for s in pwctl.capture_streams()]
        self.assertNotIn("pacat", labels)


class Recording(unittest.TestCase):
    def _command(self):
        with mock.patch.object(pwctl.subprocess, "Popen") as popen:
            pwctl.record("alsa_input.yeti", "/tmp/x.wav")
        return popen.call_args.args[0]

    def test_marks_the_stream_as_ours(self):
        self.assertIn(f"--property=node.name={spec.RECORD_NODE}", self._command())
        self.assertIn(spec.RECORD_NODE, spec.INTERNAL_NODES)

    def test_requests_short_fragments(self):
        """Ohne Vorgabe verwirft parec beim Beenden bis zu 1,4 s Audio."""
        self.assertTrue(any(a.startswith("--latency-msec=") for a in self._command()))

    def test_probe_records_raw_and_clean_at_the_same_time(self):
        """Alle Aufnahmen müssen laufen, bevor gewartet wird — sonst
        beschreiben roh und bereinigt verschiedene Momente."""
        events = []

        def fake_record(target, path):
            events.append(("start", target))
            return mock.Mock()

        with mock.patch.object(pwctl, "record", side_effect=fake_record), \
             mock.patch.object(pwctl.time, "sleep",
                               side_effect=lambda s: events.append(("sleep", s))):
            paths = pwctl.record_probe("alsa_input.yeti", "/tmp/p", 5)
        self.assertEqual(events, [("start", "alsa_input.yeti"),
                                  ("start", spec.CLEAN_SOURCE), ("sleep", 5)])
        self.assertEqual(paths, {"raw": "/tmp/p/raw.wav", "clean": "/tmp/p/clean.wav"})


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
