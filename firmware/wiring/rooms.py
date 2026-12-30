"""Draws rooms/room_*.png, one picture per room: python firmware/wiring/rooms.py [door] (rsvg-convert, or Chrome / Edge).

The boards are drawn as they sit in the hub: living = USB at the bottom, bedroom = USB at the top (pins upside down).
Pins must match docs/seed.json and firmware/WIRING.md. One exception: the washer meter is the 0x44 module and the main
meter the 0x45 one, on the living board (room_node.ino inaOf() knows it; /config says washer 0x45, main meter 0x44).
The door's pins are the ones in firmware/door_node/door_node.ino."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from draw import *

BX, BW, P = 1050, 300, 46
NODES = {"living": ("LIVING ROOM", "micro-USB · ESP32 #1", False), "bedroom": ("BEDROOM", "USB-C · ESP32 #2", True),
         "door": ("FRONT DOOR", "micro-USB · ESP32 #3", False)}
TAGS = {"3V3": ("3.3V", 46), "GND": ("GND", 38), "5V": ("5V", 30), "PSU": ("ADAPTER +", 90)}
COL["PSU"] = COL["5V"]


def board(p, node, used):
    """Black ESP32 across two breadboards; returns the hole beside each pin."""
    name, sub, usb_top = NODES[node]
    left, right = (RIGHT_KEY[::-1], [n if n != "GND" else "GNDL" for n in LEFT[::-1]]) if usb_top else \
                  ([n if n != "GND" else "GNDL" for n in LEFT], RIGHT_KEY)
    y, h, y0 = 200, 828 if usb_top else 808, 325 if usb_top else 240
    p.r(BX - 70, y0 - 30, BW + 140, 704, "#f4f1e8", "#cfc8b4", rx=8, sw=2, layer="base")
    p.r(BX + BW / 2 - 32, y - 16 if usb_top else y + h - 8, 64, 26, "#b0bec5", "#78909c", rx=4, sw=2, layer="base")
    p.r(BX, y, BW, h, "#1b1b1b", "#000", rx=14, sw=2)
    p.r(BX + 112, y0 + 197, 76, 250, "#c8c0a4", "#9c9474", rx=4, sw=2)
    p.t(BX + 150, y0 + 317, "ESP32", size=15, fill="#5d5640", weight="bold")
    ty = y + 42 if usb_top else y + h - 62
    p.t(BX + 150, ty, name, size=18, fill="#ffd54f", weight="bold")
    p.t(BX + 150, ty + 24, sub, size=12, fill="#eceff1")
    shown = dict(zip(RIGHT_KEY, RIGHT)) | {"GNDL": "GND"}
    pins = {}
    for i in range(15):
        yy = y0 + i * P
        for key, px, hx, tx, anchor in ((left[i], BX + 14, BX - 40, BX + 32, "start"),
                                        (right[i], BX + BW - 14, BX + BW + 40, BX + BW - 32, "end")):
            p.raw(f'<line x1="{px}" y1="{yy}" x2="{hx}" y2="{yy}" stroke="#d6cfbb" stroke-width="10" stroke-linecap="round"/>', "base")
            p.r(px - 8, yy - 8, 16, 16, "#212121", "#616161", rx=2)
            p.c(px, yy, 4, "#d4af37")
            on = key in used
            fill = {"VIN": "#ff6e5e", "3V3": "#ffa726"}.get(key, "#ffd54f" if on else "#9e9e9e")
            p.t(tx, yy + 5, shown.get(key, key), size=15, anchor=anchor, fill=fill,
                weight="bold" if on or key in ("VIN", "3V3") else "normal")
            pins[key] = (hx, yy)
    return pins


def tag(p, pin, kind, side="down", d=44):
    """Short stub from a pin to a coloured tag (3.3V / GND / 5V rail)."""
    x, y = pin
    text, w = TAGS[kind]
    if side == "down":
        end, pts = (x, y + d), [(x, y), (x, y + d - 8)]
    else:
        end = (x + (-1 if side == "left" else 1) * (w / 2 + 24), y + d)
        pts = [(x, y), (x, y + d), end]
    p.wire(pts, kind)
    pill(p, *end, kind)


def pill(p, x, y, kind):
    text, w = TAGS[kind]
    p.r(x - w / 2, y - 9, w, 18, COL[kind][0], COL[kind][1], rx=9, layer="top")
    p.t(x, y + 5, text, size=12.5, fill="#fff", weight="bold", layer="top")


def meter(p, x, y, addr, name, note, main=False):
    """main: the main meter, fed by the 5V adapter; its IN− is the 5V of the whole house."""
    title(p, x + 160, y - 14, name)
    p.r(x, y, 320, 120, "#1e5fa8", "#0d3d73", rx=6, sw=2)
    p.r(x + 22, y + 12, 60, 22, "#212121", rx=2)
    p.t(x + 52, y + 28, "R100", size=12, fill="#fff")
    p.t(x + 208, y + 28, f"INA226 {addr}", size=16, fill="#fff", weight="bold")
    p.t(x + 160, y + 50, "VBS joined to IN− (jumper)", size=12, fill="#e3f2fd")
    p.t(x + 160, y + 67, note, size=12, fill="#ffe082", weight="bold")
    pins = header(p, ["IN+", "IN−", "VBS", "ALE", "SCL", "SDA", "GND", "VCC"], x + 34, y + 103, 36)
    p.wire([pins["IN−"], pins["VBS"]], "5V")
    tag(p, pins["IN+"], "PSU" if main else "5V", d=70 if main else 32)
    if main:
        tag(p, pins["IN−"], "5V", d=32)
    tag(p, pins["GND"], "GND", d=32)
    tag(p, pins["VCC"], "3V3", d=58)
    return pins


def servo_meter(p, esp, pin, sx, sy, name, cable, mx, my, addr, mname, note):
    sv = servo(p, sx, sy, name, cable)
    p.wire([sv["SIG"], (sv["SIG"][0], esp[pin][1]), esp[pin]], "SIG")
    tag(p, sv["GND"], "GND", "left", 34)
    m = meter(p, mx, my, addr, mname, note)
    x, top = sv["+5V"][0], my - 42
    p.wire([sv["+5V"], (x, top), (mx - 30, top), (mx - 30, my + 160), (m["IN−"][0], my + 160), m["IN−"]], "5V")
    return m


def i2c(p, esp, m, side, bottom):
    for role, pin, dx, dy in (("SCL", "D22", 45, 0), ("SDA", "D21", 65, 20)):
        x = esp[pin][0] + side * (dx if side < 0 else 110 - dx)
        yy = bottom + (dy if side < 0 else 20 - dy)
        p.wire([esp[pin], (x, esp[pin][1]), (x, yy), (m[role][0], yy), m[role]], role)


def lamp(p, esp, pin, x, y, name, cable):
    ld = led(p, x, y, name, cable)
    p.wire([ld["+"], (ld["+"][0], esp[pin][1]), esp[pin]], "SIG")
    ry = (ld["+"][1] + esp[pin][1]) / 2
    resistor(p, ld["+"][0], ry, horiz=False)
    p.t(ld["+"][0] - 18, ry + 5, "220Ω–1kΩ", size=12, anchor="end", fill="#5d4037", weight="bold", layer="top")
    tag(p, ld["-"], "GND", "right", 10)


def toggle(p, esp, pin, x, y, name, cable, near):
    """near: the leg closer to the ESP32 goes to the GPIO ("A" = left leg, "B" = right leg)."""
    sw = switch(p, x, y, name, cable)
    p.wire([sw[near], (sw[near][0], esp[pin][1]), esp[pin]], "SIG")
    tag(p, sw["B" if near == "A" else "A"], "GND", d=32)


def motion(p, esp, pin, x, y, name, cable):
    fc = fc51(p, x, y, cable, name)
    p.wire([fc["OUT"], (fc["OUT"][0], esp[pin][1]), esp[pin]], "SIG")
    tag(p, fc["VCC"], "3V3", "left", 44)
    tag(p, fc["GND"], "GND", d=66)


def climate(p, esp, x, y, cable):
    dh = dht11(p, x, y, cable)
    p.wire([dh["OUT"], (dh["OUT"][0], esp["D4"][1]), esp["D4"]], "SIG")
    tag(p, dh["+"], "3V3", "left", 40)
    tag(p, dh["−"], "GND", "right", 40)


def presence(p, esp, x, y, name, cable):
    rd = radar(p, x, y, name, cable)
    p.wire([rd["TX"], (rd["TX"][0], esp["D16"][1]), esp["D16"]], "TX")
    p.wire([rd["RX"], (rd["RX"][0], esp["D17"][1]), esp["D17"]], "RX")
    tag(p, rd["VCC"], "5V", d=50)
    tag(p, rd["GND"], "GND", d=50)


def meaning(p, x, y, w, half, notes):
    p.r(x, y, w, 150 + 26 * len(notes), "#fafafa", "#cfd8dc", rx=10, sw=1.5, layer="base")
    p.t(x + 20, y + 32, "What the tags mean", size=16, anchor="start", weight="bold", layer="base")
    for i, (k, s) in enumerate((("3V3", f"= left + line, {half}"), ("GND", "= left − line (any hole)"),
                                ("5V", "= free hole in THIS board's VIN row"))):
        pill(p, x + 20 + TAGS[k][1] / 2, y + 58 + i * 30, k)
        p.t(x + 80, y + 63 + i * 30, s, size=14, anchor="start")
    for i, s in enumerate(notes):
        red = s.startswith("!")
        p.t(x + 20, y + 154 + i * 26, s, size=14, anchor="start", fill="#b71c1c" if red else "#263238",
            weight="bold" if red else "normal")


def connections(p, y, columns):
    p.t(40, y, "Every connection in this picture", size=20, anchor="start", weight="bold", fill="#1a237e")
    for c, boxes in enumerate(columns):
        x, yy = 40 + c * 580, y + 16
        for name, rows in boxes:
            h = 38 + 24 * len(rows)
            p.r(x, yy, 564, h, "#f5f7fb", "#dbe2ea", rx=8, layer="base")
            p.t(x + 14, yy + 22, name, size=15, anchor="start", weight="bold", fill="#0d47a1")
            for i, (a, b) in enumerate(rows):
                p.t(x + 22, yy + 48 + i * 24, a, size=14, anchor="start", weight="bold")
                p.t(x + 150, yy + 48 + i * 24, "→ " + b, size=14, anchor="start", fill="#b71c1c" if b.startswith("!") else "#263238")
            yy += h + 10


def page(h, head, sub):
    p = Pic(2400, h)
    p.t(40, 49, head, size=30, anchor="start", weight="bold", fill="#1a237e")
    p.t(40, 82, sub, size=17, anchor="start", fill="#546e7a")
    return p


RADAR = ("HLK-LD2410C radar", [("VCC", "5V (VIN row)"), ("GND", "GND"), ("TX", "D16 (RX2)"), ("RX", "D17 (TX2)"), ("OUT", "empty")])
DHT = ("DHT11", [("+", "3.3V"), ("OUT", "D4"), ("−", "GND")])


def t_fc(name, pin):
    return name, [("VCC", "! 3.3V only"), ("GND", "GND"), ("OUT", pin)]


def t_led(name, pin):
    return name, [("long leg +", f"resistor → {pin}"), ("short leg −", "GND")]


def t_sw(name, pin):
    return name, [("leg 1", pin), ("leg 2", "GND")]


def t_servo(name, pin, addr):
    return name, [("orange", pin), ("brown", "GND"), ("red", f"! INA226 {addr} IN−")]


def t_ina(name, what, source="5V (VIN row)"):
    return name, [("IN+", source), ("IN−", what), ("VBS", "IN− (jumper)"), ("ALE", "empty"),
                  ("SCL", "D22"), ("SDA", "D21"), ("GND", "GND"), ("VCC", "3.3V")]


def living():
    p = page(1640, "LIVING ROOM → bottom ESP32 (micro-USB)",
             "Board as it sits in your hub: USB at the bottom. Each wire ends in the hole beside the pin with that name.")
    e = board(p, "living", {"D32", "D33", "D25", "D26", "D22", "D21", "D18", "D17", "D16", "D4"})
    lamp(p, e, "D26", 270, 230, "Living room LED", "cable 04 · lime")
    m = servo_meter(p, e, "D25", 450, 240, "Living FAN servo", "cable 06 · teal", 420, 770, "0x40",
                    "Power meter of the living fan", "ALE: empty")
    toggle(p, e, "D33", 750, 260, "LIGHT switch", "living · cable 07", "B")
    toggle(p, e, "D32", 900, 260, "FAN switch", "living · cable 07", "B")
    i2c(p, e, m, 1, 1050)
    mm = meter(p, 40, 770, "0x45", "MAIN METER (whole house)", "A0 bridged to VCC → 0x45 · ALE: empty", main=True)
    for role, yy in (("SCL", 1070), ("SDA", 1050)):
        p.wire([(m[role][0], yy), (mm[role][0], yy), mm[role]], role)
    ls = lightsensor(p, 1470, 170, "BH1750", "0x23", ["SCL", "SDA", "ADDR", "GND", "VCC"], "cable 03 · yellow")
    p.wire([ls["SCL"], (ls["SCL"][0], e["D22"][1]), e["D22"]], "SCL")
    p.wire([ls["SDA"], (ls["SDA"][0], e["D21"][1]), e["D21"]], "SDA")
    tag(p, ls["GND"], "GND", d=52)
    tag(p, ls["VCC"], "3V3", d=78)
    motion(p, e, "D18", 1760, 290, "Living MOTION (FC-51)", "cable 19 · maroon")
    presence(p, e, 1900, 430, "HLK-LD2410C radar (living)", "cable 01 · red")
    climate(p, e, 2200, 500, "cable 02 · orange")
    meaning(p, 1500, 780, 840, "BOTTOM half (living board)", [
        "! ADAPTER + goes ONLY to the main meter's IN+. Its IN− → VIN row = 5V of the whole house",
        "! LED: long leg (+) → resistor → D26", "! Fan servo RED goes to INA226 IN−, not to 5V", "! FC-51 VCC → 3.3V only, never 5V",
        "! Radar VCC → 5V · radar TX → D16, radar RX → D17", "Switch: either leg → its pin, other leg → GND",
        "BH1750 (0x23), fan meter (0x40) and main meter (0x45) share D21 and D22"])
    connections(p, 1120, [[RADAR, t_sw("FAN switch", "D32")],
                          [t_fc("FC-51 living motion", "D18"), t_led("Living LED", "D26"), t_ina("INA226 0x40 (fan)", "servo red")],
                          [DHT, t_sw("LIGHT switch", "D33"),
                           t_ina("INA226 0x45 (MAIN METER)", "5V (VIN row) = the whole house", "! 5V adapter +, nothing else")],
                          [("BH1750 (0x23)", [("VCC", "3.3V"), ("GND", "GND"), ("SCL", "D22"), ("SDA", "D21"), ("ADDR", "empty")]),
                           t_servo("Fan servo", "D25", "0x40")]])
    return p


def kitchen():
    p = page(1300, "KITCHEN → bottom ESP32 (micro-USB)",
             "Same board as the living room: the kitchen lamp, its switch and the kitchen motion sensor.")
    e = board(p, "living", {"D34", "D27", "D14"})
    toggle(p, e, "D14", 470, 340, "LIGHT switch", "kitchen · cable 07", "B")
    lamp(p, e, "D27", 650, 330, "Kitchen LED", "cable 05 · green")
    motion(p, e, "D34", 830, 210, "FC-51 = kitchen MOTION", "cable 18 · olive")
    meaning(p, 1500, 200, 840, "BOTTOM half (living board)", [
        "! LED: long leg (+) → resistor → D27", "! FC-51 VCC → 3.3V only, never 5V", "Switch: either leg → D14, other leg → GND",
        "The kitchen has no light sensor: it uses the living room's BH1750"])
    connections(p, 1120, [[t_led("Kitchen LED", "D27")], [t_sw("Kitchen LIGHT switch", "D14")], [t_fc("FC-51 kitchen motion", "D34")]])
    return p


def bedroom():
    p = page(1700, "BEDROOM → top ESP32 (USB-C)",
             "Board as it sits in your hub: USB at the TOP, so the pins are upside down. Go by the pin NAMES.")
    e = board(p, "bedroom", {"D4", "D16", "D17", "D18", "D21", "D22", "D26", "D25", "D33", "D32", "D35"})
    motion(p, e, "D18", 440, 300, "MOTION (FC-51)", "cable 20 · gold")
    presence(p, e, 620, 300, "Radar (bedroom)", "HLK-LD2410C · cable 08")
    climate(p, e, 872, 300, "cable 09 · blue")
    lamp(p, e, "D26", 1460, 330, "Bedroom LED", "cable 11 · purple")
    m = servo_meter(p, e, "D25", 1540, 330, "Bedroom FAN servo", "cable 12 · magenta", 1620, 890, "0x40",
                    "Power meter of the bedroom fan", "ALE: empty")
    toggle(p, e, "D33", 1810, 340, "LIGHT switch", "bedroom · cable 13", "A")
    toggle(p, e, "D32", 1990, 340, "FAN switch", "bedroom · cable 13", "A")
    ls = ldr(p, 2160, 330, "cable 10 · navy")
    p.wire([ls["AO"], (ls["AO"][0], e["D35"][1]), e["D35"]], "SIG")
    tag(p, ls["VCC"], "3V3", d=78)
    tag(p, ls["GND"], "GND", d=52)
    i2c(p, e, m, -1, 1070)
    meaning(p, 40, 240, 350, "TOP half", [
        "! Light sensor VCC → 3.3V only", "! (5V would kill D35)", "Light sensor AO → D35, DO empty", "! FC-51 VCC → 3.3V only",
        "! Radar VCC → 5V", "Radar TX → D16, RX → D17", "! LED long leg (+) →", "resistor → D26", "! Servo RED → INA226 IN−",
        "Switch: one leg → pin,", "other leg → GND", "On D21 / D22: INA226 0x40", "(fan) and 0x44 (washer)"])
    connections(p, 1150, [[RADAR, t_sw("FAN switch", "D32")],
                          [t_fc("FC-51 bedroom motion", "D18"), t_led("Bedroom LED", "D26"), t_ina("INA226 0x40 (fan)", "servo red")],
                          [DHT, t_sw("LIGHT switch", "D33")],
                          [("MH LDR light sensor (analog)", [("VCC", "! 3.3V only"), ("GND", "GND"), ("AO", "D35"), ("DO", "empty")]),
                           t_servo("Fan servo", "D25", "0x40")]])
    return p


def bathroom():
    p = page(1700, "BATHROOM → top ESP32 (USB-C)",
             "Same board as the bedroom (USB at the TOP). Lamp, its switch, door sensor, washing machine + its meter.")
    e = board(p, "bedroom", {"D13", "D14", "D27", "D34", "D21", "D22"})
    m = servo_meter(p, e, "D13", 1450, 200, "Washer servo", "cable 16 · grey", 1560, 900, "0x44", "Washer power meter",
                    "A1 bridged to VCC → 0x44 · ALE: empty")
    toggle(p, e, "D14", 1750, 330, "LIGHT switch", "bathroom · cable 17", "A")
    lamp(p, e, "D27", 1910, 330, "Bathroom LED", "cable 15 · beige")
    motion(p, e, "D34", 2080, 300, "FC-51 = bathroom MOTION", "cable 14 · brown")
    i2c(p, e, m, -1, 1080)
    meaning(p, 60, 160, 700, "TOP half (bedroom board)", [
        "! FC-51 VCC → 3.3V only, never 5V", "! Washer servo RED → INA226 IN−, not to 5V", "! LED: long leg (+) → resistor → D27",
        "Switch: either leg → D14, other leg → GND", "Washer has NO switch: app / AI only",
        "! Washer meter = the module with the A1 pad soldered (0x44)",
        "Main meter (A0 pad, 0x45) is on the LIVING board"])
    connections(p, 1160, [[t_servo("Washer servo", "D13", "0x44")],
                          [t_sw("Bathroom LIGHT switch", "D14"), t_ina("INA226 0x44 (washer)", "washer servo red")],
                          [t_led("Bathroom LED", "D27")], [t_fc("FC-51 bathroom motion", "D34")]])
    return p


def door():
    p = page(1400, "FRONT DOOR → its own ESP32 (micro-USB)",
             "USB at the bottom. Each wire ends in the hole beside the pin with that name. The camera is a separate board: no wire to this one.")
    e = board(p, "door", {"D34", "D33", "D25", "D23", "D22", "D19", "D18", "D5"})
    sv = servo(p, 300, 250, "Door BOLT servo (SG90)", "inside · moves the wooden bolt")
    p.wire([sv["SIG"], (sv["SIG"][0], e["D25"][1]), e["D25"]], "SIG")
    tag(p, sv["+5V"], "5V", d=90)
    tag(p, sv["GND"], "GND", "left", 34)
    bt = pushbutton(p, 680, 290, "EXIT button", "inside, next to the door")
    p.wire([bt["B"], (bt["B"][0], e["D33"][1]), e["D33"]], "SIG")
    tag(p, bt["A"], "GND", d=36)
    motion(p, e, "D34", 830, 190, "FC-51 = somebody at the door", "outside, facing the visitor")
    rf = rc522(p, 1560, 56, "outside, next to the door")
    for pin, to, role in (("SDA", "D5", "SDA"), ("SCK", "D18", "SCL"), ("MOSI", "D23", "SIG"), ("MISO", "D19", "TX"), ("RST", "D22", "RX")):
        p.wire([rf[pin], (rf[pin][0], e[to][1]), e[to]], role)
    tag(p, rf["GND"], "GND", d=420)
    tag(p, rf["3.3V"], "3V3", d=420)
    p.t(rf["IRQ"][0], rf["IRQ"][1] + 46, "empty", size=12, fill="#9e9e9e", layer="top")
    meaning(p, 1500, 720, 840, "door's breadboard", [
        "! RC522 → 3.3V only, never 5V", "! FC-51 VCC → 3.3V only, never 5V", "Servo RED → 5V (no power meter on the door)",
        "Exit button: one leg → D33, the other → GND", "! GND of the 5V adapter joined to GND of this board",
        "D26 stays free: a buzzer later"])
    connections(p, 1140, [[("RC522 card reader (1)", [("SDA", "D5"), ("SCK", "D18"), ("MOSI", "D23"), ("MISO", "D19")])],
                          [("RC522 card reader (2)", [("IRQ", "empty"), ("GND", "GND"), ("RST", "D22"), ("3.3V", "! 3.3V only")])],
                          [("Bolt servo (SG90)", [("orange", "D25"), ("brown", "GND"), ("red", "5V (VIN row)")]),
                           ("EXIT button", [("leg 1", "D33"), ("leg 2", "GND")])],
                          [t_fc("FC-51 at the door", "D34"), ("ESP32 power", [("VIN", "5V adapter +"), ("GND", "5V adapter −")])]])
    return p


for name, pic in (("room_1_living", living), ("room_2_kitchen", kitchen), ("room_3_bedroom", bedroom), ("room_4_bathroom", bathroom),
                  ("room_5_door", door)):
    if len(sys.argv) < 2 or any(a in name for a in sys.argv[1:]):
        save(pic(), f"rooms/{name}")
