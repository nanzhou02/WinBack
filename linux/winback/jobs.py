"""Reusable, bounded jobs. All application output starts in a fresh workspace."""

import time
import xml.etree.ElementTree as ET

from . import access
from .adapter import Target, recognize
from .desktop import require, wait_for


def editor(desk, out):
    path = out / "document.txt"
    path.write_bytes(b"")
    w = desk.launch(["mousepad", "--disable-server", str(path)], path.name, needs_input=False)
    return Target(w)


def write(target, out, payload):
    path = out / "document.txt"
    require(path.read_bytes() == b"", "expected blank document")
    value = payload if payload.endswith("\n") else payload + "\n"
    target.text(value)
    require(access.read_text(target.app) == value, "document readback failed")
    wait_for(
        lambda: any(n["name"] == "Save" and n["enabled"] for n in access.snapshot(target.app)),
        "enabled save control",
    )
    target.invoke("Save")
    wait_for(lambda: path.exists() and path.read_bytes() == value.encode(), "UTF-8 file on disk")
    return dict(**target.describe(), file=path.name, bytes=path.stat().st_size, exact=True)


def calculator(desk):
    return Target(desk.launch(["mate-calc"], "Calculator", needs_input=False))


def multiply(target, out, a, b):
    displays = [n for n in access.nodes(target.app) if n.get_role() == access.Atspi.Role.EDITBAR]
    require(len(displays) == 1, "no unique calculator display")

    def read():
        return access.Atspi.Text.get_text(displays[0], 0, -1)

    result = str(a * b)
    actions = list(str(a)) + ["multiply"] + list(str(b)) + ["result"]
    prefix = ""
    for key in actions:
        prefix += "×" if key == "multiply" else key
        expect = result if key == "result" else prefix
        target.invoke(key)
        wait_for(lambda expect=expect: read() == expect, "calculator step " + key, 3)
        target.steps[-1]["readback"] = read()
        time.sleep(0.08)
    time.sleep(0.15)
    image = target.window.image(foreground=False)
    if target.window.is_active():
        # A blinking caret can touch the rightmost digit. Select the brightest original
        # frame over one blink cycle, before running OCR, without modifying any pixels.
        def brightness(frame):
            return sum(level * count for level, count in enumerate(frame.convert("L").histogram()))

        for _ in range(5):
            time.sleep(0.22)
            require(read() == result, "calculator changed during capture")
            image = max(image, target.window.image(foreground=False), key=brightness)
    image.save(out / "calculator.png")
    words = recognize(image, 6)
    verified = any(w["word"] == result and w["box"][1] < image.height * 0.35 for w in words)
    return dict(**target.describe(), expression=f"{a} × {b}", result=read(), ocr_confirmed=verified)


def folder(desk, out, name):
    parent = out / "Project"
    orders = parent / "ORDERS"
    orders.mkdir(parents=True)
    w = desk.launch(["thunar", "-w", str(parent)], "Project")
    target = Target(w, allow_input=True)
    w.image(out / "thunar-before.png")
    target.invoke("ORDERS", visual_clicks=2)
    wait_for(lambda: w.title().startswith("ORDERS - "), "entered ORDERS")
    time.sleep(0.16)
    target.key("Control_L", "Shift_L", "n")
    dialog = w.popup()
    require(dialog.title() == "Create New Folder", "unexpected dialog")
    time.sleep(0.2)
    dialog.chord("Control_L", "a")
    dialog.type_ascii(name)
    dialog.chord("Return")
    target.record("XTEST", "new_folder", dialog=dialog.w.id, name=name)
    wait_for(lambda: w.is_active() and (orders / name).is_dir(), "folder created on disk")
    require(list(orders.iterdir()) == [orders / name], "unexpected directory contents")
    time.sleep(0.42)
    w.image(out / "thunar-after.png")
    return dict(**target.describe(), created=str((orders / name).relative_to(out)))


def rectangle(desk, out, end):
    path = out / "drawing.svg"
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500" viewBox="0 0 800 500"></svg>'
    )
    w = desk.launch(["inkscape", "--with-gui", str(path)], path.name, timeout=25)
    time.sleep(0.45)
    target = Target(w, allow_input=True)
    frame = w.image(out / "inkscape-before.png")
    width, height = frame.size
    require(width >= 960 and height >= 700, "unsupported canvas layout")

    def point(fx, fy):
        return round(width * fx), round(height * fy)

    start = point(0.38, 0.42)
    finish = point(*end)
    w.move(*point(0.50, 0.50))
    target.key("r")
    time.sleep(0.35)
    target.draw(start, finish)
    wait_for(lambda: w.title().startswith("*"), "drawing changed")
    time.sleep(0.2)
    target.key("Control_L", "s")
    wait_for(lambda: not w.title().startswith("*"), "saved drawing")
    time.sleep(0.3)
    elements = ET.parse(path).findall(".//{http://www.w3.org/2000/svg}rect")
    require(len(elements) == 1, "expected one saved rectangle")
    rect = {k: float(elements[0].get(k)) for k in ("x", "y", "width", "height")}
    require(
        rect["width"] > 25
        and rect["height"] > 25
        and 0 <= rect["x"] < 800
        and 0 <= rect["y"] < 500,
        "unexpected rectangle dimensions",
    )
    w.image(out / "inkscape-after.png")
    return dict(**target.describe(), file=path.name, rect=rect)
