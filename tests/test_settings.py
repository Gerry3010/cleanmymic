"""Tests der Einstellungs-Persistenz."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cmm import settings, spec  # noqa: E402


class Defaults(unittest.TestCase):
    def test_monitor_mode_is_the_default(self):
        self.assertEqual(settings.defaults()["mode"], spec.MODE_MONITOR)

    def test_every_effect_has_all_its_parameters(self):
        stored = {e["key"]: e for e in settings.defaults()["effects"]}
        for eff in spec.EFFECTS:
            with self.subTest(effect=eff["key"]):
                names = {p[0] for p in eff["params"]}
                self.assertEqual(set(stored[eff["key"]]["values"]), names)

    def test_defaults_produce_a_valid_config(self):
        from cmm import config
        self.assertIn("monitor.mode = true", config.build_conf(settings.defaults()))


class Normalise(unittest.TestCase):
    def test_survives_garbage(self):
        for junk in (None, "text", 42, [], {"mode": "unsinn"}):
            with self.subTest(junk=junk):
                self.assertEqual(settings.normalize(junk)["mode"], spec.MODE_MONITOR)

    def test_clamps_gain(self):
        self.assertEqual(settings.normalize({"gain": 10 ** 6})["gain"], 200)
        self.assertEqual(settings.normalize({"gain": -50})["gain"], 0)

    def test_clamps_effect_values_to_spec_range(self):
        got = settings.normalize({"effects": [{"key": "hp", "values": {"Freq": 1e9}}]})
        self.assertEqual(got["effects"][0]["values"]["Freq"], 400)

    def test_ignores_unknown_effect_keys(self):
        got = settings.normalize({"effects": [{"key": "gibtsnicht", "enabled": True}]})
        self.assertFalse(any(e["enabled"] for e in got["effects"]))

    def test_keeps_valid_values(self):
        got = settings.normalize({
            "mode": spec.MODE_TWOMIC, "primary_mic": "mic0", "gain": 150,
            "aec": {"webrtc.gain_control": True},
            "effects": [{"key": "mid", "enabled": True, "values": {"Gain": 6}}],
        })
        self.assertEqual(got["mode"], spec.MODE_TWOMIC)
        self.assertEqual(got["primary_mic"], "mic0")
        self.assertEqual(got["gain"], 150)
        self.assertTrue(got["aec"]["webrtc.gain_control"])
        mid = next(e for e in got["effects"] if e["key"] == "mid")
        self.assertTrue(mid["enabled"])
        self.assertEqual(mid["values"]["Gain"], 6)


class Toggles(unittest.TestCase):
    def test_boolean_toggles_round_trip(self):
        got = settings.normalize({"auto_move": True, "tray": True,
                                  "set_default_source": False})
        self.assertTrue(got["auto_move"])
        self.assertTrue(got["tray"])
        self.assertFalse(got["set_default_source"])

    def test_non_boolean_toggles_fall_back_to_defaults(self):
        got = settings.normalize({"auto_move": "ja", "tray": 1})
        self.assertFalse(got["auto_move"])
        self.assertFalse(got["tray"])


class ProbeLength(unittest.TestCase):
    def test_default(self):
        self.assertEqual(settings.defaults()["probe_seconds"],
                         spec.PROBE_DEFAULT_SECONDS)

    def test_clamped_to_the_offered_range(self):
        self.assertEqual(settings.normalize({"probe_seconds": 600})["probe_seconds"],
                         spec.PROBE_MAX_SECONDS)
        self.assertEqual(settings.normalize({"probe_seconds": 0})["probe_seconds"],
                         spec.PROBE_MIN_SECONDS)

    def test_keeps_a_valid_value_as_whole_seconds(self):
        self.assertEqual(settings.normalize({"probe_seconds": 8.0})["probe_seconds"], 8)

    def test_ignores_junk(self):
        """`True` ist in Python eine Zahl — als Länge aber Unsinn."""
        for junk in ("10", True, None):
            with self.subTest(junk=junk):
                self.assertEqual(
                    settings.normalize({"probe_seconds": junk})["probe_seconds"],
                    spec.PROBE_DEFAULT_SECONDS)


class RoundTrip(unittest.TestCase):
    def test_save_then_load_preserves_the_tuning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "settings.json")
            with mock.patch.object(settings, "SETTINGS_PATH", path), \
                 mock.patch.object(settings, "SETTINGS_DIR", tmp):
                s = settings.defaults()
                s["gain"] = 140
                s["effects"][0]["enabled"] = True
                s["effects"][0]["values"]["Freq"] = 120
                settings.save(s)
                back = settings.load()
        self.assertEqual(back["gain"], 140)
        self.assertTrue(back["effects"][0]["enabled"])
        self.assertEqual(back["effects"][0]["values"]["Freq"], 120)

    def test_missing_file_yields_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "fehlt.json")
            with mock.patch.object(settings, "SETTINGS_PATH", path):
                self.assertEqual(settings.load(), settings.defaults())

    def test_corrupt_file_yields_defaults_instead_of_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "settings.json")
            with open(path, "w") as fh:
                fh.write("{kaputt")
            with mock.patch.object(settings, "SETTINGS_PATH", path):
                self.assertEqual(settings.load()["mode"], spec.MODE_MONITOR)

    def test_save_is_atomic(self):
        """Kein halb geschriebener Zustand, wenn beim Schreiben etwas schiefgeht."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "settings.json")
            with mock.patch.object(settings, "SETTINGS_PATH", path), \
                 mock.patch.object(settings, "SETTINGS_DIR", tmp):
                settings.save(settings.defaults())
                with mock.patch("os.replace", side_effect=OSError("voll")):
                    with self.assertRaises(OSError):
                        settings.save({**settings.defaults(), "gain": 7})
                with open(path) as fh:
                    self.assertEqual(json.load(fh)["gain"], 100)


if __name__ == "__main__":
    unittest.main()
