"""Hintergrunddienst: legt neue Aufnahmen automatisch auf die saubere Quelle.

Ohne das muss jede App ihr Eingabegerät selbst richtig eingestellt haben — und
ein Programm, das stattdessen das rohe Mikrofon greift, holt sich das Echo
zurück, ohne dass man es merkt.

Bewusst eng gefasst: umgeschaltet werden nur Streams, die an **genau dem
Mikrofon** hängen, das die AEC gerade bereinigt. Wer absichtlich ein anderes
Mikrofon gewählt hat, behält es.

Läuft als eigener User-Dienst, damit die Regel auch ohne geöffnete App gilt.
"""

import subprocess
import sys
import time

from . import pwctl
from .spec import CLEAN_SOURCE

# Schutz gegen Ping-Pong: greift eine App beharrlich wieder zum rohen Mikrofon,
# geben wir nach ein paar Versuchen auf, statt uns endlos mit ihr zu duellieren.
MAX_MOVES_PER_STREAM = 5
FORGET_AFTER_S = 300.0
DEBOUNCE_S = 0.4


class Mover:
    def __init__(self, log=print):
        self.log = log
        self._moves = {}   # Stream-Index -> [Zeitpunkte]

    def _allowed(self, index):
        now = time.monotonic()
        hits = [t for t in self._moves.get(index, []) if now - t < FORGET_AFTER_S]
        self._moves[index] = hits
        if len(hits) >= MAX_MOVES_PER_STREAM:
            return False
        hits.append(now)
        return True

    def reconcile(self):
        """Schaltet alles um, was am rohen Mikrofon der AEC hängt."""
        if not pwctl.is_active():
            return 0
        raw = pwctl.aec_input_source()
        if not raw:
            return 0
        names = pwctl._source_names_by_index()
        moved = 0
        for stream in pwctl.capture_streams():
            if names.get(stream["source"]) != raw:
                continue
            if not self._allowed(stream["index"]):
                self.log(f"übergehe {stream['label']} — greift wiederholt zum "
                         f"rohen Mikrofon")
                continue
            if pwctl.move_capture_stream(stream["index"]):
                moved += 1
                self.log(f"{stream['label']} auf die saubere Quelle umgeschaltet")
        return moved


def watch():
    """Folgt PipeWires Ereignisstrom und reagiert auf neue Aufnahmen."""
    mover = Mover(log=lambda m: print(m, flush=True))
    mover.reconcile()
    proc = subprocess.Popen(["pactl", "subscribe"], stdout=subprocess.PIPE,
                            text=True, env=pwctl._ENV)
    try:
        for line in proc.stdout:
            if "source-output" not in line:
                continue
            # Ereignisse kommen in Schüben; kurz sammeln statt je Zeile zu prüfen.
            time.sleep(DEBOUNCE_S)
            mover.reconcile()
    except KeyboardInterrupt:
        pass
    finally:
        proc.terminate()
    return 0


def main():
    if not pwctl.wait_for_source(timeout_s=30):
        print("saubere Quelle nicht erschienen — beende", flush=True)
        return 1
    return watch()


if __name__ == "__main__":
    sys.exit(main())
