#!/usr/bin/env python3
"""SQM daughter board for the Arduino UNO Q: generates pcb/sqm-shield.kicad_pcb (unrouted).

Coordinates below are in the UNO footprint's own frame (mm): y = 0 is the power/analog header
row, y = 48.26 the digital header row, x runs from the USB edge (-27.94) to the far edge (40.64).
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
uno = place("Module", "Arduino_UNO_R3_WithMountingHoles", "A1", "UNO Q headers", 0, 0, pads={
    "4": "+3V3", "5": "+5V", "6": "GND", "7": "GND", "29": "GND",
    "15": "GPS_TX", "16": "GPS_RX", "17": "GPS_PPS",
    "18": "TSL_INT", "19": "ACC_INT", "20": "BMP_INT",
    "31": "SDA", "32": "SCL",
    # A4/A5 (13/14) are a separate I2C bus on the UNO Q (not tied to SDA/SCL as on an R3): left open
})
uno.Reference().SetVisible(False)
for g in uno.GraphicalItems():                      # its courtyard covers the whole board
    if g.GetLayer() == pcbnew.F_CrtYd:
        g.SetLayer(pcbnew.F_Fab)

# ------------------------------------------------------------------ TSL2591 (chip, under the FOV tube)
TSL = (24.0, 12.0)
place("OptoDevice", "AMS_TSL25911FN", "U1", "TSL25911FN", *TSL, rot=90, pads={
    "1": "SCL", "2": "TSL_INT", "3": "GND", "5": "+3V3", "6": "SDA"})
place("Capacitor_SMD", "C_0603_1608Metric", "C1", "1uF", TSL[0] - 3.2, TSL[1], rot=90,
      pads={"1": "+3V3", "2": "GND"})
place("Resistor_SMD", "R_0603_1608Metric", "R3", "10k", 31.0, 24.5, rot=0,
      pads={"1": "+3V3", "2": "TSL_INT"})

# ------------------------------------------------------------------ LIS3DH accelerometer (I2C 0x18)
ACC = (5.0, 13.0)
place("Package_LGA", "LGA-16_3x3mm_P0.5mm_LayoutBorder3x5y", "U2", "LIS3DHTR", *ACC, pads={
    "1": "+3V3", "14": "+3V3", "8": "+3V3",           # VDD_IO, VDD, CS high = I2C
    "5": "GND", "10": "GND", "12": "GND", "7": "GND",  # SA0 low = 0x18
    "4": "SCL", "6": "SDA", "11": "ACC_INT"})
place("Capacitor_SMD", "C_0603_1608Metric", "C2", "100nF", ACC[0] + 3.4, ACC[1] - 2.0, rot=90,
      pads={"1": "+3V3", "2": "GND"})
place("Capacitor_SMD", "C_0603_1608Metric", "C3", "10uF", 7.6, 4.2, rot=0,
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
for i, (ref, nm, x) in enumerate([("JP3", "TSL_INT", 32.2), ("JP4", "ACC_INT", 28.4), ("JP5", "BMP_INT", 24.6)]):
    place("Jumper", "SolderJumper-2_P1.3mm_Open_Pad1.0x1.5mm", ref, nm, x, 45.2, rot=90,
          pads={"1": nm + "_S", "2": nm})
# the sensor side of each interrupt jumper
SENSOR_INT = {"TSL_INT": "TSL_INT_S", "ACC_INT": "ACC_INT_S", "BMP_INT": "BMP_INT_S"}

# ------------------------------------------------------------------ module sockets
# NEO-7M GPS: 1x5 female socket, VCC GND TXD RXD PPS. The module lies face up over the left of the
# board with its header end here and its SMA end towards the USB-C edge; pin 1 (VCC) is the lowest.
place("Connector_PinSocket_2.54mm", "PinSocket_1x05_P2.54mm_Vertical", "J1", "NEO-7M GPS", 10.0, 41.08, rot=180, pads={
    "1": "+3V3", "2": "GND", "3": "GPS_TX", "4": "GPS_RX", "5": "GPS_PPS"})
# Adafruit BMP388 (3966): 1x8 female socket, VIN 3Vo GND SCK SDO SDI CS INT
place("Connector_PinSocket_2.54mm", "PinSocket_1x08_P2.54mm_Vertical", "J2", "BMP388", -6.22, 7.0, rot=-90, pads={
    "1": "+3V3", "3": "GND", "4": "SCL", "6": "SDA", "8": "BMP_INT_S"})
# spare I2C pads for later
place("Connector_PinHeader_2.54mm", "PinHeader_1x04_P2.54mm_Vertical", "J3", "I2C", 14.0, 27.0, rot=90, pads={
    "1": "+3V3", "2": "GND", "3": "SDA", "4": "SCL"})

# rewire the interrupt nets: sensor pins go to the _S side of their jumper
for fp in board.GetFootprints():
    for p in fp.Pads():
        if fp.GetReference() in ("U1", "U2", "R3") and p.GetNetname() in SENSOR_INT:
            p.SetNet(net(SENSOR_INT[p.GetNetname()]))

# ------------------------------------------------------------------ outline (UNO shield shape)
pts = [(-27.94, -2.54), (38.1, -2.54), (38.1, 0.0), (40.64, 2.54), (40.64, 35.31), (38.1, 37.85),
       (38.1, 49.28), (36.58, 50.8), (-27.94, 50.8)]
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
# GPS module footprint (lies flat on its socket) and pin names
rect(-24.6, 23.0, 11.4, 46.9, sides="TBL")      # right side is the socket
text("< SMA end   NEO-7M GPS, face up", -6.6, 24.4, 0.8)
for i, nm in enumerate(["VCC", "GND", "TXD", "RXD", "PPS"]):
    text(nm, 6.9, 41.08 - 2.54 * i, 0.8)
# BMP388 module footprint
rect(-27.81, 4.46, -2.41, 22.24)
text("BMP388 (Adafruit 3966), face up", -15.1, 16.0, 0.8)
for i, nm in enumerate(["VIN", "3Vo", "GND", "SCK", "SDO", "SDI", "CS", "INT"]):
    text(nm, -6.22 - 2.54 * i, 10.2, 0.8, rot=90)
# M2.5 standoff holes under the BMP388's own mounting holes
for i, x in enumerate((-4.95, -25.27)):
    h = place("MountingHole", "MountingHole_2.7mm_M2.5", f"H{i + 1}", "M2.5", x, 19.7)
    h.Reference().SetVisible(False)
text("LIS3DH", ACC[0], ACC[1] + 3.4, 0.8)
for i, nm in enumerate(["3V3", "GND", "SDA", "SCL"]):
    text(nm, 14.0 + 2.54 * i, 30.0, 0.8, rot=90)
text("I2C", 17.8, 25.0, 0.8)
text("pull-ups", 25.5, 25.0, 0.8)
for x, a, b in [(32.2, "TSL", "D3"), (28.4, "ACC", "D4"), (24.6, "BMP", "D5")]:
    text(a, x, 42.1, 0.8)
    text(b, x, 43.2, 0.8)
text("INT", 21.2, 45.2, 0.8)
text("SQM daughter board v1", -9.0, 41.0, 1.0, bold=True)
text("for Arduino UNO Q", -9.0, 42.6, 0.8)
text("SQM daughter board v1", -10.0, 28.0, 1.4, layer=pcbnew.B_SilkS, bold=True)
text("github.com/bluecough/sqm-meter", -10.0, 30.5, 0.8, layer=pcbnew.B_SilkS)
text("TSL2591 NEO-7M BMP388 MLX90614 LIS3DH", -10.0, 32.3, 0.8, layer=pcbnew.B_SilkS)

# references: keep them on the small parts, hide where a label already says what it is
for fp in board.GetFootprints():
    if fp.GetReference() in ("U1", "U2", "U3", "J1", "J2", "J3", "JP3", "JP4", "JP5", "R1", "R2", "C2"):
        fp.Reference().SetVisible(False)

out = sys.argv[1] if len(sys.argv) > 1 else "sqm-shield.kicad_pcb"
board.Save(out)
print("saved", out, len(board.GetFootprints()), "footprints", len(nets), "nets")
