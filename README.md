# CleanMyMic

System-weite **Echo-/Lautsprecher-Bereinigung** für dein Mikrofon — mit GTK-UI zum
Feinjustieren und Verstärken. Erzeugt eine virtuelle Quelle **„Sauberes Mikrofon"**,
die du in allen Apps (Browser, Zoom, …) als Eingang nutzt.

Baut auf PipeWires `module-echo-cancel` (WebRTC-AEC) auf — CleanMyMic verarbeitet kein
Audio selbst, sondern konfiguriert und orchestriert PipeWire.

## Zwei Referenzmodi

| Modus | Referenz | wofür |
|-------|----------|-------|
| **PC-Wiedergabe** | das vom PC abgespielte Signal | Musik/Calls/Videos vom PC aus dem Mic filtern (robust) |
| **Mikrofon vorm Lautsprecher** | ein zweites Mic | extern abgespielter Sound, den der PC nicht kennt (**experimentell**) |

Im Zwei-Mic-Modus wird das Mic vorm Lautsprecher per `module-loopback` als Referenz in
die AEC-Senke gespeist; die AEC zieht diesen Anteil aus dem primären Mic. WebRTC-AEC ist
eigentlich auf die Playback-Referenz ausgelegt — der Zwei-Mic-Modus ist daher ein
Experiment, das Ergebnis hängt von Mikrofon-Position und Pegeln ab.

## Funktionen

- Primäres Mic, Referenzmodus, Referenz-Mic und Wiedergabe-Ausgang wählen
- Tuning-Schalter: Rauschunterdrückung, Hochpass, Transienten-Unterdrückung,
  Auto-Verstärkung (AGC), Sprecherkennung
- **Effekt-Kette** (in Reihe schaltbar): Hochpass, Bass, Mitten, Höhen, Tiefpass —
  jeweils einzeln zuschaltbar und mit Frequenz-/Gain-Reglern (PipeWire-Biquads)
- **Verstärkung** der sauberen Quelle bis 200 % (live)
- „Als Standard-Eingang setzen" — system-weit
- Konfiguration wird als PipeWire-Drop-in persistiert (übersteht Reboot)

## Voraussetzungen

- PipeWire mit `module-echo-cancel`, `module-loopback` und WebRTC-AEC-Backend
  (`/usr/lib/spa-0.2/aec/libspa-aec-webrtc.so`), plus `support.null-audio-sink`
- GTK 4 + libadwaita, PyGObject
- `pactl` und `systemctl --user` (User-Dienste `pipewire`, `pipewire-pulse`, `wireplumber`)

## Start

```bash
python3 cleanmymic.py
```

## Bedienung

1. **Primäres Mikrofon** (das bei dir) wählen.
2. **Referenz** wählen — PC-Wiedergabe oder, falls der Lautsprecher externen Sound
   spielt, das **Mikrofon vorm Lautsprecher**.
3. **Bereinigung aktiv** einschalten (oder **Anwenden**). Audiodienste starten kurz neu.
4. In **Effekte (Kette)** optional Hochpass/EQ/Tiefpass zuschalten und justieren —
   sie werden in Reihe nach der Echobereinigung angewendet. Danach **Anwenden**.
5. Bei Bedarf **Verstärkung** hochziehen und **Als Standard-Eingang** setzen.
6. Zum Prüfen: mit **micdrop** aus der sauberen Quelle aufnehmen, während der
   Lautsprecher läuft.

> **Hinweis:** „Anwenden" und der An/Aus-Schalter starten die User-Audiodienste neu —
> laufende Streams stocken dabei ~1 Sekunde. Lautstärke und Standard-Eingang werden
> dagegen live ohne Neustart gesetzt.

Drop-in liegt unter `~/.config/pipewire/pipewire.conf.d/cleanmymic.conf`.

## Lizenz

MIT — siehe [LICENSE](LICENSE).
