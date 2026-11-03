"""Spielt die Vorher/Nachher-Probe synchron ab (GStreamer).

Beide Spuren laufen gleichzeitig durch einen Mischer, der Umschalter stellt nur
die jeweils andere stumm. So wechselt der Ton an genau derselben Stelle. Zwei
getrennte Player müssten beim Umschalten erst an die Position des anderen
springen und lägen danach trotzdem ein paar Millisekunden auseinander.

Das Abspielen erledigen GStreamers C-Elemente; Python baut nur die Pipeline und
schaltet um. Kennt kein GTK, die Bus-Meldungen kommen über die GLib-Hauptschleife.
"""

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

Gst.init(None)

TRACKS = ("raw", "clean")

_BRANCH = ("filesrc name=src_{t} ! wavparse ! audioconvert ! audioresample "
           "! volume name=vol_{t} ! mix.")


class ABPlayer:
    """Zwei gleich lange WAVs, synchron, in Schleife, eine davon hörbar."""

    def __init__(self, sink="pulsesink client-name=CleanMyMic", on_error=None):
        self._sink = sink
        self._on_error = on_error
        self._pipeline = None
        self.track = TRACKS[0]
        self.playing = False
        self.duration = 0.0
        self.loops = 0

    @property
    def loaded(self):
        return self._pipeline is not None

    def load(self, paths, duration):
        """Lädt die Spuren `paths` = {"raw": …, "clean": …}, ohne abzuspielen."""
        self.unload()
        desc = " ".join(
            [f"audiomixer name=mix ! audioconvert ! audioresample ! {self._sink}"]
            + [_BRANCH.format(t=t) for t in TRACKS])
        pipeline = Gst.parse_launch(desc)
        for t in TRACKS:
            pipeline.get_by_name(f"src_{t}").set_property("location", paths[t])
        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._on_message)
        self._pipeline = pipeline
        self.duration = duration
        self.set_track(self.track)

    def unload(self):
        if self._pipeline is None:
            return
        self.stop()
        self._pipeline.get_bus().remove_signal_watch()
        self._pipeline = None
        self.duration = 0.0

    def set_track(self, track):
        if track not in TRACKS:
            raise ValueError(f"unbekannte Spur: {track}")
        self.track = track
        if self._pipeline is not None:
            for t in TRACKS:
                vol = self._pipeline.get_by_name(f"vol_{t}")
                vol.set_property("mute", t != track)

    def play(self, start=0.0):
        """Startet ab `start` Sekunden; liefert False, wenn das nicht ging."""
        if self._pipeline is None:
            return False
        self._pipeline.set_state(Gst.State.PAUSED)
        ret, _state, _pending = self._pipeline.get_state(2 * Gst.SECOND)
        if ret == Gst.StateChangeReturn.FAILURE:
            self._fail("Die Wiedergabe ließ sich nicht starten.")
            return False
        self.loops = 0
        self._seek(start)
        self._pipeline.set_state(Gst.State.PLAYING)
        self.playing = True
        return True

    def stop(self):
        if self._pipeline is not None:
            self._pipeline.set_state(Gst.State.NULL)
        self.playing = False

    def position(self):
        if self._pipeline is None or not self.playing:
            return 0.0
        ok, pos = self._pipeline.query_position(Gst.Format.TIME)
        return pos / Gst.SECOND if ok and pos >= 0 else 0.0

    def seek(self, seconds):
        if self.playing:
            self._seek(seconds)

    def _seek(self, seconds):
        seconds = max(0.0, min(seconds, self.duration))
        self._pipeline.seek_simple(Gst.Format.TIME,
                                   Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                                   int(seconds * Gst.SECOND))

    def _fail(self, message):
        self.stop()
        if self._on_error:
            self._on_error(message)

    def _on_message(self, _bus, msg):
        if msg.type == Gst.MessageType.EOS:
            # Segment-Seeks wären lückenlos, aber `audiomixer` verträgt sie
            # nicht: die Meldungen vervielfachen sich und die Position läuft
            # einfach weiter. Der Sprung an den Anfang kostet eine kaum hörbare
            # Pause und ist verlässlich.
            if self.playing:
                self.loops += 1
                self._seek(0.0)
        elif msg.type == Gst.MessageType.ERROR:
            err, _debug = msg.parse_error()
            self._fail(err.message)
