#!/usr/bin/env python3
"""
SQM enclosure for an Arduino UNO Q (ABX00173, 4 GB): TSL2591 with a baffled
field-of-view tube, and a vented, thermally separated pod for a Modulino Thermo.

Parts (all print without supports in the orientation they are exported):
  base.stl      - box, standoffs, USB-C window, Modulino pod, mounting ears
  thermo_panel.stl - louvered pod front panel the Modulino Thermo screws to
  lid.stl       - lid with lip and TSL2591 header slot (exported upside down)
  fov_tube.stl  - TSL2591 holder + baffled tube + window seat + dew shield

Units: mm.  Requires:  pip install manifold3d trimesh numpy
Run:     python3 sqm_case.py   (writes STLs next to this script)

Coordinates (base): origin = inner floor corner. X runs along the board's long
edge (USB-C wall at x=0), Y across it, Z up.
"""
import math, os
import numpy as np
from manifold3d import Manifold, CrossSection
import trimesh

SEG = 96
OUT = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- parameters
W      = 2.4      # wall thickness
F      = 2.4      # floor thickness
CLR    = 0.3      # general fit clearance

# Arduino UNO Q: UNO form factor, same 4 x 3.2 mm holes as the UNO R3
BRD_L, BRD_W, PCB_T = 68.58, 53.34, 1.6
BRD_HOLES = [(13.97, 2.54), (15.24, 50.80), (66.04, 7.62), (66.04, 35.56)]
STANDOFF_H = 4.0          # PCB underside above floor (bottom-side parts < 2 mm)
STANDOFF_PILOT = 2.6      # M3 self-tapping (use 2.2 for M2.5)
# NEO-7M GPS (generic SMA board, ~35 x 25 mm) in a bay on the -Y side of the
# UNO Q, SMA jack facing +X into the box. The helix antenna (~27.5 x 60 mm,
# SMA at its base) stands on the lid on an SMA-female bulkhead; a short
# RG316 pigtail (bulkhead female -> SMA male) runs down to the module.
GPS_L, GPS_W = 36.0, 26.0         # board length (X, SMA end at +X) and width (Y)
GPS_PCB_T = 1.6
GPS_SO_H = 4.0                    # board underside above floor
GPS_X0 = 3.0                      # header-end board edge from the -X inner wall
GPS_BAY = GPS_W + 3.5             # bay width added to the box
ANT_X, ANT_Y = 62.0, 12.0         # antenna / bulkhead position (box coords)
ANT_D = 27.5                      # antenna body diameter (for clearance checks)
ANT_H = 60.0                      # antenna height above the lid
ANT_HOLE = 6.6                    # SMA bulkhead thread is 1/4-36 (6.35 mm)

BX, BY = 1.5, 2.5 + GPS_BAY       # UNO Q offset from inner walls (x = USB-C wall gap)

# USB-C (relative to board origin). Datasheet drawing suggests ~38.5 mm.
# VERIFY with calipers before printing.
USBC_YC = 38.5
USBC_WIN_W, USBC_WIN_H = 14.0, 8.0   # window big enough for a plug's overmould
USBC_ZC = PCB_T + 1.65               # receptacle centre above PCB underside

IX = BX + BRD_L + 2.5     # inner length
IY = BY + BRD_W + 2.5     # inner width
IH = 32.0                 # inner height (8.5 mm headers + Dupont plugs + bend)

LUG_R, LUG_OFF = 4.0, 1.0 # corner screw lugs (outside the walls)

# Lid
LID_T  = 3.0
LIP_H, LIP_T = 4.0, 1.6

# TSL2591 breakout (Adafruit #1980 listing: 19 x 16 mm). Measure yours.
TSL_BW, TSL_BH = 19.0, 16.0          # board size: X, Y
TSL_CHIP_DX, TSL_CHIP_DY = 0.0, 1.5  # chip centre offset from board centre
TSL_PIN_ROW_INSET = 1.4              # header row centre from the -Y board edge
TSL_PIN_ROW_LEN  = 16.0
TSL_RELIEF = 2.6                     # clearance above board top for components

# Field of view
FOV_DEG   = 20.0      # full angle (Unihedron SQM-L is ~20 deg FWHM)
TUBE_L    = 45.0      # sensor aperture -> field stop distance
R_SENSOR  = 1.25      # aperture radius just above the chip
TUBE_BORE = 10.5      # bore radius between baffles
TUBE_RO   = 16.0      # tube outer radius
N_BAFFLES = 5
WINDOW_D, WINDOW_T = 25.4, 2.2   # 25 mm IR-cut filter / glass window seat
DEW_SHIELD = 15.0     # straight hood above the window
DRAIN_W   = 2.5       # width of the 4 drain slots at window level

# Window retention: TPU gasket under the glass, screw-in retaining ring on top
# (presses on 8 pads so water can still reach the drain slots).
GLASS_T    = 0.5      # your glass thickness
# Gasket: thin base + raised bead under the ring's pads. A bead compresses
# even in hard AMS-compatible TPU (~68D), where a flat washer barely gives.
GASKET_BASE = 0.4     # flat base thickness
GASKET_BEAD = 0.6     # bead height above the base (expect ~0.2-0.3 squash)
GASKET_T   = GASKET_BASE + GASKET_BEAD   # uncompressed stack height
GASKET_ID  = 17.0     # > field-stop opening (15.9 mm)
HOOD_RO    = 17.5     # hood outer radius (thicker for the internal thread)
HOOD_BORE_R = WINDOW_D / 2 + 0.8   # hood bore = thread minor radius
THREAD_P   = 2.0      # thread pitch (right-hand)
THREAD_H   = 1.0      # thread depth (radial)
THREAD_CLR = 0.35     # radial clearance, ring vs hood
RING_H     = 5.0      # retaining ring height
RING_ID    = 20.5     # clears the beam (needs > ~19 mm at that height)
PAD_H      = 1.4      # pad length below the ring body
PAD_R0, PAD_R1 = 10.6, 12.3
N_PADS     = 8
FLANGE_R, FLANGE_T = 25.0, 6.0
BOLT_R, BOLT_D = 20.0, 3.4       # 4x M3 tube -> lid

# Modulino Thermo (ABX00103): 41 x 25.36 x 1.6 mm, 4x 3.2 mm holes on a
# 32 x 16 mm pattern (assumed centred), Qwiic on both short edges.
# It screws to a removable louvered front panel on a vented pod off the +X
# wall. The pod stands POD_GAP off the box and joins it only through the roof
# bridge and the cable sleeve, so the UNO Q's heat doesn't conduct into it.
MOD_L, MOD_H = 41.0, 25.36       # board along Y, along Z
MOD_HOLES = [(sx * 16.0, sz * 8.0) for sx in (-1, 1) for sz in (-1, 1)]
MOD_BOSS_H, MOD_BOSS_R, MOD_PILOT = 5.0, 3.0, 2.6   # M3 self-tapping, or M2.5 + nut
POD_GAP = 6.0                    # clears the corner lugs
POD_W = 2.4                      # side walls
POD_BACK = 5.0                   # back wall (takes the panel's roof screws)
POD_IN_X = 16.0                  # back wall -> panel inner face
POD_IN_Y = 63.0                  # room for a Qwiic plug + bend at either end
POD_TOP = IH + LID_T             # flush with the lid top
PANEL_T = 2.4                    # panel front and roof thickness
SLEEVE_HOLE = 8.0                # Qwiic plug passes through, then seal


# ---------------------------------------------------------------- helpers
def box(x0, y0, z0, x1, y1, z1):
    return Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])

def cyl(x, y, z0, z1, r, r2=None):
    return Manifold.cylinder(z1 - z0, r, r if r2 is None else r2, SEG).translate([x, y, z0])

def xcyl(x0, x1, y, z, r):
    return Manifold.cylinder(x1 - x0, r, r, SEG).rotate([0, 90, 0]).translate([x0, y, z])

def thread(r_minor, r_major, pitch, height, n=120):
    """Right-hand single-start thread solid (60-ish degree flanks with flats)
    made by twisting a cross-section whose radius follows the thread profile."""
    def prof(u):
        u %= 1.0
        if u < 0.1 or u >= 0.9:
            return 0.0
        if u < 0.45:
            return (u - 0.1) / 0.35
        if u < 0.55:
            return 1.0
        return (0.9 - u) / 0.35
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        r = r_minor + (r_major - r_minor) * prof(i / n)
        pts.append((r * math.cos(a), r * math.sin(a)))
    turns = height / pitch
    return Manifold.extrude(CrossSection(pts), height, int(turns * 24), 360.0 * turns)

def union(parts):
    out = parts[0]
    for p in parts[1:]:
        out = out + p
    return out

def save(m, name):
    mesh = m.to_mesh()
    tm = trimesh.Trimesh(vertices=np.asarray(mesh.vert_properties)[:, :3],
                         faces=np.asarray(mesh.tri_verts), process=True)
    tm.export(os.path.join(OUT, name))
    return tm

LUGS = [(-W - LUG_OFF, -W - LUG_OFF), (IX + W + LUG_OFF, -W - LUG_OFF),
        (-W - LUG_OFF, IY + W + LUG_OFF), (IX + W + LUG_OFF, IY + W + LUG_OFF)]
TUBE_C = (IX / 2, IY / 2)                         # tube axis = chip position
BOLTS = [(TUBE_C[0] + BOLT_R * math.cos(math.radians(a)),
          TUBE_C[1] + BOLT_R * math.sin(math.radians(a))) for a in (45, 135, 225, 315)]
PCB_TOP_Z = STANDOFF_H + PCB_T
POD_X0 = IX + W + POD_GAP                         # pod back wall, box side
POD_XI = POD_X0 + POD_BACK                        # pod cavity start
POD_PF = POD_XI + POD_IN_X                        # panel inner face
POD_Y0 = IY / 2 - POD_IN_Y / 2
ROOF_Z0 = POD_TOP - PANEL_T                       # top of pod walls / underside of roof
MOD_ZC = (-F + ROOF_Z0) / 2                       # Modulino board centre height
WIRE_Z = ROOF_Z0 - 8.0
PANEL_SCREWS = [(POD_X0 + POD_BACK / 2, IY / 2 + s * 20.0) for s in (-1, 1)]


# ---------------------------------------------------------------- base
def make_base():
    shell = box(-W, -W, -F, IX + W, IY + W, IH)
    shell = shell + union([cyl(x, y, -F, IH, LUG_R) for x, y in LUGS])
    ears = []
    for xc in (IX * 0.28, IX * 0.72):
        ears.append(box(xc - 7, -W - 11, -F, xc + 7, -W, -F + 3.5))
        ears.append(box(xc - 7, IY + W, -F, xc + 7, IY + W + 11, -F + 3.5))
    shell = shell + union(ears)

    # Modulino pod: back wall + side walls standing on the bed; open front,
    # top (both covered by the L-shaped panel) and bottom. Joined to the box
    # only by a short bridge (clear of the corner lugs) and the cable sleeve.
    y0, y1 = POD_Y0 - POD_W, POD_Y0 + POD_IN_Y + POD_W
    rail_x0 = POD_PF + PANEL_T + 0.3
    front = rail_x0 + 2.0
    pod = union([
        box(POD_X0, y0, -F, POD_XI, y1, ROOF_Z0),                          # back wall
        box(POD_X0, y0, -F, front, POD_Y0, ROOF_Z0),                       # side walls
        box(POD_X0, POD_Y0 + POD_IN_Y, -F, front, y1, ROOF_Z0),
        box(rail_x0, POD_Y0 - 0.01, -F, front, POD_Y0 + POD_IN_Y + 0.01, -F + 4.0),  # panel rail
        box(IX + W - 0.01, 2.0, IH - 3.0, POD_X0 + 0.01, IY - 2.0, IH - 0.1),  # top bridge
        xcyl(IX + W - 0.01, POD_X0 + 0.01, IY / 2, WIRE_Z, SLEEVE_HOLE / 2 + 2.0),  # sleeve
    ])
    shell = shell + pod

    cut = [box(0, 0, 0, IX, IY, IH + 1)]                       # cavity
    cut += [cyl(x, y, -F + 4, IH + 1, STANDOFF_PILOT / 2) for x, y in LUGS]
    for xc in (IX * 0.28, IX * 0.72):                          # ear holes
        cut += [cyl(xc, -W - 5.5, -F - 1, 5, 2.25), cyl(xc, IY + W + 5.5, -F - 1, 5, 2.25)]
    # USB-C window
    zc = STANDOFF_H + USBC_ZC
    cut.append(box(-W - 1, BY + USBC_YC - USBC_WIN_W / 2, zc - USBC_WIN_H / 2,
                   1, BY + USBC_YC + USBC_WIN_W / 2, zc + USBC_WIN_H / 2))
    # side-wall louvres, plus drain/air notches at the bottom
    z = 1.0
    while z + 1.6 < ROOF_Z0 - 1.5:
        cut.append(box(POD_XI + 1.5, y0 - 1, z, POD_PF - 1.5, y1 + 1, z + 1.6))
        z += 3.6
    cut.append(box(POD_XI + 2.0, y0 - 1, -F - 1, POD_PF - 2.0, y1 + 1, -F + 1.5))
    # cable hole box -> pod (Qwiic plug passes through; seal with foam/putty)
    cut.append(xcyl(IX - 1, POD_XI + 0.5, IY / 2, WIRE_Z, SLEEVE_HOLE / 2))
    # pilot holes in the back-wall top for the panel's roof screws
    cut += [cyl(x, y, ROOF_Z0 - 8.0, ROOF_Z0 + 1, MOD_PILOT / 2) for x, y in PANEL_SCREWS]
    base = shell - union(cut)

    so = []
    # GPS cradle: side rails with ledges under the long edges, corner stops at
    # both ends (kept clear of the header pins and the SMA jack). Board drops
    # in; a strip of double-sided foam tape on the ledges holds it.
    gy0 = 1.5
    gx0, gx1 = GPS_X0, GPS_X0 + GPS_L
    lip = GPS_SO_H + 2.0
    for ya, yb in ((gy0 - 1.6 - CLR, gy0 - CLR), (gy0 + GPS_W + CLR, gy0 + GPS_W + 1.6 + CLR)):
        so.append(box(gx0, ya, -0.01, gx1, yb, lip))                                    # rails
    so.append(box(gx0 + 4.0, gy0 - CLR - 0.01, -0.01, gx1 - 4.0, gy0 + 1.5, GPS_SO_H))  # ledges
    so.append(box(gx0 + 4.0, gy0 + GPS_W - 1.5, -0.01, gx1 - 4.0, gy0 + GPS_W + CLR + 0.01, GPS_SO_H))
    for xa, xb in ((gx0 - CLR - 1.6, gx0 - CLR), (gx1 + CLR, gx1 + CLR + 1.6)):        # end stops
        for ya, yb in ((gy0 - 1.6 - CLR, gy0 + 3.0), (gy0 + GPS_W - 3.0, gy0 + GPS_W + 1.6 + CLR)):
            so.append(box(xa, ya, -0.01, xb, yb, lip))
    for hx, hy in BRD_HOLES:
        so.append(cyl(BX + hx, BY + hy, -0.01, STANDOFF_H, 3.0)
                  - cyl(BX + hx, BY + hy, 0.5, STANDOFF_H + 1, STANDOFF_PILOT / 2))
    return base + union(so)


# ---------------------------------------------------------------- Modulino panel
def make_panel():
    """L-shaped louvered front panel + roof carrying the Modulino Thermo.
    Modelled in assembly position; it drops in from above with its bottom edge
    behind the base's rail, and the roof screws into the pod's back wall
    (2x M3 self-tapping)."""
    ya, yb = POD_Y0 + 0.3, POD_Y0 + POD_IN_Y - 0.3
    y0, y1 = POD_Y0 - POD_W, POD_Y0 + POD_IN_Y + POD_W
    x0, x1 = POD_PF, POD_PF + PANEL_T
    panel = box(x0, ya, -F + 0.3, x1, yb, POD_TOP)                          # front
    panel = panel + box(POD_X0, y0, ROOF_Z0 + 0.1, x1, y1, POD_TOP)          # roof
    cut = [cyl(x, y, ROOF_Z0 - 1, POD_TOP + 1, 1.7) for x, y in PANEL_SCREWS]
    rows = [MOD_ZC - 8.0, MOD_ZC + 8.0]
    z = 1.0
    while z + 1.6 < ROOF_Z0 - 1.0:
        if all(abs(z + 0.8 - r) > MOD_BOSS_R + 1.5 for r in rows):
            cut.append(box(x0 - 1, ya + 4.0, z, x1 + 1, yb - 4.0, z + 1.6))
        z += 3.6
    panel = panel - union(cut)
    bosses = []
    for hy, hz in MOD_HOLES:
        y, zz = IY / 2 + hy, MOD_ZC + hz
        b = Manifold.cylinder(MOD_BOSS_H, MOD_BOSS_R, MOD_BOSS_R, SEG).rotate([0, -90, 0])
        p = Manifold.cylinder(MOD_BOSS_H + 1.0, MOD_PILOT / 2, MOD_PILOT / 2, SEG).rotate([0, -90, 0])
        bosses.append(b.translate([x0 + 0.01, y, zz]) - p.translate([x0 + 1.0, y, zz]))
    return panel + union(bosses)


# ---------------------------------------------------------------- lid
def make_lid():
    """Modelled in assembly position (bottom face at z = IH); flipped for printing."""
    plate = box(-W, -W, IH, IX + W, IY + W, IH + LID_T)
    plate = plate + union([cyl(x, y, IH, IH + LID_T, LUG_R) for x, y in LUGS])
    o = CLR
    lip = (box(o, o, IH - LIP_H, IX - o, IY - o, IH + 0.01)
           - box(o + LIP_T, o + LIP_T, IH - LIP_H - 1, IX - o - LIP_T, IY - o - LIP_T, IH + 1))
    lid = plate + lip
    cut = [cyl(x, y, IH - 1, IH + LID_T + 1, 1.7) for x, y in LUGS]
    cut += [cyl(x, y, IH - LIP_H - 1, IH + LID_T + 1, BOLT_D / 2) for x, y in BOLTS]
    bcx, bcy = TUBE_C[0] - TSL_CHIP_DX, TUBE_C[1] - TSL_CHIP_DY
    py = bcy - TSL_BH / 2 + TSL_PIN_ROW_INSET
    cut.append(box(bcx - TSL_PIN_ROW_LEN / 2, py - 1.8, IH - 1,
                   bcx + TSL_PIN_ROW_LEN / 2, py + 1.8, IH + LID_T + 1))
    cut.append(cyl(ANT_X, ANT_Y, IH - 1, IH + LID_T + 1, ANT_HOLE / 2))   # SMA bulkhead
    return lid - union(cut)


# ---------------------------------------------------------------- FOV tube
def tube_geometry():
    r_top = TUBE_L * math.tan(math.radians(FOV_DEG / 2))
    z0 = FLANGE_T
    return r_top, z0, z0 + TUBE_L

def make_tube():
    """Local coords: tube axis at x=y=0, flange underside (sits on lid) at z=0."""
    r_top, z0, zf = tube_geometry()
    z_win = zf + WINDOW_T
    z_top = z_win + DEW_SHIELD
    body = cyl(0, 0, 0, FLANGE_T, FLANGE_R) + cyl(0, 0, 0, z_top, TUBE_RO)
    # thicker hood for the internal thread, with a 45-degree transition
    zc = zf - 3.0
    body = body + cyl(0, 0, zc - (HOOD_RO - TUBE_RO), zc, TUBE_RO, HOOD_RO) + cyl(0, 0, zc, z_top, HOOD_RO)

    cut = []
    bcx, bcy = -TSL_CHIP_DX, -TSL_CHIP_DY
    cut.append(box(bcx - TSL_BW / 2 - CLR, bcy - TSL_BH / 2 - CLR, -1,
                   bcx + TSL_BW / 2 + CLR, bcy + TSL_BH / 2 + CLR, PCB_T))
    cut.append(box(bcx - TSL_BW / 2 + 1.0, bcy - TSL_BH / 2 + 1.0, 0,
                   bcx + TSL_BW / 2 - 1.0, bcy + TSL_BH / 2 - 1.0, PCB_T + TSL_RELIEF))
    cut.append(cyl(0, 0, 0, z0 + 0.01, R_SENSOR))
    cut.append(cyl(0, 0, z0, zf, TUBE_BORE))
    cut.append(cyl(0, 0, zf, z_win + 0.01, WINDOW_D / 2))
    cut.append(cyl(0, 0, z_win, z_top + 1, HOOD_BORE_R))
    # internal thread for the retaining ring, full height of the hood,
    # with a lead-in chamfer at the rim
    cut.append(thread(HOOD_BORE_R, HOOD_BORE_R + THREAD_H, THREAD_P, z_top + 1 - z_win).translate([0, 0, z_win]))
    cut.append(cyl(0, 0, z_top - 1.0, z_top + 0.01, HOOD_BORE_R, HOOD_BORE_R + THREAD_H + 0.6))
    cut += [cyl(x - TUBE_C[0], y - TUBE_C[1], -1, FLANGE_T + 1, BOLT_D / 2) for x, y in BOLTS]
    # drain slots: the hood above the window would otherwise hold rain.
    # Bottom sits at the gasket top so water on the glass runs out.
    for a in (45, 135, 225, 315):
        cut.append(box(WINDOW_D / 2 - 1.0, -DRAIN_W / 2, zf + min(GASKET_T, 0.8),
                       HOOD_RO + 1.0, DRAIN_W / 2, z_win + 1.5).rotate([0, 0, a]))
    tube = body - union(cut)

    def ring(z_t, r_in):      # flat top, 45-degree underside
        drop = TUBE_BORE - r_in
        zb = z_t - drop - 0.6
        return (cyl(0, 0, zb, z_t, TUBE_BORE + 0.01)
                - cyl(0, 0, zb - 0.01, z_t - 0.6, TUBE_BORE + 0.01, r_in)
                - cyl(0, 0, zb - 1, z_t + 1, r_in))
    rings = []
    for i in range(1, N_BAFFLES + 1):
        zr = TUBE_L * i / (N_BAFFLES + 1)
        env = R_SENSOR + (r_top - R_SENSOR) * zr / TUBE_L + 0.4
        rings.append(ring(z0 + zr, env))
    rings.append(ring(zf, r_top))
    return tube + union(rings)


# ---------------------------------------------------------------- window retention
def ring_seat_z():
    """Height of the retaining ring's body bottom when it is tight on the glass."""
    _, _, zf = tube_geometry()
    return zf + GASKET_T + GLASS_T + PAD_H

def make_retainer():
    """Screw-in retaining ring, local coords: body bottom at z=0, pads below."""
    r_maj = HOOD_BORE_R + THREAD_H - THREAD_CLR
    r_min = HOOD_BORE_R - THREAD_CLR
    body = thread(r_min, r_maj, THREAD_P, RING_H)
    ch = 0.7                                   # chamfer thread ends for an easy start
    env = (cyl(0, 0, 0, ch, r_min + 0.1, r_maj + 0.05) + cyl(0, 0, ch, RING_H - ch, r_maj + 0.05)
           + cyl(0, 0, RING_H - ch, RING_H, r_maj + 0.05, r_min + 0.1))
    ring = (body ^ env) - cyl(0, 0, -1, RING_H + 1, RING_ID / 2)
    # two notches on top for the key
    for a in (0, 180):
        ring = ring - box(RING_ID / 2 - 0.5, -1.5, RING_H - 1.5, r_min - 0.6, 1.5, RING_H + 1).rotate([0, 0, a])
    # pads that press the glass (gaps between them let water out)
    rp = (PAD_R0 + PAD_R1) / 2
    pads = [cyl(rp * math.cos(math.radians(a)), rp * math.sin(math.radians(a)), -PAD_H, 0.01,
                (PAD_R1 - PAD_R0) / 2) for a in np.arange(0, 360, 360 / N_PADS) + 22.5]
    return ring + union(pads)

def make_gasket():
    """Flat ring with a trapezoid bead directly under the retaining-ring pads."""
    base = cyl(0, 0, 0, GASKET_BASE, WINDOW_D / 2 - 0.2) - cyl(0, 0, -1, GASKET_BASE + 1, GASKET_ID / 2)
    rp = (PAD_R0 + PAD_R1) / 2
    z0, z1 = GASKET_BASE - 0.01, GASKET_T
    bead = (cyl(0, 0, z0, z1, rp + 0.8, rp + 0.3)
            - cyl(0, 0, z0 - 0.01, z1 + 0.01, rp - 0.8, rp - 0.3))
    return base + bead

def make_key():
    """Key for the retaining ring, printed knob-down. Tabs engage the ring notches."""
    knob_h, shaft_l = 8.0, 26.0
    r_shaft = HOOD_BORE_R - 0.9
    knob = cyl(0, 0, 0, knob_h, 18.0)
    for a in range(0, 360, 30):                # grip flutes
        knob = knob - cyl(19.0 * math.cos(math.radians(a)), 19.0 * math.sin(math.radians(a)), -1, knob_h + 1, 2.2)
    shaft = cyl(0, 0, knob_h - 0.01, knob_h + shaft_l, r_shaft)
    key = (knob + shaft) - cyl(0, 0, -1, knob_h + shaft_l + 1, 9.0)
    zt = knob_h + shaft_l
    for a in (0, 180):
        key = key + box(RING_ID / 2 - 0.2, -1.2, zt - 0.01, r_shaft - 0.2, 1.2, zt + 1.3).rotate([0, 0, a])
    return key


# ---------------------------------------------------------------- run
if __name__ == "__main__":
    base, lid, tube = make_base(), make_lid(), make_tube()
    save(base, "base.stl")
    save(lid.mirror([0, 0, 1]).translate([0, 0, IH + LID_T]), "lid.stl")
    save(tube, "fov_tube.stl")
    # retaining ring printed upside down (notched top on the bed, pads up)
    save(make_retainer().mirror([0, 0, 1]).translate([0, 0, RING_H]), "window_ring.stl")
    save(make_gasket(), "window_gasket_TPU.stl")
    save(make_key(), "window_ring_key.stl")
    # panel printed outer face down: rotate so +X (outer face) becomes the bed
    panel = make_panel().rotate([0, 90, 0])
    save(panel.translate([0, 0, -panel.bounding_box()[2]]), "thermo_panel.stl")
    r_top, z0, zf = tube_geometry()
    print(f"inner box {IX:.1f} x {IY:.1f} x {IH:.1f} mm")
    print(f"outer (excl. pod/lugs/ears) {IX+2*W:.1f} x {IY+2*W:.1f} x {IH+F+LID_T:.1f} mm")
    print(f"field stop radius {r_top:.2f} mm -> FOV {FOV_DEG:.0f} deg, "
          f"full vignetting at {2*math.degrees(math.atan((r_top+R_SENSOR)/TUBE_L)):.1f} deg")
