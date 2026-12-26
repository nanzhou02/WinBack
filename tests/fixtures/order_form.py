#!/usr/bin/python3
"""An offline synthetic GTK order form. Test field scoping and delayed effects."""

import os
import secrets
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

if os.environ.get("WB_VIRTUAL") != "1":
    sys.exit("Only start inside a disposable test display.")

window = Gtk.Window(title="Internal contact 555-0199")
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9, margin=16)
window.add(box)
window.connect("destroy", Gtk.main_quit)
order = "R" + str(100 + secrets.randbelow(899))
units = 20 + secrets.randbelow(30)
price = 45 + secrets.randbelow(42)


def field(name, value, editable=False):
    box.pack_start(Gtk.Label(label=name), False, True, 0)
    entry = Gtk.Entry()
    entry.get_accessible().set_name(name)
    entry.set_text(value)
    entry.set_editable(editable)
    box.pack_start(entry, False, True, 0)
    return entry


field("Order", order)
field("Phone", "555-0199")
box.pack_start(Gtk.Label(label="Hidden note 555-0199"), False, True, 0)
state = field("Status", "Pending")
details = field("Details", "")
draft = field("Draft", "", True)


def ready():
    details.set_text(f"{order} | units={units} | unit_price={price} | freight=18")
    state.set_text("Ready")
    return False


def lookup(_):
    state.set_text("Loading")
    GLib.timeout_add(650, ready)


for label, action in (("Lookup", lookup), ("Send", lambda _: state.set_text("Simulation only"))):
    button = Gtk.Button(label=label)
    button.connect("clicked", action)
    box.pack_start(button, False, True, 0)

window.show_all()
Gtk.main()
