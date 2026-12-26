#!/usr/bin/env python3
"""SQM daughter board for the Arduino UNO Q: generates pcb/sqm-shield.kicad_pcb (unrouted).

Coordinates below are in the board's own frame (mm, KiCad top view, y down the page): x runs
from the USB edge (-27.94) to the far edge (40.64); y = 0 is the digital header row and
y = 48.26 the power/analog row, as on the UNO Q seen from above with its USB-C on the left.

v2 (ordered Dec 2026) took its header and hole positions from KiCad's Arduino_UNO_R3
footprint, which is drawn as seen from underneath, so its rows were swapped (mirrored) and it
can't plug in. v3 puts them where the UNO Q has them; the parts stay where they were.
Run with KiCad 7's python: python3 build_board.py <out.kicad_pcb>
"""
import sys
import pcbnew

FP = "/usr/share/kicad/footprints"
OFF = (30.0, 5.0)                      # frame -> board offset, keeps everything positive
MM = pcbnew.FromMM


def at(x, y):
    return pcbnew.VECTOR2I(MM(x + OFF[0]), MM(y + OFF[1]))


board = pcbnew.BOARD()
ds = board.GetDesignSettings()
ds.SetCopperLayerCount(2)
ds.m_TrackMinWidth = MM(0.15)
ds.m_ViasMinSize = MM(0.6)
ds.m_MinThroughDrill = MM(0.3)
ds.m_HoleClearance = MM(0.25)
ds.m_CopperEdgeClearance = MM(0.3)          # the edge-launch SMA pads stop 0.3 mm short of the edge
nc = ds.m_NetSettings.m_DefaultNetClass
nc.SetTrackWidth(MM(0.25))
nc.SetClearance(MM(0.15))
nc.SetViaDiameter(MM(0.6))
nc.SetViaDrill(MM(0.3))

nets = {}


def net(name):
    if name not in nets:
        n = pcbnew.NETINFO_ITEM(board, name)
        board.Add(n)
        nets[name] = n
    return nets[name]


def place(lib, name, ref, value, x, y, rot=0, pads=None, side="F", show_value=False):
    fp = pcbnew.FootprintLoad(f"{FP}/{lib}.pretty", name)
    fp.SetReference(ref)
    fp.SetValue(value)
    fp.SetPosition(at(x, y))
    if rot:
        fp.SetOrientationDegrees(rot)
    board.Add(fp)
    if side == "B":
        fp.Flip(fp.GetPosition(), False)
    fp.Value().SetVisible(show_value)
    for p in fp.Pads():
        n = (pads or {}).get(p.GetNumber())
        if n:
            p.SetNet(net(n))
    return fp


# ------------------------------------------------------------------ UNO Q headers
# Four male headers on the underside (plastic under the board, pins pointing down into the UNO Q's
# sockets), at the UNO R3 positions, plus the UNO's four mounting holes, as seen from above:
# digital row at the top (y = 0), power/analog row at the bottom (y = 48.26). Same x as the
# UNO R3 drawing (frame x = drawing x - 27.94); frame y = 50.8 - drawing y.
PWR_Y, DIG_Y = 48.26, 0.0
UNO_NETS = {   # (x, y) of each header pin in the frame -> net
    (7.62, PWR_Y): "+3V3", (10.16, PWR_Y): "+5V", (12.7, PWR_Y): "GND", (15.24, PWR_Y): "GND",
    (35.56, DIG_Y): "GPS_TX", (33.02, DIG_Y): "GPS_RX", (30.48, DIG_Y): "GPS_PPS",   # D0 D1 D2
    (27.94, DIG_Y): "TSL_INT", (25.4, DIG_Y): "IMU_INT", (22.86, DIG_Y): "BMP_INT",  # D3 D4 D5
    (-1.52, DIG_Y): "GND", (-6.6, DIG_Y): "SDA", (-9.14, DIG_Y): "SCL",
    # A4/A5 are a separate I2C bus on the UNO Q (not tied to SDA/SCL as on an R3): left open
}
HEADERS = [   # ref, pins, first pin (x, y), step along x
    ("J9", 8, (0.0, PWR_Y), 2.54),      # power: NC IOREF RESET 3V3 5V GND GND VIN
    ("J10", 6, (22.86, PWR_Y), 2.54),   # A0..A5
    ("J11", 10, (-9.14, DIG_Y), 2.54),  # SCL SDA AREF GND D13..D8
    ("J12", 8, (17.78, DIG_Y), 2.54),   # D7..D0
]
for ref, n, (x0, y0), dx in HEADERS:
    fp = place("Connector_PinHeader_2.54mm", f"PinHeader_1x{n:02d}_P2.54mm_Vertical", ref,
               f"1x{n} header", x0, y0, rot=90)
    fp.Flip(fp.GetPosition(), False)                # body on the underside
    for pd in fp.Pads():                            # nets by position, whatever the flip did
        pd.SetSize(pcbnew.VECTOR2I(MM(1.6), MM(1.6)))   # same pad size as the UNO footprint (1.0 mm hole)
        px, py = pcbnew.ToMM(pd.GetPosition())
        key = min(UNO_NETS, key=lambda k: abs(k[0] + OFF[0] - px) + abs(k[1] + OFF[1] - py))
        if abs(key[0] + OFF[0] - px) + abs(key[1] + OFF[1] - py) < 0.01:
            pd.SetNet(net(UNO_NETS[key]))
    xs = sorted(round(pcbnew.ToMM(pd.GetPosition())[0] - OFF[0], 2) for pd in fp.Pads())
    assert abs(xs[0] - min(x0, x0 + dx * (n - 1))) < 0.01 and abs(xs[-1] - max(x0, x0 + dx * (n - 1))) < 0.01, (ref, xs)
    fp.Reference().SetVisible(False)
for k, (hx, hy) in enumerate([(-13.97, PWR_Y), (38.1, 50.8 - 7.62), (38.1, 50.8 - 35.56), (-12.7, DIG_Y)]):
    h = place("MountingHole", "MountingHole_3.2mm_M3", f"H{k + 5}", "M3", hx, hy)
    h.Reference().SetVisible(False)

# ------------------------------------------------------------------ TSL2591 (chip, under the FOV tube)
TSL = (24.0, 12.0)
place("OptoDevice", "AMS_TSL25911FN", "U1", "TSL25911FN", *TSL, rot=90, pads={
    "1": "SCL", "2": "TSL_INT", "3": "GND", "5": "+3V3", "6": "SDA"})
place("Capacitor_SMD", "C_0603_1608Metric", "C1", "1uF", TSL[0] - 3.2, TSL[1], rot=90,
      pads={"1": "+3V3", "2": "GND"})
place("Resistor_SMD", "R_0603_1608Metric", "R3", "10k", 31.0, 24.5, rot=0,
      pads={"1": "+3V3", "2": "TSL_INT"})

# ------------------------------------------------------------------ bulk 3.3 V capacitor at the header
place("Capacitor_SMD", "C_0603_1608Metric", "C3", "10uF", 2.6, PWR_Y - 4.2, rot=0,
      pads={"1": "+3V3", "2": "GND"})

# ------------------------------------------------------------------ MLX90614 (TO-39, own lid opening)
MLX = (27.46, 36.0)                    # pin 1; the can is centred 2.54 mm to the right
place("Package_TO_SOT_THT", "TO-39-4", "U3", "MLX90614ESF-BAA", *MLX, pads={
    "1": "SCL", "2": "SDA", "3": "+3V3", "4": "GND"})
place("Capacitor_SMD", "C_0603_1608Metric", "C4", "100nF", 35.0, 29.5, rot=0,
      pads={"1": "+3V3", "2": "GND"})

# ------------------------------------------------------------------ I2C pull-ups (desolder to remove)
place("Resistor_SMD", "R_0603_1608Metric", "R1", "4.7k", 24.5, 27.0, rot=90,
      pads={"1": "+3V3", "2": "SCL"})
place("Resistor_SMD", "R_0603_1608Metric", "R2", "4.7k", 26.5, 27.0, rot=90,
      pads={"1": "+3V3", "2": "SDA"})

# ------------------------------------------------------------------ interrupts to D3/D4/D5 (bridge to use)
for ref, nm, x in [("JP3", "TSL_INT", 32.2), ("JP4", "IMU_INT", 28.4), ("JP5", "BMP_INT", 24.6)]:
    place("Jumper", "SolderJumper-2_P1.3mm_Open_Pad1.0x1.5mm", ref, nm, x, 45.2, rot=90,
          pads={"1": nm + "_S", "2": nm})
SENSOR_INT = {"TSL_INT": "TSL_INT_S"}       # TSL side of its jumper (set on U1/R3 below)


# ------------------------------------------------------------------ BMP581 (chip, Bosch LGA-10 2x2 mm)
def bmp5xx(ref, x, y):
    """Bosch LGA-10 2x2 mm land pattern shared by the BMP388, BMP390 and BMP581 (same pins in the
    same places): as on Adafruit's BMP388 and SparkFun's BMP581 boards. Top view, pin 1 top right."""
    fp = pcbnew.FOOTPRINT(board)
    fp.SetFPID(pcbnew.LIB_ID("SQM", "Bosch_LGA-10_2x2mm_P0.5mm"))
    fp.SetReference(ref)
    fp.SetValue("BMP581")
    fp.SetAttributes(pcbnew.FP_SMD)
    board.Add(fp)
    fp.SetPosition(at(x, y))                       # place first; children below use board coordinates
    ox, oy = x + OFF[0], y + OFF[1]

    def P(a, b):
        return pcbnew.VECTOR2I(MM(ox + a), MM(oy + b))
    top = [("1", 0.25, -0.7625), ("2", -0.25, -0.7625), ("6", -0.25, 0.7625), ("7", 0.25, 0.7625)]
    side = [("3", -0.7625, -0.5), ("4", -0.7625, 0.0), ("5", -0.7625, 0.5),
            ("8", 0.7625, 0.5), ("9", 0.7625, 0.0), ("10", 0.7625, -0.5)]
    for num, px, py, sx, sy in [(n, a, b, 0.25, 0.275) for n, a, b in top] + [(n, a, b, 0.275, 0.25) for n, a, b in side]:
        pad = pcbnew.PAD(fp)
        pad.SetNumber(num)
        pad.SetShape(pcbnew.PAD_SHAPE_RECT)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        pad.SetLayerSet(pad.SMDMask())
        pad.SetSize(pcbnew.VECTOR2I(MM(sx), MM(sy)))
        fp.Add(pad)
        pad.SetPos0(pcbnew.VECTOR2I(MM(px), MM(py)))     # relative to the footprint (KiCad 7)
        pad.SetPosition(P(px, py))
    for layer, half, w in ((pcbnew.F_CrtYd, 1.25, 0.05), (pcbnew.F_Fab, 1.0, 0.1)):
        for a, b in [((-half, -half), (half, -half)), ((half, -half), (half, half)), ((half, half), (-half, half)), ((-half, half), (-half, -half))]:
            g = pcbnew.FP_SHAPE(fp)
            g.SetShape(pcbnew.SHAPE_T_SEGMENT)
            g.SetStart0(pcbnew.VECTOR2I(MM(a[0]), MM(a[1])))
            g.SetEnd0(pcbnew.VECTOR2I(MM(b[0]), MM(b[1])))
            g.SetDrawCoord()
            g.SetLayer(layer)
            g.SetWidth(MM(w))
            fp.Add(g)
    dot = pcbnew.FP_SHAPE(fp)                      # pin-1 dot on the silkscreen, outside the top-right corner
    dot.SetShape(pcbnew.SHAPE_T_CIRCLE)
    dot.SetStart0(pcbnew.VECTOR2I(MM(1.35), MM(-1.35)))
    dot.SetEnd0(pcbnew.VECTOR2I(MM(1.45), MM(-1.35)))
    dot.SetDrawCoord()
    dot.SetLayer(pcbnew.F_SilkS)
    dot.SetWidth(MM(0.2))
    dot.SetFilled(True)
    fp.Add(dot)
    for t in (fp.Reference(), fp.Value()):
        t.SetPos0(pcbnew.VECTOR2I(0, MM(-2.0)))
        t.SetDrawCoord()
    fp.Value().SetVisible(False)
    return fp


BMP = (9.0, 32.0)
u2 = bmp5xx("U2", *BMP)
for p in u2.Pads():
    p.SetNet(net({"1": "+3V3", "2": "SCL", "3": "GND", "4": "SDA", "5": "+3V3", "6": "+3V3",
                  "7": "BMP_INT_S", "8": "GND", "9": "GND", "10": "+3V3"}[p.GetNumber()]))
# VDD (10) and VDDIO (1) each get 100 nF; SDO (5) high = address 0x47 (0x77 on a BMP388/390),
# CSB (6) high = I2C
place("Capacitor_SMD", "C_0603_1608Metric", "C7", "100nF", BMP[0] + 2.6, BMP[1], rot=90,
      pads={"1": "+3V3", "2": "GND"})
place("Capacitor_SMD", "C_0603_1608Metric", "C8", "100nF", BMP[0], BMP[1] - 2.6, rot=0,
      pads={"1": "+3V3", "2": "GND"})

# ------------------------------------------------------------------ u-blox NEO-M8N GPS (chip)
NEO = (-11.5, 35.5)
place("RF_GPS", "ublox_NEO", "U4", "NEO-M8N-0", *NEO, pads={
    "3": "GPS_PPS", "7": "GND",                    # TIMEPULSE -> D2; VDD_USB to GND (USB unused)
    "9": "VCC_RF", "10": "GND", "11": "RF_IN", "12": "GND", "13": "GND", "24": "GND",
    "20": "GPS_TX", "21": "GPS_RX", "22": "V_BCKP", "23": "+3V3"})
# SAFEBOOT, D_SEL, EXTINT, USB, RESET, LNA_EN, reserved and DDC (SDA/SCL) are left open
place("Capacitor_SMD", "C_0603_1608Metric", "C5", "10uF", -2.4, 29.6, rot=0, pads={"1": "+3V3", "2": "GND"})
place("Capacitor_SMD", "C_0603_1608Metric", "C6", "100nF", -2.4, 27.9, rot=0, pads={"1": "+3V3", "2": "GND"})
# backup supply: 3V3 or an optional coin cell on J8, whichever is higher, through a BAT54C
place("Package_TO_SOT_SMD", "SOT-23", "D1", "BAT54C", -1.6, 32.6, pads={"1": "+3V3", "2": "VBAT", "3": "V_BCKP"})
place("Connector_PinHeader_2.54mm", "PinHeader_1x02_P2.54mm_Vertical", "J8", "backup cell", -1.0, 38.0, rot=90,
      pads={"1": "VBAT", "2": "GND"})

# antenna: edge-launch SMA jack -> 47 pF DC block -> RF_IN, with an optional bias feed for an
# active antenna (VCC_RF -> JP6 -> 10 ohm -> 10 nF to GND -> 27 nH onto the antenna line).
# JP6 open = passive antenna. The SMA straddles the board edge and is soldered by hand.
RFY = NEO[1] + 5.9                                  # RF_IN (pin 11) row
place("Connector_Coaxial", "SMA_Samtec_SMA-J-P-X-ST-EM1_EdgeMount", "J5", "SMA edge", -27.94 + 0.3 + 2.1, RFY, rot=-90,
      pads={"1": "RF_ANT", "2": "GND"})
place("Capacitor_SMD", "C_0603_1608Metric", "C9", "47pF", -20.0, RFY, rot=0, pads={"1": "RF_ANT", "2": "RF_IN"})


def by_y(fp, low_net, high_net):
    """Give the pad nearer the top (smaller y) low_net, the other high_net."""
    ps = sorted(fp.Pads(), key=lambda p: p.GetPosition().y)
    ps[0].SetNet(net(low_net))
    ps[-1].SetNet(net(high_net))


by_y(place("Inductor_SMD", "L_0603_1608Metric", "L1", "27nH", -22.6, RFY - 0.775, rot=90), "BIAS", "RF_ANT")
by_y(place("Resistor_SMD", "R_0603_1608Metric", "R4", "10R", -22.6, RFY - 4.6, rot=90), "ANT_SW", "BIAS")
by_y(place("Capacitor_SMD", "C_0603_1608Metric", "C10", "10nF", -20.6, RFY - 3.0, rot=90), "BIAS", "GND")
by_y(place("Jumper", "SolderJumper-2_P1.3mm_Open_Pad1.0x1.5mm", "JP6", "ANT PWR", -20.6, RFY - 6.5, rot=90),
     "VCC_RF", "ANT_SW")

# ------------------------------------------------------------------ accelerometer / IMU connections
# Adafruit LSM9DS1 (3387, classic blue, 33 x 20 mm): 1x9 + 1x5 female sockets and its four M2.5
# holes. Pin order from Adafruit's board file. Only VIN, GND, SDA, SCL and INT1 are wired; its
# CS and SDO pins have pull-ups on the module (I2C, 0x6B accel/gyro, 0x1E mag).
IMU0 = (-27.5, 23.0)                                # module's bottom-left corner (top view)
place("Connector_PinSocket_2.54mm", "PinSocket_1x09_P2.54mm_Vertical", "J6", "LSM9DS1 1x9",
      IMU0[0] + 6.35, IMU0[1] - 2.54, rot=90,
      pads={"5": "SDA", "6": "SCL", "7": "GND", "9": "+3V3"})
place("Connector_PinSocket_2.54mm", "PinSocket_1x05_P2.54mm_Vertical", "J7", "LSM9DS1 1x5",
      IMU0[0] + 11.43, IMU0[1] - 17.78, rot=90,
      pads={"3": "IMU_INT_S"})
for k, (hx, hy) in enumerate([(2.54, 2.54), (30.48, 2.54), (2.54, 17.78), (30.48, 17.78)]):
    h = place("MountingHole", "MountingHole_2.7mm_M2.5", f"H{k + 1}", "M2.5", IMU0[0] + hx, IMU0[1] - hy)
    h.Reference().SetVisible(False)
# two Qwiic / STEMMA QT sockets (JST SH 4-pin, GND 3V3 SDA SCL), wired in parallel: J4 with its
# cable out of the right edge, J13 out of the left edge (under the LSM9DS1 module, which stands
# 8.5 mm up on its sockets, so the plug goes in from the side). Chain the UNO Q or the Modulino on
# one and another Qwiic board on the other. (The right edge has no room for two: the UNO's
# mounting hole is above J4 and the MLX90614 below it.)
QW = {"1": "GND", "2": "+3V3", "3": "SDA", "4": "SCL", "MP": "GND"}
place("Connector_JST", "JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal", "J4", "Qwiic", 37.3, 22.8, rot=90, pads=QW)
place("Connector_JST", "JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal", "J13", "Qwiic", -27.94 + (40.64 - 37.3), 12.84,
      rot=-90, pads=QW)
# and 0.1" pads for anything else: 3V3 GND SDA SCL
place("Connector_PinHeader_2.54mm", "PinHeader_1x04_P2.54mm_Vertical", "J3", "I2C", 14.0, 27.0, rot=90, pads={
    "1": "+3V3", "2": "GND", "3": "SDA", "4": "SCL"})

# rewire the interrupt nets: sensor pins go to the _S side of their jumper
for fp in board.GetFootprints():
    for p in fp.Pads():
        if fp.GetReference() in ("U1", "R3") and p.GetNetname() in SENSOR_INT:
            p.SetNet(net(SENSOR_INT[p.GetNetname()]))

# ------------------------------------------------------------------ outline (UNO shield shape)
pts = [(x, PWR_Y - y) for x, y in
       [(-27.94, -2.54), (38.1, -2.54), (38.1, 0.0), (40.64, 2.54), (40.64, 35.31), (38.1, 37.85),
        (38.1, 49.28), (36.58, 50.8), (-27.94, 50.8)]]
for a, b in zip(pts, pts[1:] + pts[:1]):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(at(*a))
    s.SetEnd(at(*b))
    s.SetLayer(pcbnew.Edge_Cuts)
    s.SetWidth(MM(0.1))
    board.Add(s)


# ------------------------------------------------------------------ silkscreen / fab guides
def line(a, b, layer=pcbnew.F_SilkS, w=0.15):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(at(*a))
    s.SetEnd(at(*b))
    s.SetLayer(layer)
    s.SetWidth(MM(w))
    board.Add(s)


def rect(x0, y0, x1, y1, layer=pcbnew.F_SilkS, dash=1.2, sides="TRBL"):
    import math
    edges = {"T": ((x0, y0), (x1, y0)), "R": ((x1, y0), (x1, y1)), "B": ((x1, y1), (x0, y1)), "L": ((x0, y1), (x0, y0))}
    for a, b in [edges[k] for k in sides]:
        L = math.dist(a, b)
        n = max(1, int(L / dash))
        for i in range(0, n, 2):
            t0, t1 = i / n, min(1, (i + 1) / n)
            line((a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                 (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1), layer)


def circle(c, r, layer=pcbnew.F_SilkS, w=0.15):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_CIRCLE)
    s.SetCenter(at(*c))
    s.SetEnd(at(c[0] + r, c[1]))
    s.SetLayer(layer)
    s.SetWidth(MM(w))
    board.Add(s)


def text(t, x, y, size=1.0, rot=0, layer=pcbnew.F_SilkS, bold=False):
    tx = pcbnew.PCB_TEXT(board)
    tx.SetText(t)
    tx.SetPosition(at(x, y))
    tx.SetLayer(layer)
    tx.SetTextSize(pcbnew.VECTOR2I(MM(size), MM(size)))
    tx.SetTextThickness(MM(max(0.16, size * (0.2 if bold else 0.15))))
    if rot:
        tx.SetTextAngleDegrees(rot)
    if layer == pcbnew.B_SilkS:
        tx.SetMirrored(True)
    board.Add(tx)


circle(TSL, 9.5)                                    # where the light tube seals
text("TSL2591", TSL[0], TSL[1] - 6.5, 1.0)
text("tube seat", TSL[0], TSL[1] + 6.5, 0.8)
MLXC = (MLX[0] + 2.54, MLX[1])
text("MLX90614", MLXC[0], MLXC[1] - 6.0, 0.8)
# MLX pin names beside each pad (check the tab against the datasheet's pin drawing)
for (dx, dy), nm in [((-4.3, 0), "SCL"), ((2.54, 4.1), "SDA"), ((8.9, 0), "VDD"), ((2.54, -4.1), "VSS")]:
    text(nm, MLX[0] + dx, MLX[1] + dy, 0.8)
# LSM9DS1 module (lies face up on its sockets) and its pin names
rect(IMU0[0], IMU0[1] - 20.32, IMU0[0] + 33.02, IMU0[1])
text("LSM9DS1 (Adafruit 3387), face up", IMU0[0] + 16.5, IMU0[1] - 9.6, 0.8)
for k, nm in enumerate(["SDOM", "SDOAG", "CSM", "CSAG", "SDA", "SCL", "GND", "3V3", "VIN"]):
    text(nm, IMU0[0] + 6.35 + 2.54 * k, IMU0[1] - 6.0, 0.8, rot=90)
for k, nm in enumerate(["DEN", "INT2", "INT1", "DRDY", "INTM"]):
    text(nm, IMU0[0] + 11.43 + 2.54 * k, IMU0[1] - 13.6, 0.8, rot=90)
text("Qwiic", 37.3, 17.1, 0.8)
text("Qwiic", -20.2, 9.4, 0.8, rot=90)                    # J13, under the module
text("Qwiic", -24.6, 7.6, 0.8, layer=pcbnew.B_SilkS)     # and on the back, seen with the module on
# GPS
text("NEO-M8N GPS", NEO[0], NEO[1] - 9.6, 0.8)
text("GPS ANT (SMA)", -22.8, RFY + 4.5, 0.8)
text("ANT PWR", -23.6, RFY - 8.6, 0.8)
text("CELL + -", 0.3, 40.4, 0.8)
text("BMP581", BMP[0], BMP[1] + 2.4, 0.8)
for i, nm in enumerate(["3V3", "GND", "SDA", "SCL"]):
    text(nm, 14.0 + 2.54 * i, 30.0, 0.8, rot=90)
text("I2C", 17.8, 25.0, 0.8)
text("pull-ups", 25.5, 23.9, 0.8)
for x, a, b in [(32.2, "TSL", "D3"), (28.4, "IMU", "D4"), (24.6, "BMP", "D5")]:
    text(a, x, 42.1, 0.8)
    text(b, x, 43.2, 0.8)
text("INT", 21.2, 45.2, 0.8)
text("SQM daughter board v3", 11.5, 45.4, 0.8, bold=True)
text("SQM daughter board v3", -10.0, 28.0, 1.4, layer=pcbnew.B_SilkS, bold=True)
text("github.com/bluecough/sqm-meter", -10.0, 30.5, 0.8, layer=pcbnew.B_SilkS)
text("TSL2591 NEO-M8N BMP581 MLX90614", -10.0, 32.3, 0.8, layer=pcbnew.B_SilkS)

# references: keep them on the small parts, hide where a label already says what it is
for fp in board.GetFootprints():
    if fp.GetReference() in ("U1", "U2", "U3", "U4", "J3", "J4", "J13", "J5", "J6", "J7", "J8", "JP3", "JP4", "JP5", "JP6", "R1", "R2", "C9", "C10", "L1", "R4",
                              "C5", "C6", "C7", "C8", "D1"):
        fp.Reference().SetVisible(False)

# ------------------------------------------------------------------ antenna line (fixed, before autorouting)
# SMA -> (27 nH bias tap) -> 47 pF -> NEO-M8N RF_IN, straight and 0.8 mm wide. It's a few mm long,
# well under a tenth of a wavelength at 1.575 GHz, so its exact impedance barely matters.
def pad(ref, num):
    return [p for p in board.FindFootprintByReference(ref).Pads() if p.GetNumber() == num][0]


for netname, (ra, na), (rb, nb) in [("RF_ANT", ("J5", "1"), ("C9", "1")), ("RF_IN", ("C9", "2"), ("U4", "11"))]:
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(pad(ra, na).GetPosition()); t.SetEnd(pad(rb, nb).GetPosition())
    t.SetWidth(MM(0.8)); t.SetLayer(pcbnew.F_Cu); t.SetNet(net(netname)); t.SetLocked(True)
    board.Add(t)
c9 = pad("C9", "1").GetPosition()
for dy in (-1.5, 1.6):                              # ground stitching either side of the line
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(pcbnew.VECTOR2I(c9.x - MM(0.4), c9.y + MM(dy)))
    v.SetWidth(MM(0.6)); v.SetDrill(MM(0.3)); v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    v.SetNet(net("GND")); v.SetLocked(True)
    board.Add(v)



def keepout(x0, y0, x1, y1, layers, vias=True):
    """No tracks (and optionally no vias) here; ground pour still allowed."""
    for layer in layers:
        z = pcbnew.ZONE(board)
        z.SetIsRuleArea(True)
        z.SetLayer(layer)
        z.SetDoNotAllowTracks(True)
        z.SetDoNotAllowVias(vias)
        z.SetDoNotAllowPads(False)
        z.SetDoNotAllowFootprints(False)
        z.SetDoNotAllowCopperPour(False)
        o = z.Outline()
        o.NewOutline()
        for px, py in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]:
            o.Append(MM(px + OFF[0]), MM(py + OFF[1]))
        board.Add(z)


# u-blox: keep signals out from under the module (ground there instead), and keep the bottom
# layer under the antenna line solid ground.
keepout(NEO[0] - 4.9, NEO[1] - 8.0, NEO[0] + 4.9, NEO[1] + 8.0, [pcbnew.F_Cu])
keepout(-27.6, RFY - 3.6, NEO[0] - 4.9, RFY + 3.6, [pcbnew.B_Cu], vias=False)
# the autorouter doesn't keep the board-edge clearance on its own: no tracks along the long right edge
keepout(40.2, 13.0, 40.7, 45.7, [pcbnew.F_Cu, pcbnew.B_Cu])

out = sys.argv[1] if len(sys.argv) > 1 else "sqm-shield.kicad_pcb"
board.Save(out)
print("saved", out, len(board.GetFootprints()), "footprints", len(nets), "nets")
