# CleanMyMic

System-weite **Echo-/Lautsprecher-Bereinigung** für dein Mikrofon — mit GTK-UI zum
Feinjustieren, Verstärken und **Nachmessen**. Erzeugt eine virtuelle Quelle
**„Sauberes Mikrofon“**, die du in allen Apps (Discord, Browser, Zoom, …) als
Eingang nutzt.

CleanMyMic verarbeitet selbst **kein** Audio. Die Signalverarbeitung läuft
vollständig in PipeWires C-/C++-Modulen (`module-echo-cancel` mit WebRTC-AEC,
`module-filter-chain`); dieses Programm konfiguriert und steuert sie nur. Kein
Sample läuft durch Python.

## Wie die Referenz gefunden wird

Eine Echobereinigung braucht ein **Referenzsignal**: das, was aus den
Lautsprechern kommt. Dafür gibt es drei Wege.

| Modus | Referenz | Kosten |
|-------|----------|--------|
| **Lautsprecher mithören** *(Standard)* | Monitor des Ausgangs | keine — nichts wird umgeroutet |
| **Apps über CleanMyMic leiten** | virtuelle Ausgabe als Standard | Apps müssen umziehen |
| **Mikrofon vorm Lautsprecher** | zweites Mikrofon | experimentell |

Der Standardmodus greift den Ausgang **mit** (`monitor.mode`). Der Standard-Ausgang
bleibt unangetastet, laufende Programme merken nichts, und es entsteht keine
virtuelle Sink, die man in jeder App neu auswählen müsste.

Der Zwei-Mic-Modus ist für Sound gedacht, den der PC gar nicht kennt (ein
externer Player am selben Lautsprecher). WebRTC-AEC ist auf die Wiedergabe-
Referenz ausgelegt — hier hängt das Ergebnis stark von Mikrofonposition und
Pegeln ab.

## Funktionen

- Mikrofon, Referenzmodus und zu entstörenden Ausgang wählen
- Tuning: Rauschunterdrückung, Hochpass, Transienten-Unterdrückung,
  Auto-Verstärkung (AGC), Sprecherkennung
- **Effekt-Kette** (in Reihe): Hochpass, Bass, Mitten, Höhen, Tiefpass —
  einzeln zuschaltbar, mit Frequenz-/Gain-Reglern (PipeWire-Biquads)
- **Verstärkung** bis 200 %, live
- **Laufende Apps umschalten** — ein Discord-Call wechselt auf die saubere
  Quelle, ohne dass du den Call verlässt
- **Neue Aufnahmen automatisch umschalten** — greift eine App zum rohen
  Mikrofon, bekommt sie die saubere Quelle (s. u.)
- **Symbol in der Statusleiste** — alles steuern, ohne die App zu öffnen
- **Echo messen** — beweist, ob wirklich kein Echo mehr da ist (s. u.)
- **Vorher/Nachher anhören** — kurze Probe aufnehmen und beim Abspielen
  zwischen roh und bereinigt umschalten (s. u.)
- Einstellungen bleiben erhalten; Bereinigung startet nach dem Reboot wieder

## Echo messen

Der Knopf nimmt 15 Sekunden lang **gleichzeitig** drei Signale auf: das
Lautsprechersignal, das rohe Mikrofon und die bereinigte Quelle. Verglichen wird
nicht der Pegel, sondern die **Kohärenz** zwischen Lautsprecher und Mikrofon:
was du selbst sprichst, ist mit dem Lautsprechersignal unkorreliert, das Echo
dagegen perfekt. Deshalb ist das Ergebnis auch dann gültig, wenn du währenddessen
redest — ein reiner Pegelvergleich könnte das nicht leisten.

Gelesen wird der Wert so: **0 = kein Echo**, **1 = das Mikrofon hört nur den
Lautsprecher**. Damit ein Urteil überhaupt zulässig ist, muss während der Messung
hörbar etwas laufen; sonst verweigert das Werkzeug die Aussage, statt eine
schöne Zahl zu erfinden.

## Vorher/Nachher anhören

Unter „Vorher/Nachher“ nimmst du eine kurze Probe auf, 3 bis 15 Sekunden lang
(Standard 5). Rohes und bereinigtes Mikrofon laufen dabei gleichzeitig mit, du
bekommst also denselben Moment zweimal. Am deutlichsten wird der Unterschied,
wenn du sprichst, während Musik über die Lautsprecher läuft.

Der runde Knopf spielt die Probe in Schleife ab, bis du ihn wieder drückst. Der
Umschalter „Roh | Bereinigt“ wechselt mitten im Abspielen an derselben Stelle:
Beide Spuren laufen synchron durch einen GStreamer-Mischer, und der Umschalter
stellt nur die jeweils andere stumm. Den Versatz von einigen Millisekunden
zwischen den beiden Aufnahmen gleicht CleanMyMic vorher aus.

Die bereinigte Spur enthält alles, was auch Apps bekommen, also Verstärkung,
Auto-Verstärkung und Effekte. Mit eingeschalteter Auto-Verstärkung klingt sie
deshalb oft lauter als die rohe. Die Probe liegt in einem temporären Ordner,
der beim Schließen des Fensters gelöscht wird.

## Automatisch umschalten

Ist der Schalter an, läuft ein zweiter kleiner Dienst mit, der PipeWires
Ereignisstrom folgt: startet eine App eine Aufnahme an **genau dem Mikrofon,
das gerade bereinigt wird**, bekommt sie stattdessen die saubere Quelle. Damit
ist es egal, was in Discord oder im Browser als Eingabegerät eingestellt ist.

Bewusst eng gefasst — ein absichtlich gewähltes *anderes* Mikrofon bleibt
unangetastet. Greift eine App beharrlich wieder zum rohen Mikrofon, gibt der
Dienst nach fünf Versuchen auf, statt sich endlos mit ihr zu duellieren. Die
eigenen Aufnahmen von „Echo messen“ und der Probe lässt er in Ruhe, sonst wäre
deren Rohspur ebenfalls bereinigt.

Der Dienst hängt per `PartOf`/`BindsTo` an der Bereinigung: ohne saubere Quelle
hat er nichts zu tun und läuft gar nicht erst.

## Symbol in der Statusleiste

Der Schalter „Symbol in der Statusleiste“ legt einen Autostart-Eintrag an und
startet das Symbol sofort. Es zeigt am Icon, ob die Bereinigung läuft, und
bietet im Menü: ein-/ausschalten, Standard-Eingang, automatisches Umschalten,
laufende Apps umschalten, Echo messen (Ergebnis als Benachrichtigung) und das
Einstellungsfenster.

Das Symbol läuft als **eigener Prozess**. AppIndicator verlangt ein `Gtk.Menu`,
das es in GTK 4 nicht mehr gibt, und GTK 3 und 4 lassen sich nicht gemeinsam in
einen Prozess laden. Fenster und Symbol teilen sich deshalb nur die GTK-freien
Module (`pwctl`, `service`, `settings`, `measure`) — die Schaltlogik liegt in
`cmm/service.py` und existiert dadurch trotzdem nur einmal.

Unter GNOME braucht es die Erweiterung **AppIndicator and KStatusNotifierItem
Support**; GNOME bringt von sich aus keinen Tray mit. Unter KDE, Waybar,
Polybar und Xfce funktioniert es ohne Zusatz.

## Voraussetzungen

- PipeWire (getestet mit 1.6) mit `module-echo-cancel`, `module-loopback`,
  `module-filter-chain` und WebRTC-AEC
  (`/usr/lib/spa-0.2/aec/libspa-aec-webrtc.so`)
- GTK 4 + libadwaita, PyGObject
- `pactl`, `parec` und `systemctl --user`
- Für das Statusleisten-Symbol: GTK 3, `libayatana-appindicator`,
  `notify-send` — unter GNOME zusätzlich die AppIndicator-Erweiterung.
  Unter Arch `libayatana-appindicator` ausdrücklich installieren
  (`pacman -S --asexplicit`): Kam es nur als Abhängigkeit eines anderen
  Programms, entfernt `pacman -Rs` es mit diesem zusammen.
- NumPy — für „Echo messen“ und zum Ausrichten der Probe; ohne läuft alles
  andere
- GStreamer mit `gst-plugins-base` und `gst-plugins-good` — nur zum Abspielen
  der Probe

## Start

```bash
python3 cleanmymic.py
```

Oder einmal für den eigenen Benutzer installieren. Dann steht CleanMyMic im
App-Menü und als `cleanmymic` im Terminal bereit:

```bash
./install.sh              # installieren oder aktualisieren
./install.sh --uninstall  # wieder entfernen
```

Das Skript braucht kein sudo. Es legt einen Launcher in `~/.local/bin` sowie
Menüeintrag und Icon unter `~/.local/share` an. Der Launcher zeigt auf dieses
Verzeichnis, Änderungen am Code wirken also sofort; nach dem Verschieben des
Repos `install.sh` einfach noch einmal ausführen. `rsvg-convert` (für die
Icon-Größen) und `desktop-file-validate` sind optional.

## Bedienung

1. **Mikrofon** wählen (das bei dir).
2. **Referenz** auf „Lautsprecher mithören“ lassen und den **Ausgang** wählen,
   den dein Mikrofon hört.
3. **Bereinigung aktiv** einschalten.
4. **„Als Standard-Eingang setzen“** — neue Aufnahmen nutzen dann die saubere
   Quelle. Bereits offene Programme wechseln *nicht* von selbst: dafür oben
   **„Umschalten“**.
5. Mit **„Echo messen“** prüfen, während etwas über die Lautsprecher läuft.
6. Optional Effekte zuschalten und **Anwenden**.

### In der Voice-Chat-App

Wähle dort **„Sauberes Mikrofon (CleanMyMic)“** als Eingang. Die appeigene
Echobereinigung (Discord: *Echo Cancellation*, *Noise Suppression*/Krisp) kannst
du dann abschalten — die Arbeit ist bereits getan, und zwei hintereinander
geschaltete Bereinigungen klingen oft schlechter als eine.

## Wie es unter der Haube läuft

CleanMyMic startet eine **eigene PipeWire-Instanz** als User-Dienst:

```
~/.config/pipewire/cleanmymic.conf         erzeugte Konfiguration
~/.config/systemd/user/cleanmymic.service           pipewire -c cleanmymic.conf
~/.config/systemd/user/cleanmymic-automove.service  automatisches Umschalten
~/.config/autostart/…CleanMyMicTray.desktop        Symbol in der Statusleiste
~/.config/cleanmymic/settings.json         deine Einstellungen
```

„Anwenden“ startet **nur diesen Dienst** neu. Der Audiostack läuft
ununterbrochen weiter — du kannst also mitten im Call tunen.

> Frühere Versionen legten stattdessen ein Drop-in unter
> `pipewire.conf.d/` ab, das der Haupt-Daemon lud; jede Änderung erforderte
> einen Neustart von `pipewire`, `pipewire-pulse` und `wireplumber` und riss
> jeden laufenden Stream ab. Ein vorhandenes Drop-in wird beim ersten
> „Anwenden“ automatisch entfernt.

## Tests

```bash
python3 -m unittest discover -s tests
```

Die Tests decken Config-Erzeugung, Einstellungs-Persistenz, die Messlogik und
den Zuschnitt der Probe ab und brauchen weder Audiostack noch GTK. Den
A/B-Player prüfen sie mit echtem GStreamer, aber ohne Soundkarte (`fakesink`);
fehlt GStreamer, werden diese Tests übersprungen.

## Lizenz

MIT — siehe [LICENSE](LICENSE).
