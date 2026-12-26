#!/usr/bin/python3 -B
"""A real GTK test window for pagination and delayed read-only results."""

import os

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

if os.environ.get("WB_VIRTUAL") != "1":
    raise SystemExit("only run this test panel inside the private worker")
win = Gtk.Window(title="Inventory")
grid = Gtk.Grid(column_spacing=8, row_spacing=8, margin=16)
win.add(grid)
result = Gtk.Entry()
result.set_editable(False)
result.set_text("Initial")
result.get_accessible().set_name("Result")
load = Gtk.Button(label="Refresh")
noop = Gtk.Button(label="No effect")
# GtkGrid exposes children in reverse insertion order.
grid.attach(result, 0, 11, 5, 1)
grid.attach(load, 5, 11, 2, 1)
grid.attach(noop, 7, 11, 2, 1)
for i in range(90):
    grid.attach(Gtk.Label(label=f"Item {i}"), i % 9, i // 9, 1, 1)
clicks = 0


def finish():
    result.set_text(f"Loaded 17 / {clicks}")
    return GLib.SOURCE_REMOVE


def refresh(button):
    global clicks
    clicks += 1
    GLib.timeout_add(2000, finish)


load.connect("clicked", refresh)
win.connect("destroy", Gtk.main_quit)
win.show_all()
Gtk.main()
