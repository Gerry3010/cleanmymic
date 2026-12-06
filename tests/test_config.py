"""Tests der Config-Erzeugung — sichern die am System verifizierten Eigenheiten ab."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cmm import config, settings, spec  # noqa: E402


def make(**over):
    s = settings.defaults()
    s["primary_mic"] = "mic0"
    s["playback_sink"] = "spk0"
    s.update(over)
    return s


class MonitorMode(unittest.TestCase):
    def test_enables_monitor_mode(self):
        self.assertIn("monitor.mode = true", config.build_conf(make()))

    def test_reference_target_sits_on_sink_props(self):
        """Der überwachte Ausgang MUSS über sink.props gewählt werden.

        In playback.props wird node.target im Monitor-Modus ignoriert; die
        Referenz folgt dann still dem Standard-Ausgang statt dem gewählten.
        """
        conf = config.build_conf(make())
        sink_block = conf.split("sink.props = {")[1].split("}")[0]
        self.assertIn('node.target = "spk0"', sink_block)
        playback_block = conf.split("playback.props = {")[1].split("}")[0]
        self.assertNotIn("node.target", playback_block)

    def test_creates_no_virtual_sink(self):
        """Ohne virtuelle Sink muss niemand umgeroutet werden."""
        conf = config.build_conf(make())
        # Exakter Name: REF_SINK ist Präfix von REFIN_NODE, das hier legitim vorkommt.
        self.assertNotIn(f'"{spec.REF_SINK}"', conf)
        self.assertNotIn("context.objects", conf)

    def test_forces_mono(self):
        """Ohne das liefert die AEC eine Stereoquelle, obwohl das Mic mono ist."""
        self.assertIn("audio.channels = 1", config.build_conf(make()))

    def test_clean_source_is_named_and_described(self):
        conf = config.build_conf(make())
        self.assertIn(f'node.name = "{spec.CLEAN_SOURCE}"', conf)
        self.assertIn(spec.CLEAN_DESC, conf)

    def test_internal_nodes_are_named_for_exclusion(self):
        """Eigene Streams brauchen feste Namen, sonst schaltet die App sie
        selbst auf die saubere Quelle um — eine Rückkopplungsschleife."""
        conf = config.build_conf(make())
        self.assertIn(f'node.name = "{spec.CAPTURE_NODE}"', conf)
        self.assertIn(f'node.name = "{spec.REFIN_NODE}"', conf)


class OtherModes(unittest.TestCase):
    def test_sink_mode_creates_virtual_sink(self):
        conf = config.build_conf(make(mode=spec.MODE_SINK))
        self.assertIn("monitor.mode = false", conf)
        self.assertIn(f'node.name = "{spec.REF_SINK}"', conf)
        self.assertIn('node.target = "spk0"', conf.split("playback.props = {")[1])

    def test_twomic_routes_playback_into_null_sink(self):
        """Sonst landet das Referenz-Mikrofon wieder auf den Lautsprechern."""
        conf = config.build_conf(make(mode=spec.MODE_TWOMIC, ref_mic="mic1"))
        self.assertIn("support.null-audio-sink", conf)
        playback = conf.split("playback.props = {")[1].split("}")[0]
        self.assertIn(f'node.target = "{spec.NULL_SINK}"', playback)
        self.assertIn("libpipewire-module-loopback", conf)
        self.assertIn('node.target = "mic1"', conf)


class Effects(unittest.TestCase):
    def _with_fx(self, *keys):
        s = make()
        for eff in s["effects"]:
            eff["enabled"] = eff["key"] in keys
        return s

    def test_without_effects_aec_is_the_clean_source(self):
        conf = config.build_conf(make())
        self.assertNotIn(spec.AEC_SOURCE, conf)
        self.assertNotIn("filter-chain", conf)

    def test_with_effects_chain_produces_the_clean_source(self):
        conf = config.build_conf(self._with_fx("hp"))
        self.assertIn(f'node.name = "{spec.AEC_SOURCE}"', conf)
        self.assertIn("libpipewire-module-filter-chain", conf)
        fx = conf.split("libpipewire-module-filter-chain")[1]
        self.assertIn(f'node.target = "{spec.AEC_SOURCE}"', fx)
        self.assertIn(f'node.name = "{spec.CLEAN_SOURCE}"', fx)

    def test_effects_are_linked_in_order(self):
        conf = config.build_conf(self._with_fx("hp", "mid", "lp"))
        self.assertIn('{ output = "hp:Out" input = "mid:In" }', conf)
        self.assertIn('{ output = "mid:Out" input = "lp:In" }', conf)

    def test_single_effect_has_no_links(self):
        conf = config.build_conf(self._with_fx("hp"))
        links = conf.split("links = [")[1].split("]")[0]
        self.assertEqual(links.strip(), "")

    def test_numbers_render_without_stray_decimals(self):
        self.assertEqual(config.fmt_num(90.0), "90")
        self.assertEqual(config.fmt_num(0.7), "0.70")


class AecSwitches(unittest.TestCase):
    def test_switches_render_as_spa_booleans(self):
        s = make()
        s["aec"]["webrtc.noise_suppression"] = True
        s["aec"]["webrtc.gain_control"] = False
        conf = config.build_conf(s)
        self.assertIn("webrtc.noise_suppression = true", conf)
        self.assertIn("webrtc.gain_control = false", conf)


class SystemDefaults(unittest.TestCase):
    def test_unset_device_falls_back_to_system_default(self):
        conf = config.build_conf(make(primary_mic=None, playback_sink=None))
        self.assertNotIn('node.target = "None"', conf)
        self.assertIn("# node.target = (Standard)", conf)


class Unit(unittest.TestCase):
    def test_unit_restarts_with_pipewire(self):
        """Ohne PartOf läuft unsere Instanz nach einem PipeWire-Neustart als Leiche."""
        unit = config.build_unit("cleanmymic.conf")
        self.assertIn("PartOf=pipewire.service", unit)
        self.assertIn("ExecStart=/usr/bin/pipewire -c cleanmymic.conf", unit)
        self.assertIn("WantedBy=default.target", unit)

    def test_unit_comes_back_when_pipewire_starts(self):
        """BindsTo stoppt uns mit PipeWire; ohne WantedBy=pipewire.service bleiben
        wir nach Ab- und schneller Neuanmeldung aus (04.12.2026)."""
        unit = config.build_unit("cleanmymic.conf")
        self.assertIn("BindsTo=pipewire.service", unit)
        install = unit.split("[Install]", 1)[1]
        wanted = install.split("WantedBy=", 1)[1].split("\n", 1)[0].split()
        self.assertIn("default.target", wanted)
        self.assertIn("pipewire.service", wanted)


class Autostart(unittest.TestCase):
    def test_desktop_entry_launches_the_tray(self):
        entry = config.build_autostart_desktop("/pfad/tray.py")
        self.assertIn("Exec=/usr/bin/python3 /pfad/tray.py", entry)
        self.assertIn("Type=Application", entry)
        self.assertIn("X-GNOME-Autostart-enabled=true", entry)


class ConfigShape(unittest.TestCase):
    def test_braces_are_balanced(self):
        for mode in (spec.MODE_MONITOR, spec.MODE_SINK, spec.MODE_TWOMIC):
            s = make(mode=mode, ref_mic="mic1")
            for eff in s["effects"]:
                eff["enabled"] = True
            conf = config.build_conf(s)
            with self.subTest(mode=mode):
                self.assertEqual(conf.count("{"), conf.count("}"))
                self.assertEqual(conf.count("["), conf.count("]"))

    def test_client_instance_has_required_base_modules(self):
        conf = config.build_conf(make())
        for module in ("protocol-native", "client-node", "adapter"):
            self.assertIn(f"libpipewire-module-{module}", conf)


if __name__ == "__main__":
    unittest.main()
