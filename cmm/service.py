"""Ein- und Ausschalten der Bereinigung — ohne GTK.

Bewusst getrennt von der Oberfläche: Fenster (GTK 4) und Statusleisten-Symbol
(GTK 3, eigener Prozess) brauchen dieselbe Logik, und AppIndicator zwingt zu
GTK 3, das sich nicht mit GTK 4 in einem Prozess verträgt. Ohne diese Trennung
gäbe es die Schaltlogik zweimal — mit der üblichen Folge, dass sie
auseinanderläuft.
"""

from . import config, pwctl
from .paths import CONF_NAME
from .spec import CLEAN_SOURCE, MODE_SINK, REF_SINK


def apply(s, automove_script):
    """Schreibt Config und Units, startet den Dienst und richtet alles ein.

    Liefert ein Dict mit `ok`, `migrated`, `default_source_set` und `log`.
    """
    result = {"migrated": pwctl.migrate_legacy(), "default_source_set": None}
    pwctl.write_conf(config.build_conf(s))
    pwctl.write_unit(config.build_unit(CONF_NAME))
    pwctl.write_automove_unit(config.build_automove_unit(automove_script))
    pwctl.enable_service()

    started = pwctl.start_service()
    result["ok"] = pwctl.wait_for_source() if started.returncode == 0 else False
    if not result["ok"]:
        result["log"] = pwctl.service_log()
        return result

    result["log"] = ""
    if s.get("mode") == MODE_SINK:
        pwctl.set_default_sink(REF_SINK)
    if s.get("set_default_source"):
        result["default_source_set"] = pwctl.set_default_source(CLEAN_SOURCE)
    pwctl.set_gain(int(s.get("gain", 100)))
    pwctl.set_automove(bool(s.get("auto_move")))
    return result


def disable(prev_sink=None, prev_source=None):
    """Hält die Bereinigung an und gibt die vorherigen Standardgeräte zurück.

    Der Auto-Umschalter wird nicht abgeschaltet: er hängt per `BindsTo` am
    Hauptdienst, stoppt also von selbst mit und soll beim nächsten Einschalten
    wieder greifen.
    """
    if prev_sink and pwctl.default_sink() == REF_SINK:
        pwctl.set_default_sink(prev_sink)
    if prev_source and pwctl.default_source() == CLEAN_SOURCE:
        pwctl.set_default_source(prev_source)
    return pwctl.stop_service().returncode == 0
