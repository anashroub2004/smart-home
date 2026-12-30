"""Draws the wiring pictures in this folder: python firmware/wiring/scenes.py (rsvg-convert, or Chrome / Edge)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from draw import *

W, H = 2400, 1580
EY = 170
BB = (40, 1200, 2320)        # breadboard x, y, w
NOTE_COMMON = "Pin ORDER on your part may differ: match NAMES"


def frame(node, n, what, sub, used, ex, psu_x, gnd_x):
    p = Pic(W, H)
    p.t(40, 52, f"{node['title']} — picture {n} of 3: {what}", size=30, anchor="start", weight="bold", fill="#1a237e")
    p.t(40, 84, sub, size=17, anchor="start", fill="#546e7a")
    esp = esp32(p, ex, EY, node["short"], used | {"GNDR", "3V3"})
    rails = breadboard(p, *BB)
    ps = psu(p, psu_x, 1035, "5V IN", node["feed"], fill="#455a64") if psu_x else None
    common_power(p, esp, rails, ps, gnd_x=gnd_x, x33=ex + 365, xg=ex + 390)
    return p, esp, rails


def sensors(node, bh1750, motion, second, cables):
    """bh1750: this node's light sensor is the BH1750 on I2C (else the analog MH LDR on D35).
    motion / second: names of the FC-51 on D18 (radar room) and on D34 (room without a radar)."""
    used = {"D17", "D16", "D4", "D18", "D34"} | ({"D22", "D21"} if bh1750 else {"D35"})
    p, esp, R = frame(node, 1, "SENSORS",
                      "Radar, temperature, light, two motion sensors.  Every wire goes to the pin with the same NAME on your part.",
                      used, 1000, 200, 2310)
    if bh1750:
        ls = lightsensor(p, 1440, 150, "BH1750", "0x23", ["SCL", "SDA", "ADDR", "GND", "VCC"], cables["light"])
        p.wire([ls["SCL"], (ls["SCL"][0], esp["D22"][1]), esp["D22"]], "SCL")
        p.wire([ls["SDA"], (ls["SDA"][0], esp["D21"][1]), esp["D21"]], "SDA")
        empty = ls["ADDR"]
    else:
        ls = ldr(p, 770, 150, cables["light"])
        p.wire([ls["AO"], (ls["AO"][0], esp["D35"][1]), esp["D35"]], "SIG")
        empty = ls["DO"]
    p.wire([ls["GND"], (ls["GND"][0], R["GNDT"])], "GND")
    p.wire([ls["VCC"], (ls["VCC"][0], R["3V3"])], "3V3")
    p.t(empty[0], empty[1] + 50, "empty", size=12, fill="#9e9e9e", layer="top")
    for name, x, pin, cable in ((motion, 1700 if bh1750 else 1520, "D18", cables["motion"]),
                                (second, 590, "D34", cables["second"])):
        fc = fc51(p, x, 150, cable, name)
        p.wire([fc["OUT"], (fc["OUT"][0], esp[pin][1]), esp[pin]], "SIG")
        p.wire([fc["GND"], (fc["GND"][0], R["GNDT"])], "GND")
        p.wire([fc["VCC"], (fc["VCC"][0], R["3V3"])], "3V3")
    rd = radar(p, 1880 if bh1750 else 1800, 150, node["radar"], cables["radar"])
    p.wire([rd["RX"], (rd["RX"][0], esp["D17"][1]), esp["D17"]], "RX")
    p.wire([rd["TX"], (rd["TX"][0], esp["D16"][1]), esp["D16"]], "TX")
    p.wire([rd["GND"], (rd["GND"][0], R["GNDT"])], "GND")
    p.wire([rd["VCC"], (rd["VCC"][0], R["5V"])], "5V")
    p.t(rd["OUT"][0], rd["OUT"][1] + 50, "empty", size=12, fill="#9e9e9e", layer="top")
    dh = dht11(p, 2150, 150, cables["dht"])
    p.wire([dh["OUT"], (dh["OUT"][0], esp["D4"][1]), esp["D4"]], "SIG")
    p.wire([dh["−"], (dh["−"][0], R["GNDT"])], "GND")
    p.wire([dh["+"], (dh["+"][0], R["3V3"])], "3V3")
    legend(p, 40, 470, ["! 3.3V ONLY: DHT11, light sensor, both FC-51",
                        "! Radar VCC = 5V",
                        "Radar TX -> D16 (RX2),  radar RX -> D17 (TX2)",
                        "Light sensor " + ("ADDR" if bh1750 else "DO") + " and radar OUT: leave empty",
                        NOTE_COMMON,
                        "Testing: ESP32 on laptop USB, VIN empty"], w=500)
    return p


def lights(node, leds, switches):
    """leds: [(name, gpio, cable)], switches: [(name, gpio, cable)]."""
    used = {g for _, g, _ in leds} | {g for _, g, _ in switches}
    ex = 1450
    p, esp, R = frame(node, 2, "LIGHTS + SWITCHES",
                      "LEDs (each with its resistor) and the toggle switches.  Match pin NAMES.",
                      used, ex, 1960, 2355)
    items = [("led", g, (n, g, c)) for n, g, c in leds] + [("switch", g, (n, g, c)) for n, g, c in switches]
    order = {n: i for i, n in enumerate(LEFT)}
    items.sort(key=lambda it: order[it[1]])
    x = 1250
    for kind, gpio, (name, _, cable) in items:
        ey = esp[gpio][1]
        if kind == "switch":
            sw = switch(p, x, 170, name, cable)
            p.wire([sw["A"], (sw["A"][0], ey), esp[gpio]], "SIG")
            p.wire([sw["B"], (sw["B"][0], R["GNDT"])], "GND")
        else:
            ld = led(p, x, 170, name, cable)
            p.wire([ld["+"], (ld["+"][0], ey), esp[gpio]], "SIG")
            resistor(p, esp[gpio][0] - 70, ey)
            p.wire([ld["-"], (ld["-"][0], R["GNDT"])], "GND")
        x -= 215
    legend(p, 1950, 260, ["! Every LED has a resistor (220Ω–1kΩ)",
                          "! LED long leg (+) -> resistor -> GPIO",
                          "! LED short leg (−) -> GND",
                          "! Switch: one leg -> GPIO, other leg -> GND",
                          "  (either leg, no resistor needed)",
                          "Resistor: either direction is fine"], w=430)
    return p


def main_meter(p, R):
    """The 5V supply and the main meter, on the node that reads it: supply + -> IN+ -> IN− -> 5V rail of the house."""
    ps = psu(p, 560, 170)
    m = ina226(p, 420, 640, "0x45", "MAIN METER: whole house", "the module with the A0 pad soldered to VCC", down=True)
    y = m["IN+"][1]
    p.wire([ps["+"], (ps["+"][0], 400), (360, 400), (360, y + 32), (m["IN+"][0], y + 32), m["IN+"]], "5V")
    p.wire([m["VBS"], m["IN−"]], "5V")
    p.wire([m["IN−"], (m["IN−"][0], R["5V"])], "5V")
    p.wire([ps["-"], (ps["-"][0], 400), (800, 400), (800, R["GNDB"])], "GND")
    p.wire([m["VCC"], (m["VCC"][0], R["3V3"])], "3V3")
    p.wire([m["GND"], (m["GND"][0], R["GNDT"])], "GND")
    p.t(m["IN−"][0] - 14, 1010, "5V for the WHOLE house", size=14, anchor="end", fill="#b71c1c", weight="bold", layer="top")
    return m


def motors(node, servos, main=False):
    """servos: [(name, gpio, cable, addr, meter_name, note)] near -> far. main: this node also reads the main meter."""
    used = {"D21", "D22"} | {s[1] for s in servos}
    ex = 1450
    p, esp, R = frame(node, 3, "MOTORS + POWER METERS",
                      "Servo motors. Each servo gets its 5V THROUGH an INA226 power meter.  Match pin NAMES.",
                      used, ex, None if main else 1960, 2355)
    sda_y, scl_y = 1140, 1166
    xs = [1000, 560]
    inas = [main_meter(p, R)] if main else []
    for (name, gpio, cable, addr, meter, note), sx in zip(servos, xs):
        sv = servo(p, sx, 170, name, cable)
        ey = esp[gpio][1]
        p.wire([sv["SIG"], (sv["SIG"][0], ey), esp[gpio]], "SIG")
        p.wire([sv["GND"], (sv["GND"][0], R["GNDT"])], "GND")
        bx = sv["+5V"][0] - 254
        ina = ina226(p, bx, 1295, addr, meter + (f"  ({note})" if note else ""))
        inas.append(ina)
        p.wire([sv["+5V"], ina["IN−"]], "5V")
        p.wire([ina["VCC"], (ina["VCC"][0], R["3V3"])], "3V3")
        p.wire([ina["GND"], (ina["GND"][0], R["GNDT"])], "GND")
        p.wire([ina["VBS"], ina["IN−"]], "5V")
        p.wire([ina["IN+"], (ina["IN+"][0], ina["IN+"][1] - 22), (bx + 345, ina["IN+"][1] - 22), (bx + 345, R["5V"])], "5V")

    far = min(i["SCL"][0] for i in inas)
    farsda = min(i["SDA"][0] for i in inas)
    p.wire([esp["D22"], (ex + 445, esp["D22"][1]), (ex + 445, scl_y), (far, scl_y)], "SCL")
    p.wire([esp["D21"], (ex + 420, esp["D21"][1]), (ex + 420, sda_y), (farsda, sda_y)], "SDA")
    for ina in inas:
        p.wire([(ina["SCL"][0], scl_y), ina["SCL"]], "SCL")
        p.wire([(ina["SDA"][0], sda_y), ina["SDA"]], "SDA")
    cap = capacitor(p, 1600, 1300)
    p.wire([cap["+"], (cap["+"][0], R["5V"])], "5V")
    p.wire([cap["-"], (cap["-"][0], R["GNDB"])], "GND")
    legend(p, 1950, 260, ["! Servo RED (+) -> INA226 IN−, NOT to 5V",
                          *(["! Supply + -> MAIN meter IN+ ONLY", "! MAIN meter IN− -> 5V rail",
                             "! Fan meter IN+ -> 5V rail"] if main else ["! INA226 IN+ -> 5V rail"]),
                          "INA226 VBS joined to its own IN−",
                          "Servo: brown GND, red +, orange SIG",
                          *node["bus"],
                          "INA226 ALE: empty",
                          "Capacitor: stripe (−) side to GND"], w=430)
    return p


BED = {"title": "BEDROOM node (ESP32 #2)", "short": "BEDROOM node", "radar": "LD2410C radar (bedroom)",
       "feed": "from living (pic 0)",
       "bus": ["SDA/SCL: never joined to the living", "  board's SDA/SCL"]}
LIV = {"title": "LIVING ROOM node (ESP32 #1)", "short": "LIVING ROOM node", "radar": "LD2410C radar (living)",
       "feed": "from main meter (pic 0)",
       "bus": ["SDA/SCL: same D21/D22 as the light", "  sensor in picture 1 (shared bus)"]}


def hub_power():
    p = Pic(W, H)
    p.t(40, 52, "HUB POWER — picture 0 (both nodes)", size=30, anchor="start", weight="bold", fill="#1a237e")
    p.t(40, 84, "The 5V power supply feeds the WHOLE house through the main INA226, so it measures everything.",
        size=17, anchor="start", fill="#546e7a")
    L = esp32(p, 300, EY, "LIVING ROOM node", {"D21", "D22", "GNDR", "3V3", "VIN"})
    B = esp32(p, 1800, EY, "BEDROOM node", {"GNDR", "3V3", "VIN"})
    p.t(450, EY - 14, "ESP32 #1 · living room", size=16, weight="bold", fill="#1a237e")
    p.t(1950, EY - 14, "ESP32 #2 · bedroom", size=16, weight="bold", fill="#1a237e")
    rl = breadboard(p, 40, 1200, 1090, "LIVING ROOM breadboard")
    rb = breadboard(p, 1170, 1200, 1190, "BEDROOM breadboard", right=True)
    ps = psu(p, 1100, 140)
    # on our mockup the main and washer modules sit in each other's place (WIRING.md, room_node.ino MAIN_METER)
    m = ina226(p, 800, 520, "0x45", "MAIN METER: whole house", "the module with the A0 pad soldered to VCC", down=True)
    pin_y = m["IN+"][1]
    # 5V path: supply + -> IN+ -> (shunt) -> IN- -> living 5V rail -> bridge -> bedroom 5V rail
    p.wire([ps["+"], (ps["+"][0], 420), (760, 420), (760, pin_y + 32), (m["IN+"][0], pin_y + 32), m["IN+"]], "5V")
    p.wire([m["VBS"], m["IN−"]], "5V")
    p.wire([m["IN−"], (m["IN−"][0], rl["5V"])], "5V")
    p.wire([(1112, rl["5V"]), (1200, rb["5V"])], "5V")
    p.wire([ps["-"], (ps["-"][0], rb["GNDB"])], "GND")
    p.wire([(1112, rl["GNDB"]), (1200, rb["GNDB"])], "GND")
    p.wire([(160, rl["GNDT"]), (160, rl["GNDB"])], "GND")
    p.wire([(1320, rb["GNDT"]), (1320, rb["GNDB"])], "GND")
    # main meter: 3.3V + GND from the living rails, I2C to the living ESP32
    p.wire([m["VCC"], (m["VCC"][0], rl["3V3"])], "3V3")
    p.wire([m["GND"], (m["GND"][0], rl["GNDT"])], "GND")
    p.wire([L["D21"], (665, L["D21"][1]), (665, pin_y + 88), (m["SDA"][0], pin_y + 88), m["SDA"]], "SDA")
    p.wire([L["D22"], (692, L["D22"][1]), (692, pin_y + 62), (m["SCL"][0], pin_y + 62), m["SCL"]], "SCL")
    # each ESP32: 3V3 -> its own 3.3V rail, GND -> GND, VIN -> 5V (final only: dashed)
    for E, r in ((B, rb), (L, rl)):
        x0 = E["3V3"][0]
        p.wire([E["3V3"], (x0 + 25, E["3V3"][1]), (x0 + 25, r["3V3"])], "3V3")
        p.wire([E["GNDR"], (x0 + 50, E["GNDR"][1]), (x0 + 50, r["GNDT"])], "GND")
    p.wire([B["VIN"], (B["VIN"][0] - 25, B["VIN"][1]), (B["VIN"][0] - 25, rb["5V"])], "5V", dash=True)
    p.wire([L["VIN"], (L["VIN"][0] - 25, L["VIN"][1]), (L["VIN"][0] - 25, rl["5V"])], "5V", dash=True)
    p.t(225, 1160, "VIN: final only", size=13, anchor="end", fill="#b71c1c", weight="bold", layer="top")
    p.t(1725, 1160, "VIN: final only", size=13, anchor="end", fill="#b71c1c", weight="bold", layer="top")
    legend(p, 1262, 690, ["! ONE 5V source: the supply, via the meter",
                          "! A0 module here, A1 module = washer",
                          "! Dashed VIN: only with USB unplugged",
                          "Testing on laptop USB: remove both VIN",
                          "Main meter I2C -> LIVING ESP32",
                          "5V + GND bridged between the 2 boards",
                          "3.3V rails are NOT bridged",
                          "Main meter reads up to 4 W (R100)"], w=390)
    return p

save(hub_power(), "0_hub_power")
save(sensors(BED, False, "FC-51 (bedroom motion)", "FC-51 bathroom door",
             {"light": "cable 10 · navy", "radar": "cable 08 · sky blue", "dht": "cable 09 · blue",
              "motion": "cable 20 · gold", "second": "cable 14 · brown"}),
     "bedroom_1_sensors")
save(lights(BED, leds=[("Bedroom LED", "D26", "cable 11 · purple"), ("Bathroom LED", "D27", "cable 15 · beige")],
            switches=[("Bedroom fan switch", "D32", "cable 13 · pink"), ("Bedroom light switch", "D33", "cable 13 · pink"),
                      ("Bathroom light switch", "D14", "cable 17 · white")]),
     "bedroom_2_lights_switches")
save(motors(BED, [("Bedroom fan servo", "D25", "cable 12 · magenta", "0x40", "Power meter: bedroom fan", None),
                  ("Washer servo", "D13", "cable 16 · grey", "0x44", "Power meter: washer", "A1 bridged to VCC")]),
     "bedroom_3_motors")
save(sensors(LIV, True, "FC-51 living", "FC-51 kitchen motion",
             {"light": "cable 03 · yellow", "radar": "cable 01 · red", "dht": "cable 02 · orange",
              "motion": "cable 19 · maroon", "second": "cable 18 · olive"}),
     "living_1_sensors")
save(lights(LIV, leds=[("Living room LED", "D26", "cable 04 · lime"), ("Kitchen LED", "D27", "cable 05 · green")],
            switches=[("Living fan switch", "D32", "cable 07 · cyan"), ("Living light switch", "D33", "cable 07 · cyan"),
                      ("Kitchen light switch", "D14", "cable 07 · cyan")]),
     "living_2_lights_switches")
save(motors(LIV, [("Living fan servo", "D25", "cable 06 · teal", "0x40", "Power meter: living fan", None)], main=True),
     "living_3_motors")
