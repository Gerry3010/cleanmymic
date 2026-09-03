"""Anwendungsobjekt und Einstiegspunkt."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio  # noqa: E402

from .spec import APP_ID  # noqa: E402
from .ui import CleanMyMicWindow  # noqa: E402


class CleanMyMicApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        win = self.props.active_window or CleanMyMicWindow(application=self)
        win.present()


def main():
    return CleanMyMicApp().run(None)
