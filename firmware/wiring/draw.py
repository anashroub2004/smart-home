"""Tinkercad-style parts for the wiring pictures: scenes.py (per node) and rooms.py (per room) use them."""
import os, pathlib, shutil, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))

FONT = "DejaVu Sans, Verdana, Arial, sans-serif"
COL = {"5V": ("#e53935", "#8e1b18"), "GND": ("#37474f", "#101619"), "3V3": ("#fb8c00", "#9a4f00"),
       "SDA": ("#1e88e5", "#0b4a85"), "SCL": ("#43a047", "#1f5e22"), "SIG": ("#fdd835", "#9c8500"),
       "TX": ("#f5f5f5", "#7b8a91"), "RX": ("#8e24aa", "#4a0f5c")}


class Pic:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self.base, self.parts, self.wires, self.top = [], [], [], []

    def t(self, x, y, s, size=15, anchor="middle", fill="#263238", weight="normal", layer="parts"):
        s = s.replace("&", "&amp;").replace("<", "&lt;")
        getattr(self, layer).append(
            f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" fill="{fill}" font-weight="{weight}">{s}</text>')

    def r(self, x, y, w, h, fill, stroke="none", rx=0, sw=1.5, layer="parts", extra=""):
        getattr(self, layer).append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" {extra}/>')

    def c(self, x, y, rad, fill, stroke="none", sw=1.5, layer="parts"):
        getattr(self, layer).append(f'<circle cx="{x}" cy="{y}" r="{rad}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def raw(self, s, layer="parts"):
        getattr(self, layer).append(s)

    def wire(self, pts, role, label=None, dash=False):
        inner, outer = COL[role]
        d = "M " + " L ".join(f"{x} {y}" for x, y in pts)
        da = ' stroke-dasharray="14 10"' if dash else ""
        self.wires.append(f'<path d="{d}" fill="none" stroke="{outer}" stroke-width="9" stroke-linejoin="round" stroke-linecap="round"{da}/>')
        self.wires.append(f'<path d="{d}" fill="none" stroke="{inner}" stroke-width="5.5" stroke-linejoin="round" stroke-linecap="round"{da}/>')
        for x, y in (pts[0], pts[-1]):
            self.wires.append(f'<circle cx="{x}" cy="{y}" r="6" fill="{inner}" stroke="{outer}" stroke-width="2"/>')

    def svg(self):
        body = "".join(self.base + self.parts + self.wires + self.top)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.W}" height="{self.H}" viewBox="0 0 {self.W} {self.H}" '
                f'font-family="{FONT}"><rect width="100%" height="100%" fill="#ffffff"/>{body}</svg>')


def pinlabel(p, x, y, s, above=True):
    """Small white tag with the pin name, next to a pin."""
    w = 7.6 * len(s) + 10
    yy = y - 26 if above else y + 12
    p.r(x - w / 2, yy, w, 18, "#ffffff", "#90a4ae", rx=4, sw=1, layer="top")
    p.t(x, yy + 13.5, s, size=12, fill="#263238", weight="bold", layer="top")


def header(p, pins, x0, y, step, above_labels=True):
    """Row of male header pins; returns {name: (x, y)}."""
    out = {}
    for i, n in enumerate(pins):
        x = x0 + i * step
        p.r(x - 7, y - 7, 14, 14, "#212121", rx=2)
        p.r(x - 3, y - 3, 6, 6, "#d4af37")
        out[n] = (x, y)
        if n:
            pinlabel(p, x, y, n, above=above_labels)
    return out


# ---------------------------------------------------------------- big parts
LEFT = ["EN", "VP", "VN", "D34", "D35", "D32", "D33", "D25", "D26", "D27", "D14", "D12", "D13", "GND", "VIN"]
RIGHT = ["D23", "D22", "TX0", "RX0", "D21", "D19", "D18", "D5", "TX2 (17)", "RX2 (16)", "D4", "D2", "D15", "GND", "3V3"]
RIGHT_KEY = ["D23", "D22", "TX0", "RX0", "D21", "D19", "D18", "D5", "D17", "D16", "D4", "D2", "D15", "GNDR", "3V3"]


def esp32(p, x, y, title, used):
    """ESP32 DevKit (30 pins) sitting across two breadboards. Returns the breadboard hole next to each pin."""
    w, P = 300, 46
    y0 = y + 125
    h = 125 + 14 * P + 115
    # the two breadboards under the ESP32 (it sits across the join)
    bx0, bx1 = x - 95, x + w + 95
    p.r(bx0, y + 95, bx1 - bx0, h - 120, "#f4f1e8", "#cfc8b4", rx=8, sw=2, layer="base")
    p.r(x + w / 2 - 7, y + 95, 14, h - 120, "#e2dccb", layer="base")
    p.t(x + w / 2, y + h + 58, "ESP32 across 2 breadboards side by side", size=13, fill="#607d8b", weight="bold", layer="base")
    p.t(x + w / 2, y + h + 76, "(or: female–male wires straight onto its pins)", size=12, fill="#607d8b", layer="base")
    # board
    p.r(x, y, w, h, "#5b3b8c", "#3b2260", rx=12, sw=2)
    p.r(x + 75, y + 10, 150, 22, "#3b2260", rx=3)
    p.raw(f'<path d="M {x + 85} {y + 26} l 10 -10 l 10 10 l 10 -10 l 10 10 l 10 -10 l 10 10 l 10 -10 l 10 10 l 10 -10 l 10 10 l 10 -10 l 10 10" '
          f'fill="none" stroke="#d4af37" stroke-width="2"/>')
    p.r(x + 70, y + 34, 160, 74, "#cfd8dc", "#90a4ae", rx=4, sw=2)
    p.t(x + 150, y + 64, "ESP32-WROOM-32", size=14, fill="#455a64", weight="bold")
    p.t(x + 150, y + 86, title, size=12, fill="#455a64")
    for bxx, lab in ((x + 60, "EN"), (x + w - 60, "BOOT")):
        p.r(bxx - 14, y + h - 58, 28, 20, "#eceff1", "#90a4ae", rx=3)
        p.c(bxx, y + h - 48, 6, "#212121")
        p.t(bxx, y + h - 64, lab, size=11, fill="#d1c4e9")
    p.r(x + 118, y + h - 22, 64, 30, "#b0bec5", "#78909c", rx=4, sw=2)
    p.t(x + 150, y + h + 30, "USB (to laptop while testing)", size=13, fill="#607d8b")
    pins = {}
    for i in range(15):
        yy = y0 + i * P
        for side, names, keys in (("L", LEFT, LEFT), ("R", RIGHT, RIGHT_KEY)):
            px = x + 14 if side == "L" else x + w - 14
            hx = x - 38 if side == "L" else x + w + 38
            # breadboard row: the pin and the holes beside it are connected
            for k in (1, 2, 3):
                hh = x - 16 - 22 * (k - 1) - 22 if side == "L" else x + w + 16 + 22 * (k - 1) + 22
                p.r(hh - 3, yy - 3, 6, 6, "#a8a290", layer="base")
            p.raw(f'<line x1="{px}" y1="{yy}" x2="{hx}" y2="{yy}" stroke="#d6cfbb" stroke-width="10" stroke-linecap="round"/>', "base")
            p.r(px - 8, yy - 8, 16, 16, "#212121", rx=2)
            p.c(px, yy, 4, "#d4af37")
            key = keys[i] if side == "R" else (names[i] if names[i] != "GND" else "GNDL")
            pins[key] = (hx, yy)
            on = key in used
            lab = names[i]
            if side == "L":
                p.t(x + 34, yy + 5, lab, size=15, anchor="start", fill="#ffd54f" if on else "#d1c4e9", weight="bold" if on else "normal")
            else:
                p.t(x + w - 34, yy + 5, lab, size=15, anchor="end", fill="#ffd54f" if on else "#d1c4e9", weight="bold" if on else "normal")
    return pins


def breadboard(p, x, y, w, label="BREADBOARD of this node (sits in the hub, next to the ESP32)", right=False):
    """Breadboard with two rail pairs (rail names on the left, or on the right). Returns rail y positions."""
    h = 300
    a, b = (x + 20, x + w - 110) if right else (x + 110, x + w - 20)
    p.r(x, y, w, h, "#f4f1e8", "#cfc8b4", rx=10, sw=2, layer="base")
    rails = {"3V3": y + 28, "GNDT": y + 58, "5V": y + 242, "GNDB": y + 272}
    for key, yy in rails.items():
        plus = key in ("3V3", "5V")
        col = "#e53935" if plus else "#1e88e5"
        ly = yy - 14 if plus else yy + 14
        p.raw(f'<line x1="{a}" y1="{ly}" x2="{b}" y2="{ly}" stroke="{col}" stroke-width="2.5"/>', "base")
        for hx in range(int(a + 10), int(b), 22):
            p.r(hx - 3, yy - 3, 6, 6, "#a8a290", layer="base")
        name = {"3V3": "+ 3.3V", "GNDT": "−  GND", "5V": "+ 5V", "GNDB": "−  GND"}[key]
        if right:
            p.t(x + w - 14, yy + 6, name, size=17, anchor="end", fill=col, weight="bold", layer="base")
        else:
            p.t(x + 14, yy + 6, name, size=17, anchor="start", fill=col, weight="bold", layer="base")
    for row in range(5):
        for half in (0, 1):
            yy = y + 92 + row * 16 + half * 98
            for hx in range(int(a + 10), int(b), 22):
                p.r(hx - 3, yy - 3, 6, 6, "#c9c2ad", layer="base")
    p.t(x + w / 2, y + h + 26, label, size=15, fill="#607d8b", weight="bold", layer="base")
    return rails


def psu(p, x, y, line1="Power supply", line2="5V  3A or more", fill="#263238"):
    p.r(x, y, 190, 95, fill, "#000", rx=8, sw=2)
    p.t(x + 95, y + 36, line1, size=15, fill="#fff", weight="bold")
    p.t(x + 95, y + 58, line2, size=13 if len(line2) > 14 else 15, fill="#ffd54f", weight="bold")
    p.r(x + 30, y + 95, 40, 16, "#e53935", rx=3)
    p.r(x + 120, y + 95, 40, 16, "#212121", rx=3)
    p.t(x + 50, y + 132, "+", size=18, fill="#e53935", weight="bold")
    p.t(x + 140, y + 132, "−", size=18, fill="#212121", weight="bold")
    return {"+": (x + 50, y + 111), "-": (x + 140, y + 111)}


# ---------------------------------------------------------------- small parts
def title(p, x, y, s, sub=None):
    p.t(x, y, s, size=16, weight="bold", fill="#1a237e")
    if sub:
        p.t(x, y + 19, sub, size=13, fill="#546e7a")


def radar(p, x, y, name, cable):
    title(p, x + 100, y - 40, name, cable)
    p.r(x, y, 200, 95, "#1c3f73", "#0d2547", rx=6, sw=2)
    for i in range(4):
        p.r(x + 18 + i * 44, y + 14, 30, 30, "#d4af37", rx=2)
    p.t(x + 100, y + 68, "LD2410C", size=14, fill="#fff", weight="bold")
    return header(p, ["VCC", "GND", "TX", "RX", "OUT"], x + 28, y + 108, 36, above_labels=False)


def dht11(p, x, y, cable):
    title(p, x + 60, y - 40, "DHT11", cable)
    p.r(x + 12, y, 96, 78, "#4fc3f7", "#0288d1", rx=6, sw=2)
    for i in range(5):
        p.raw(f'<line x1="{x + 22}" y1="{y + 12 + i * 13}" x2="{x + 98}" y2="{y + 12 + i * 13}" stroke="#0277bd" stroke-width="3"/>')
    p.r(x, y + 78, 120, 34, "#1565c0", "#0d47a1", rx=4, sw=2)
    return header(p, ["+", "OUT", "−"], x + 28, y + 125, 32, above_labels=False)


def lightsensor(p, x, y, name, addr, pins, cable):
    w = 46 + 42 * (len(pins) - 1)
    title(p, x + w / 2, y - 40, f"{name} light sensor", cable)
    p.r(x, y, w, 80, "#1e5fa8", "#0d3d73", rx=6, sw=2)
    p.r(x + w / 2 - 16, y + 14, 32, 22, "#111", rx=2)
    p.t(x + w / 2, y + 62, f"address {addr}", size=13, fill="#fff")
    return header(p, pins, x + 23, y + 93, 42, above_labels=False)


def ldr(p, x, y, cable, name="MH LDR light sensor"):
    """MH Sensor Series photoresistor module (LDR + LM393): AO is the analog output, DO is not used."""
    title(p, x + 72, y - 40, name, cable)
    p.r(x, y, 144, 80, "#b3261e", "#7f1712", rx=6, sw=2)
    p.c(x + 34, y + 26, 15, "#f3e3b3", "#a1887f")
    p.raw(f'<path d="M {x + 24} {y + 20} h 20 M {x + 44} {y + 26} h -20 M {x + 24} {y + 32} h 20" stroke="#c62828" stroke-width="2.5" fill="none"/>')
    p.r(x + 66, y + 14, 24, 24, "#1e88e5", "#0d47a1", rx=3)
    p.c(x + 78, y + 26, 7, "#ffffff")
    p.r(x + 104, y + 16, 24, 20, "#111", rx=2)
    p.t(x + 72, y + 64, "analog · no address", size=12, fill="#fff")
    return header(p, ["VCC", "GND", "DO", "AO"], x + 18, y + 93, 36, above_labels=False)


def fc51(p, x, y, cable, name="FC-51 (bathroom door)"):
    title(p, x + 55, y - 40, name, cable)
    p.r(x, y, 110, 120, "#1565c0", "#0d47a1", rx=6, sw=2)
    p.c(x + 30, y + 22, 12, "#eceff1", "#90a4ae")
    p.c(x + 80, y + 22, 12, "#212121", "#000")
    p.r(x + 40, y + 50, 30, 30, "#1e88e5", "#0d47a1", rx=4)
    p.c(x + 55, y + 65, 8, "#ffffff")
    return header(p, ["VCC", "GND", "OUT"], x + 22, y + 133, 33, above_labels=False)


INA_PINS = ("VCC", "GND", "SDA", "SCL", "ALE", "VBS", "IN−", "IN+")     # our blue module, turned so the pins are on top


def ina226(p, x, y, addr, what, note=None, down=False):
    """down: the module as you read it, pins at the bottom (IN+ on the left); else turned, pins on top."""
    w = 320
    if down:
        p.t(x + w / 2, y - 34, what, size=16, fill="#1a237e", weight="bold", layer="top")
        p.t(x + w / 2, y - 14, note or "", size=13, fill="#b71c1c", weight="bold", layer="top")
        p.r(x, y, w, 110, "#1e5fa8", "#0d3d73", rx=6, sw=2)
        p.r(x + 22, y + 14, 60, 22, "#212121", rx=2)
        p.t(x + 52, y + 30, "R100", size=12, fill="#fff")
        p.t(x + 200, y + 31, f"INA226  {addr}", size=16, fill="#fff", weight="bold")
        return header(p, INA_PINS[::-1], x + 26, y + 94, 38)
    p.r(x, y, w, 110, "#1e5fa8", "#0d3d73", rx=6, sw=2)
    p.r(x + 130, y + 50, 60, 22, "#212121", rx=2)
    p.t(x + 160, y + 66, "R100", size=12, fill="#fff")
    p.t(x + 160, y + 96, f"INA226  {addr}", size=14, fill="#fff", weight="bold")
    p.t(x + w / 2, y + 128, what, size=14, fill="#1a237e", weight="bold", layer="top")
    return header(p, INA_PINS, x + 26, y + 16, 38, above_labels=False)


def servo(p, x, y, name, cable):
    """Servo body on the left, its 3-wire plug pointing down. Returns plug pins."""
    title(p, x + 85, y - 62, name, cable)
    p.r(x, y, 170, 70, "#1e63c6", "#0d3d80", rx=6, sw=2)
    p.r(x - 18, y + 20, 206, 14, "#1e63c6", "#0d3d80", rx=4, sw=2)
    p.c(x + 40, y - 6, 16, "#eceff1", "#90a4ae")
    p.r(x + 30, y - 16, 70, 12, "#fafafa", "#90a4ae", rx=6)
    p.t(x + 115, y + 55, "SG90 / FS90R", size=13, fill="#fff", weight="bold")
    cx = x + 140
    for i, col in enumerate(["#6d4c41", "#e53935", "#fb8c00"]):
        p.raw(f'<path d="M {cx - 14 + i * 14} {y + 70} L {cx - 14 + i * 14} {y + 100} L {cx - 22 + i * 22} {y + 118}" '
              f'fill="none" stroke="{col}" stroke-width="5"/>')
    p.r(cx - 36, y + 116, 72, 22, "#212121", rx=3)
    pins = {}
    for i, n in enumerate(["GND", "+5V", "SIG"]):
        px = cx - 22 + i * 22
        p.c(px, y + 127, 4, "#d4af37")
        pins[n] = (px, y + 145)
    for n, dx in (("−", -22), ("+", 0), ("S", 22)):
        p.t(cx + dx, y + 112, n, size=13, fill="#263238", weight="bold")
    p.t(cx - 30, y + 152, "GND", size=11, anchor="end", fill="#4e342e", weight="bold", layer="top")
    p.t(cx + 30, y + 152, "SIG", size=11, anchor="start", fill="#e65100", weight="bold", layer="top")
    return pins


def led(p, x, y, name, cable):
    title(p, x, y - 40, name, cable)
    p.raw(f'<path d="M {x - 20} {y + 40} L {x - 20} {y + 12} A 20 20 0 0 1 {x + 20} {y + 12} L {x + 20} {y + 40} Z" '
          f'fill="#ef5350" stroke="#b71c1c" stroke-width="2" fill-opacity="0.9"/>')
    p.r(x - 25, y + 40, 50, 8, "#e53935", "#b71c1c", rx=2)
    p.raw(f'<line x1="{x - 9}" y1="{y + 48}" x2="{x - 9}" y2="{y + 110}" stroke="#9e9e9e" stroke-width="4"/>')
    p.raw(f'<line x1="{x + 9}" y1="{y + 48}" x2="{x + 9}" y2="{y + 92}" stroke="#9e9e9e" stroke-width="4"/>')
    p.t(x - 16, y + 80, "+", size=18, anchor="end", fill="#c62828", weight="bold")
    p.t(x + 16, y + 80, "−", size=18, anchor="start", fill="#263238", weight="bold")
    p.t(x - 32, y + 108, "long", size=12, anchor="end", fill="#c62828", weight="bold", layer="top")
    return {"+": (x - 9, y + 110), "-": (x + 9, y + 92)}


def resistor(p, x, y, horiz=True):
    """Resistor body centred on (x, y) along a wire; draw after the wire so it sits on top."""
    if horiz:
        p.r(x - 30, y - 10, 60, 20, "#e8d3a3", "#a1887f", rx=9, sw=1.5, layer="top")
        for i, col in enumerate(["#c62828", "#c62828", "#6d4c41", "#d4af37"]):
            p.r(x - 18 + i * 10, y - 10, 5, 20, col, layer="top")
    else:
        p.r(x - 10, y - 30, 20, 60, "#e8d3a3", "#a1887f", rx=9, sw=1.5, layer="top")
        for i, col in enumerate(["#c62828", "#c62828", "#6d4c41", "#d4af37"]):
            p.r(x - 10, y - 18 + i * 10, 20, 5, col, layer="top")


def switch(p, x, y, name, cable):
    """KCD1-101 rocker switch, 2 legs: one leg -> GPIO, the other -> GND (either way round)."""
    title(p, x, y - 40, name, cable)
    p.raw(f'<path d="M {x - 30} {y + 14} L {x + 30} {y - 4} L {x + 30} {y + 14} Z" fill="#e53935" stroke="#b71c1c" stroke-width="2"/>')
    p.r(x - 42, y + 12, 84, 12, "#212121", "#000", rx=2, sw=1.5)
    p.r(x - 36, y + 24, 72, 46, "#263238", "#000", rx=3, sw=2)
    p.c(x, y + 32, 4, "#c62828")
    p.t(x, y + 52, "KCD1-101", size=11, fill="#cfd8dc")
    pins = {}
    for n, dx in (("A", -14), ("B", 14)):
        p.r(x + dx - 3, y + 70, 6, 20, "#cfd8dc", "#90a4ae", sw=1)
        pins[n] = (x + dx, y + 92)
    return pins


def rc522(p, x, y, cable, name="RFID-RC522 card reader"):
    """Turned so its pin names read the right way up: pins at the bottom, SDA on the left."""
    title(p, x + 170, y - 34, name, cable)
    p.r(x, y, 340, 144, "#1a3f9c", "#0d2560", rx=8, sw=2)
    for i in range(3):
        p.r(x + 24 + i * 7, y + 10 + i * 7, 292 - i * 14, 74 - i * 14, "none", "#5c7fd6", rx=10, sw=2)
    p.t(x + 170, y + 53, "RFID-RC522", size=16, fill="#fff", weight="bold")
    p.r(x + 153, y + 90, 30, 22, "#111", rx=2)
    p.r(x + 24, y + 92, 44, 18, "#cfd8dc", "#90a4ae", rx=9)
    return header(p, ["SDA", "SCK", "MOSI", "MISO", "IRQ", "GND", "RST", "3.3V"], x + 23, y + 128, 42, above_labels=False)


def pushbutton(p, x, y, name, cable):
    """Push button (closes only while pressed): two legs that are NOT joined, on opposite corners."""
    title(p, x, y - 40, name, cable)
    p.r(x - 32, y, 64, 60, "#37474f", "#000", rx=5, sw=2)
    p.c(x, y + 30, 19, "#e53935", "#8e1b18", sw=2)
    pins = {}
    for n, dx in (("A", -22), ("B", 22)):
        p.r(x + dx - 3, y + 60, 6, 24, "#cfd8dc", "#90a4ae", sw=1)
        pins[n] = (x + dx, y + 86)
    return pins


def capacitor(p, x, y):
    p.r(x - 18, y, 36, 56, "#1e3a8a", "#0b1f52", rx=8, sw=2)
    p.r(x + 6, y, 10, 56, "#cfd8dc")
    p.t(x - 26, y + 24, "+", size=16, anchor="end", fill="#c62828", weight="bold")
    p.t(x + 26, y + 24, "−", size=16, anchor="start", fill="#263238", weight="bold")
    p.raw(f'<line x1="{x - 8}" y1="{y + 56}" x2="{x - 8}" y2="{y + 80}" stroke="#9e9e9e" stroke-width="4"/>')
    p.raw(f'<line x1="{x + 8}" y1="{y + 56}" x2="{x + 8}" y2="{y + 80}" stroke="#9e9e9e" stroke-width="4"/>')
    p.t(x, y - 10, "470–1000µF", size=12, fill="#263238", weight="bold")
    return {"+": (x - 8, y + 80), "-": (x + 8, y + 80)}


def legend(p, x, y, notes, w=520):
    p.r(x, y, w, 40 + 26 * 8 + 26 * len(notes), "#fafafa", "#cfd8dc", rx=10, sw=1.5, layer="base")
    p.t(x + 20, y + 30, "Wire colours", size=16, anchor="start", weight="bold", layer="base")
    rows = [("5V", "5V power"), ("GND", "GND (ground)"), ("3V3", "3.3V power"), ("SDA", "I2C SDA"),
            ("SCL", "I2C SCL"), ("SIG", "signal (DATA / OUT / SIG)"), ("TX", "TX of the part"), ("RX", "RX of the part")]
    for i, (k, s) in enumerate(rows):
        yy = y + 58 + i * 26
        p.wire([(x + 24, yy), (x + 84, yy)], k)
        p.t(x + 100, yy + 5, s, size=14, anchor="start")
    for i, s in enumerate(notes):
        p.t(x + 20, y + 58 + 8 * 26 + i * 26, s, size=14, anchor="start", fill="#b71c1c" if s.startswith("!") else "#263238",
            weight="bold" if s.startswith("!") else "normal")


def common_power(p, esp, rails, ps, gnd_x, x33, xg):
    """PSU -> 5V/GND rails, ESP32 3V3/GND -> top rails, GND jumper between the two GND rails."""
    if ps:
        p.wire([ps["+"], (ps["+"][0], rails["5V"])], "5V")
        p.wire([ps["-"], (ps["-"][0], rails["GNDB"])], "GND")
    e3 = esp["3V3"]
    p.wire([e3, (x33, e3[1]), (x33, rails["3V3"])], "3V3")
    eg = esp["GNDR"]
    p.wire([eg, (xg, eg[1]), (xg, rails["GNDT"])], "GND")
    p.wire([(gnd_x, rails["GNDT"]), (gnd_x, rails["GNDB"])], "GND")


def browser():
    """Chrome or Edge, for machines without rsvg-convert (Windows)."""
    roots = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
    for exe in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
        for r in roots:
            if r and os.path.exists(os.path.join(r, exe)):
                return os.path.join(r, exe)
    return shutil.which("google-chrome") or shutil.which("chromium")


def save(p, name):
    svg, png = pathlib.Path(HERE, f"{name}.svg"), pathlib.Path(HERE, f"{name}.png")
    svg.write_text(p.svg(), encoding="utf-8")
    try:
        if shutil.which("rsvg-convert"):
            subprocess.run(["rsvg-convert", "-w", str(p.W), "-o", str(png), str(svg)], check=True)
        else:
            exe = browser()
            if not exe:
                raise SystemExit("needs rsvg-convert, Chrome or Edge")
            png.unlink(missing_ok=True)
            subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                            f"--window-size={p.W},{p.H}", f"--screenshot={png}", svg.as_uri()],
                           check=True, capture_output=True)
            if not png.exists():
                raise SystemExit(f"{name}: the browser wrote no picture")
    finally:
        svg.unlink()
    print("wrote", name)
