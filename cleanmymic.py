#!/usr/bin/env python3
"""CleanMyMic — system-weite Echo-/Lautsprecher-Bereinigung mit Tuning-UI.

Orchestriert PipeWires `module-echo-cancel` (WebRTC-AEC) zu einer bereinigten
Quelle „Sauberes Mikrofon“, die system-weit als Eingang dient. CleanMyMic
verarbeitet selbst kein Audio — die Signalverarbeitung läuft komplett in
PipeWires C-/C++-Modulen; dieses Programm konfiguriert und steuert sie nur.

Start:  python3 cleanmymic.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cmm.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
