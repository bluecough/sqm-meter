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
GPS_X0 = 6.0                      # header-end board edge from the -X inner wall (clears the corner lug)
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
# TPU boot that seals the USB-C window around the cable's plug (usb_boot_TPU.stl).
# MEASURE the moulded plastic body of YOUR cable's USB-C plug (not the metal tip) and set:
USB_PLUG_W, USB_PLUG_H = 12.0, 6.5   # plug body width and thickness, mm
USB_PLUG_R = 2.0                     # its corner radius (half the thickness for a round-ended plug)
BOOT_GRIP = 0.4                      # boot opening is this much smaller than the plug (squeeze)
BOOT_FIT = -0.8                      # boot neck vs window size: negative = clearance (the flange bead seals;
                                     # TPU prints ~0.5 mm fat, so the barb still catches)
BOOT_WALL = 1.6                      # snout wall
BOOT_SNOUT = 10.0                    # snout length outside the flange (hugs the plug body)
BOOT_FL_W, BOOT_FL_T = 24.0, 1.2     # flange width and edge thickness (height follows from a 45-degree shoulder)
BOOT_BARB = 0.35                     # catch behind the wall's inner face (squeezes through the window)
# TPU rain boot over the tube's twist-lock collar (tube_boot_TPU.stl): grips the lid collar's
# outside, roofs it over at 45 degrees and rises as a chimney round the tube to just under the
# window cap, so the cap overhangs it. The chimney clears the cap lugs at the tube top, so the
# boot slides on from the top.
TBOOT_GRIP = 0.3                     # skirt inner radius this much under the collar's outer radius
TBOOT_WALL = 1.2                     # skirt and roof wall (kept thin: the GPS antenna stands close by)
TBOOT_LUG_CLR = 0.5                  # chimney inner radius over the tube-top cap collar
TBOOT_CHIMNEY_WALL = 1.4             # stays inside the window cap's 20.5 mm radius
TBOOT_CAP_GAP = 0.75                 # chimney top below the window cap's bottom edge
TBOOT_ROOF_CLR = 0.8                 # roof underside clearance over the collar top

IX = BX + BRD_L + 2.5     # inner length
IY = BY + BRD_W + 7.6     # inner width: UNO Q edge clears the +Y corner lugs so it drops straight in
IH = 32.0                 # inner height (8.5 mm headers + Dupont plugs + bend)

# Lid screw lugs, inside the corners. Each starts above the boards on a 45-degree
# corbel growing out of the two corner walls, so it prints without supports.
CORNER_R = 5.0            # outer corner radius of the box and lid (inner = CORNER_R - W)
EAR_X = (IX * 0.28,)       # mounting tabs on the +/-Y walls (the pair nearer the pod was removed)
LUG_R = 4.0               # lug radius
LUG_IN = 3.2              # lug centre from each inner wall
LUG_DEPTH = 13.0          # full-round lug height below the rim (pilot hole lives here)

# Lid
# Lid screws sit in counterbores so the heads are below the lid top and the GPS antenna's
# base sits flat (it overlaps the +X/-Y screw). Fits M3 button heads (ISO 7380: 5.7 x 1.65)
# and low pan heads up to ~2.1 mm. The head bears on the full lug below; only the clearance
# ring at the wall side grazes the air gap above the tongue.
LID_CB_D, LID_CB_DEPTH = 6.2, 2.2
LID_T  = 4.0            # lid prints right side up (no lip); located by a tongue on the base
TONGUE_W, TONGUE_H = 1.2, 2.0   # tongue on the inner edge of the base wall tops
GROOVE_CLR = 0.25               # lid groove clearance around the tongue

# TSL2591 breakout (Adafruit #1980 listing: 19 x 16 mm). Measure yours.
TSL_BW, TSL_BH = 19.0, 16.0          # board size: X, Y
TSL_CHIP_DX, TSL_CHIP_DY = 0.0, 1.5  # chip centre offset from board centre
TSL_PIN_ROW_INSET = 1.4              # header row centre from the -Y board edge
TSL_PIN_ROW_LEN  = 16.0
TSL_RELIEF = 2.6                     # clearance above board top for components
TSL_RELIEF_R = 14.5                  # relief radius at the flange face (covers the board corners)

# Field of view
FOV_DEG   = 20.0      # full angle (Unihedron SQM-L is ~20 deg FWHM)
TUBE_L    = 45.0      # sensor aperture -> field stop distance
R_SENSOR  = 1.25      # aperture radius just above the chip
TUBE_BORE = 10.5      # bore radius between baffles
TUBE_RO   = 16.0      # tube outer radius
N_BAFFLES = 5
GLASS_D    = 20.0     # your window glass diameter
WINDOW_D, WINDOW_T = GLASS_D + 0.4, 2.2   # glass pocket diameter (0.2 mm radial clearance)
DEW_SHIELD = 15.0     # straight hood above the window
DRAIN_W   = 2.5       # width of the 4 drain slots at window level

# Window: the glass sits on a TPU gasket in a shallow pocket at the top of the tube and is
# clamped by a bayonet cap that is also the dew shield. 3 lugs inside the cap drop through gaps
# in a collar round the tube top; a 45-degree clockwise twist carries them under the collar,
# whose ramped underside pulls the cap down so its pads squash the gasket bead under the glass.
GLASS_T    = 1.0      # your glass thickness
# Gasket: thin base + raised bead under the cap's pads. A bead compresses
# even in hard AMS-compatible TPU (~68D), where a flat washer barely gives.
GASKET_BASE = 0.4     # flat base thickness
GASKET_BEAD = 0.6     # bead height above the base
GASKET_T   = GASKET_BASE + GASKET_BEAD   # uncompressed stack height
GASKET_ID  = 16.8     # > field-stop opening (15.9 mm)
RIM_H      = 1.4      # pocket depth above the field stop; the glass top stays above the rim
PAD_H      = 0.8      # pads under the cap plate (the gaps between them drain the glass)
PAD_R0, PAD_R1 = 8.75, 9.9   # on the glass edge, outside the beam
N_PADS     = 8
CAP_PLATE_T = 2.0
DEW_R, DEW_WALL = 13.0, 2.0
CAP_WALL   = 2.2
CAP_DRAIN_W = 3.0
WB_N, WB_LUG_W, WB_GAP_W = 3, 30.0, 36.0     # lugs, lug width / collar gap width (deg)
WB_TWIST, WB_RAMP_DEG = 45.0, 22.0           # clockwise twist to lock; ramp length (deg)
WB_RAMP, WB_CLR = 0.6, 0.25                  # ramp drop; lug-to-collar clearance before it
WB_SQUASH = WB_RAMP - WB_CLR                 # gasket bead squash when locked
WB_COLLAR_R = TUBE_RO + 2.0                  # collar outer radius (lugs engage 1.7 mm)
WB_LUG_IN = TUBE_RO + 0.3                    # lug tip radius
WB_SLEEVE_R = WB_COLLAR_R + 0.3              # cap sleeve inner radius
WB_COLLAR_MIN = 1.2                          # collar thickness at its thinnest
WB_LUG_TIP = 1.5                             # lug height at its tip
FLANGE_R, FLANGE_T = 22.0, 4.5

# Quarter-turn bayonet: 3 tabs on the flange drop through gaps in a collar on the
# lid, then a clockwise twist carries them under the collar's lip. The lip ramps
# down along the twist, pulling the flange onto a TPU gasket (light seal + lock).
BAY_N        = 3
BAY_TAB_W    = 30.0     # tab angular width, deg
BAY_TAB_OUT  = 2.5      # tab radial reach beyond the flange
BAY_C        = 3.5      # tab top height at the flange edge (45-deg top face)
BAY_GAP_W    = 36.0     # entry gap angular width, deg
BAY_TWIST    = 45.0     # clockwise twist to lock, deg
BAY_RAMP_DEG = 22.0     # ramp length past the gap edge, deg
BAY_RAMP     = 0.6      # ramp drop (pulls the flange down this much minus clearance)
BAY_CLR      = 0.25     # tab-to-lip clearance before the ramp
BAY_WALL     = 3.0      # collar wall thickness
BAY_LIP_T    = 1.4      # lip thickness at its inner edge

# TPU gasket under the flange (bead design, like the window gasket)
TG_RIN, TG_ROUT = 15.0, 21.5
TG_BASE, TG_BEAD = 0.4, 0.6     # base sits in a 0.4 mm recess, bead stands 0.6 proud
TG_SQUASH = BAY_RAMP - BAY_CLR + 0.05   # bead compression when locked (stepped ramp adds ~0.03)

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

def thread(r_minor, r_major, pitch, height, n=72):
    """Right-hand single-start thread solid (60-ish degree flanks with flats)
    made by twisting a cross-section whose radius follows the thread profile."""
    def prof(u):
        u %= 1.0
        f = min(0.45, (r_major - r_minor) / pitch)   # flank share of the pitch: 45 degrees
        a = (1.0 - 2 * f) / 4                        # half of each flat
        if u < a or u >= 1 - a:
            return 0.0
        if u < a + f:
            return (u - a) / f
        if u < 1 - a - f:
            return 1.0
        return (1 - a - u) / f
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        r = r_minor + (r_major - r_minor) * prof(i / n)
        pts.append((r * math.cos(a), r * math.sin(a)))
    turns = height / pitch
    # one twist step per profile sample, so each vertex lands above its neighbour
    # and the flanks mesh cleanly (a coarser twist leaves near-flat steps that
    # slicers report as floating cantilevers)
    return Manifold.extrude(CrossSection(pts), height, max(1, round(turns * n) - 1), 360.0 * turns)

def rbox(x0, y0, z0, x1, y1, z1, r):
    """Box with its four vertical edges rounded to radius r."""
    r = max(0.01, min(r, (x1 - x0) / 2 - 0.01, (y1 - y0) / 2 - 0.01))
    return Manifold.batch_hull([cyl(x, y, z0, z1, r) for x in (x0 + r, x1 - r) for y in (y0 + r, y1 - r)])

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

LUGS = [(LUG_IN, LUG_IN), (IX - LUG_IN, LUG_IN), (LUG_IN, IY - LUG_IN), (IX - LUG_IN, IY - LUG_IN)]
LUG_CORNERS = [(0.0, 0.0), (IX, 0.0), (0.0, IY), (IX, IY)]
TUBE_C = (IX / 2, IY / 2)                         # tube axis = chip position
LID_TOP = IH + LID_T
BAY_RCI = FLANGE_R + BAY_TAB_OUT + 0.4          # collar inner wall radius
BAY_RCO = BAY_RCI + BAY_WALL                    # collar outer radius
BAY_RLI = FLANGE_R + 0.4                        # lip inner radius (clears the flange)
BAY_ZB0 = LID_TOP + TG_BEAD                     # flange underside resting on the uncompressed bead
BAY_LIP_TOP = BAY_ZB0 + BAY_C + BAY_CLR - 0.4 + BAY_LIP_T

def tube_pose():
    """Assembled tube: (z of flange underside, rotation in degrees) when locked."""
    return BAY_ZB0 - TG_SQUASH, -BAY_TWIST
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
    shell = rbox(-W, -W, -F, IX + W, IY + W, IH, CORNER_R)
    ears = []
    def ear(xc, y_wall, out):
        """Mounting tab: 14 mm wide, 11 mm long, round end, 0.8 mm chamfered top edge."""
        r, t, ch = 7.0, 3.5, 0.8
        yc = y_wall + out * (11.0 - r)                  # centre of the round end
        y0, y1 = sorted((y_wall, y_wall + out * 0.01))
        return Manifold.batch_hull([
            box(xc - r, y0, -F, xc + r, y1, -F + t),       # full width against the wall
            cyl(xc, yc, -F, -F + t - ch, r),               # round end
            cyl(xc, yc, -F + t - ch, -F + t, r, r - ch)])  # chamfered top edge
    for xc in EAR_X:
        ears.append(ear(xc, -W + 0.01, -1))
        ears.append(ear(xc, IY + W - 0.01, +1))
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

    cut = [rbox(0, 0, 0, IX, IY, IH + 1, (CORNER_R - W))]             # cavity (corners follow the outside)
    for xc in EAR_X:                          # ear holes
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
    # tongue on the wall tops that locates the lid (replaces the lid's old lip)
    so.append(rbox(-TONGUE_W, -TONGUE_W, IH - 0.01, IX + TONGUE_W, IY + TONGUE_W, IH + TONGUE_H, (CORNER_R - W) + TONGUE_W)
              - rbox(0, 0, IH - 1, IX, IY, IH + TONGUE_H + 1, (CORNER_R - W)))
    # inside corner lugs on 45-degree corbels
    z_full = IH - LUG_DEPTH
    for (x, y), (cx, cy) in zip(LUGS, LUG_CORNERS):
        drop = math.hypot(x - cx, y - cy) + LUG_R + 0.2        # 45 deg along the diagonal
        disc = cyl(x, y, z_full, z_full + 0.01, LUG_R)
        tip = box(cx - 0.01, cy - 0.01, z_full - drop, cx + 0.01, cy + 0.01, z_full - drop + 0.01)
        lug = Manifold.batch_hull([disc, tip]) + cyl(x, y, z_full, IH, LUG_R)
        lug = lug ^ box(-1, -1, -F, IX + 1, IY + 1, IH)        # (corner fillet is solid wall anyway)
        so.append(lug - cyl(x, y, z_full + 0.5, IH + 1, STANDOFF_PILOT / 2))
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
def sector(r, a0, a1, z0, z1, steps=24):
    """Pie-slice prism from angle a0 to a1 (deg, a0 < a1), radius r."""
    pts = [(0.0, 0.0)] + [(r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
                           r * math.sin(math.radians(a0 + (a1 - a0) * i / steps))) for i in range(steps + 1)]
    return Manifold.extrude(CrossSection(pts), z1 - z0).translate([0, 0, z0])

def bayonet_collar():
    """Collar + ramped lip + stops on the lid top, centred on the tube axis (local XY)."""
    zl = LID_TOP
    wall = cyl(0, 0, zl - 0.01, BAY_LIP_TOP, BAY_RCO) - cyl(0, 0, zl - 1, BAY_LIP_TOP + 1, BAY_RCI)
    # lip ring with a 45-degree underside, unramped (d = 0)
    z_out = BAY_ZB0 + BAY_C + BAY_CLR - (BAY_RCI - FLANGE_R)      # underside height at the wall
    z_in = BAY_ZB0 + BAY_C + BAY_CLR - (BAY_RLI - FLANGE_R)       # underside height at the inner edge
    lip0 = (cyl(0, 0, z_out, BAY_LIP_TOP, BAY_RCI + 0.5)
            - cyl(0, 0, z_out - 0.01, z_in, BAY_RCI, BAY_RLI)
            - cyl(0, 0, z_out - 1, BAY_LIP_TOP + 1, BAY_RLI))
    parts = [wall]
    half_gap, half_tab = BAY_GAP_W / 2, BAY_TAB_W / 2
    for k in range(BAY_N):
        g = 360.0 * k / BAY_N
        e = g - half_gap                       # lip starts clockwise of the gap edge
        nxt = g - 360.0 / BAY_N + half_gap     # ...and runs to the next gap
        steps = 11
        for i in range(steps):                 # ramp: drops BAY_RAMP over BAY_RAMP_DEG
            a1 = e - BAY_RAMP_DEG * i / steps
            a0 = e - BAY_RAMP_DEG * (i + 1) / steps
            d = BAY_RAMP * (i + 0.5) / steps
            parts.append((lip0 ^ sector(BAY_RCO + 1, a0, a1, z_out - 2, BAY_LIP_TOP + 1)).translate([0, 0, -d])
                         ^ cyl(0, 0, zl, BAY_LIP_TOP, BAY_RCO))
        parts.append((lip0 ^ sector(BAY_RCO + 1, nxt, e - BAY_RAMP_DEG, z_out - 2, BAY_LIP_TOP + 1)).translate([0, 0, -BAY_RAMP])
                     ^ cyl(0, 0, zl, BAY_LIP_TOP, BAY_RCO))
        # stop: the tab's leading edge lands here after BAY_TWIST
        stop_a = g - BAY_TWIST - half_tab
        parts.append(sector(BAY_RCI + 0.5, stop_a - 18.0, stop_a - 0.5, zl - 0.01, BAY_LIP_TOP)
                     - cyl(0, 0, zl - 1, BAY_LIP_TOP + 1, BAY_RLI))
    return union(parts)

def make_lid():
    """Modelled in assembly position (bottom face at z = IH). Prints right side up."""
    lid = rbox(-W, -W, IH, IX + W, IY + W, LID_TOP, CORNER_R)
    cut = [cyl(x, y, IH - 1, LID_TOP + 1, 1.7) for x, y in LUGS]
    cut += [cyl(x, y, LID_TOP - LID_CB_DEPTH, LID_TOP + 1, LID_CB_D / 2) for x, y in LUGS]
    # groove for the base's tongue
    g0, g1 = -TONGUE_W - GROOVE_CLR, GROOVE_CLR
    cut.append(rbox(g0, g0, IH - 1, IX - g0, IY - g0, IH + TONGUE_H + 0.3, (CORNER_R - W) - g0)
               - rbox(g1, g1, IH - 2, IX - g1, IY - g1, IH + TONGUE_H + 1, (CORNER_R - W) - g1))
    tx, ty = TUBE_C
    # TSL2591 pocket (board top flush with the lid top, chip on the tube axis) + header slot
    bcx, bcy = tx - TSL_CHIP_DX, ty - TSL_CHIP_DY
    cut.append(box(bcx - TSL_BW / 2 - CLR, bcy - TSL_BH / 2 - CLR, LID_TOP - PCB_T,
                   bcx + TSL_BW / 2 + CLR, bcy + TSL_BH / 2 + CLR, LID_TOP + 1))
    py = bcy - TSL_BH / 2 + TSL_PIN_ROW_INSET
    cut.append(box(bcx - TSL_PIN_ROW_LEN / 2, py - 1.8, IH - 1,
                   bcx + TSL_PIN_ROW_LEN / 2, py + 1.8, LID_TOP + 1))
    # recess that locates the flange gasket
    cut.append(cyl(tx, ty, LID_TOP - TG_BASE, LID_TOP + 1, TG_ROUT + 0.2)
               - cyl(tx, ty, LID_TOP - TG_BASE - 1, LID_TOP + 2, TG_RIN - 0.2))
    cut.append(cyl(ANT_X, ANT_Y, IH - 1, LID_TOP + 1, ANT_HOLE / 2))   # SMA bulkhead
    return (lid - union(cut)) + bayonet_collar().translate([tx, ty, 0])

def make_tube_gasket():
    """TPU ring under the tube flange: thin base + bead (compresses even in hard TPU)."""
    rp = (TG_RIN + TG_ROUT) / 2
    base = cyl(0, 0, 0, TG_BASE, TG_ROUT) - cyl(0, 0, -1, TG_BASE + 1, TG_RIN)
    z0, z1 = TG_BASE - 0.01, TG_BASE + TG_BEAD
    bead = cyl(0, 0, z0, z1, rp + 0.8, rp + 0.3) - cyl(0, 0, z0 - 0.01, z1 + 0.01, rp - 0.8, rp - 0.3)
    return base + bead


# ---------------------------------------------------------------- FOV tube
def tube_geometry():
    r_top = TUBE_L * math.tan(math.radians(FOV_DEG / 2))
    z0 = FLANGE_T
    return r_top, z0, z0 + TUBE_L

def make_tube():
    """Local coords: tube axis at x=y=0, flange underside (sits on lid) at z=0."""
    r_top, z0, zf = tube_geometry()
    w = win_geometry()
    body = cyl(0, 0, 0, FLANGE_T, FLANGE_R) + cyl(0, 0, 0, w["z_rim"], TUBE_RO) + window_collar()

    # bayonet tabs on the flange edge, 45-degree top faces
    tab_ring = (cyl(0, 0, 0, BAY_C, FLANGE_R + BAY_TAB_OUT) ^ cyl(0, 0, 0, BAY_C, FLANGE_R + BAY_C, FLANGE_R)) \
               - cyl(0, 0, -1, BAY_C + 1, FLANGE_R - 0.5)
    for k in range(BAY_N):
        c = 360.0 * k / BAY_N
        body = body + (tab_ring ^ sector(FLANGE_R + BAY_TAB_OUT + 1, c - BAY_TAB_W / 2, c + BAY_TAB_W / 2, -1, BAY_C + 1))

    cut = []
    # component relief over the TSL2591 (the board stays in the lid; the tube turns
    # over it, so the relief is round: a cylinder plus a 45-degree cone)
    r_rel = TSL_RELIEF_R
    cut.append(cyl(0, 0, -1, TSL_RELIEF, r_rel - TSL_RELIEF))
    cut.append(cyl(0, 0, -0.01, TSL_RELIEF, r_rel, r_rel - TSL_RELIEF))
    cut.append(cyl(0, 0, 0, z0 + 0.01, R_SENSOR))
    cut.append(cyl(0, 0, z0, zf, TUBE_BORE))
    cut.append(cyl(0, 0, zf, w["z_rim"] + 1, WINDOW_D / 2))          # glass + gasket pocket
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


# ---------------------------------------------------------------- window cap (bayonet)
def win_geometry():
    """Heights in tube coordinates. The cap is described at its drop-in pose: pads resting on
    the glass with the gasket uncompressed; locking lowers it by WB_SQUASH."""
    _, _, zf = tube_geometry()
    z_rim = zf + RIM_H
    z_glass = zf + GASKET_T + GLASS_T
    c_lo = z_rim - (WB_COLLAR_R - TUBE_RO) - WB_COLLAR_MIN       # collar underside at the tube wall
    z_lt = c_lo + (WB_LUG_IN - TUBE_RO) - WB_CLR                 # lug top at its tip
    return {"zf": zf, "z_rim": z_rim, "z_glass": z_glass, "c_lo": c_lo, "z_lt": z_lt,
            "z_lb": z_lt - WB_LUG_TIP, "z_plate0": z_glass + PAD_H,
            "z_plate1": z_glass + PAD_H + CAP_PLATE_T, "z_top": z_glass + DEW_SHIELD}

def beam_r(z):
    """Radius of the cone holding every ray that can reach the sensor, at height z (tube coords)."""
    r_top, _, zf = tube_geometry()
    return r_top + (r_top + R_SENSOR) / TUBE_L * (z - zf)

def window_collar():
    """Collar round the tube top: 3 entry gaps, a 45-degree underside that ramps down along the
    clockwise twist, and a stop under it for each lug. Prints without supports."""
    w = win_geometry()
    r0, r1, c_lo, zr = TUBE_RO - 0.01, WB_COLLAR_R, w["c_lo"], w["z_rim"]
    under = cyl(0, 0, c_lo, c_lo + (r1 - TUBE_RO), TUBE_RO, r1) + cyl(0, 0, c_lo + (r1 - TUBE_RO) - 0.01, zr + 1, r1 + 1)
    col0 = (cyl(0, 0, c_lo, zr, r1) - cyl(0, 0, c_lo - 1, zr + 1, r0)) ^ under
    band = cyl(0, 0, zr - WB_COLLAR_MIN, zr, r1) - cyl(0, 0, zr - 2, zr + 1, r0)
    parts = []
    half_gap, half_lug = WB_GAP_W / 2, WB_LUG_W / 2
    z_sb = w["z_lb"] - WB_SQUASH - 0.8                           # stop bottom, below the locked lug
    stop0 = ((cyl(0, 0, z_sb, zr, r1) - cyl(0, 0, z_sb - 1, zr + 1, r0))
             ^ (cyl(0, 0, z_sb, z_sb + (r1 - TUBE_RO), TUBE_RO, r1) + cyl(0, 0, z_sb + (r1 - TUBE_RO) - 0.01, zr + 1, r1 + 1)))
    for k in range(WB_N):
        g = 360.0 * k / WB_N
        e, nxt = g - half_gap, g - 360.0 / WB_N + half_gap
        steps = 11
        for i in range(steps):
            a1 = e - WB_RAMP_DEG * i / steps
            a0 = e - WB_RAMP_DEG * (i + 1) / steps
            d = WB_RAMP * (i + 0.5) / steps
            parts.append((col0 ^ sector(r1 + 1, a0, a1, c_lo - 2, zr + 1)).translate([0, 0, -d]))
        parts.append((col0 ^ sector(r1 + 1, nxt, e - WB_RAMP_DEG, c_lo - 2, zr + 1)).translate([0, 0, -WB_RAMP]))
        parts.append(band ^ sector(r1 + 1, nxt, e, c_lo - 2, zr + 1))
        stop_a = g - WB_TWIST - half_lug
        parts.append(stop0 ^ sector(r1 + 1, stop_a - 16.0, stop_a - 0.5, z_sb - 1, zr + 1))
    return union(parts)

def make_cap():
    """Window cap + dew shield in tube coordinates at its drop-in pose (lugs centred on the
    collar gaps at 0/120/240 deg). Prints upside down: dew-shield rim on the bed."""
    w = win_geometry()
    so = WB_SLEEVE_R + CAP_WALL
    dew_o = DEW_R + DEW_WALL
    zp0, zp1, zt = w["z_plate0"], w["z_plate1"], w["z_top"]
    bore0 = beam_r(zp0) + 0.3                  # plate opening at its underside
    sleeve = cyl(0, 0, w["z_lb"], zp1, so) - cyl(0, 0, w["z_lb"] - 1, zp0, WB_SLEEVE_R)
    plate = cyl(0, 0, zp0 - 0.01, zp1, so)
    cone_h = so - dew_o
    shield = cyl(0, 0, zp1 - 0.01, zp1 + cone_h, so, dew_o) + cyl(0, 0, zp1 + cone_h - 0.01, zt, dew_o)
    fh = DEW_R - bore0                         # 45-degree funnel up to the dew-shield bore
    bore = (cyl(0, 0, zp0 - 1, zp0 + 0.01, bore0) + cyl(0, 0, zp0, zp0 + fh + 0.01, bore0, DEW_R)
            + cyl(0, 0, zp0 + fh, zt + 1, DEW_R))
    cap = (sleeve + plate + shield) - bore
    # lugs: 45-degree top faces that bear on the collar's underside
    lug_ring = (cyl(0, 0, w["z_lb"], w["z_lt"] + (WB_SLEEVE_R - WB_LUG_IN), WB_SLEEVE_R + 0.01)
                - cyl(0, 0, w["z_lb"] - 1, w["z_lt"] + 3, WB_LUG_IN)
                - cyl(0, 0, w["z_lt"], w["z_lt"] + (WB_SLEEVE_R - WB_LUG_IN) + 0.01, WB_LUG_IN, WB_SLEEVE_R + 0.01))
    for k in range(WB_N):
        c = 360.0 * k / WB_N
        cap = cap + (lug_ring ^ sector(so, c - WB_LUG_W / 2, c + WB_LUG_W / 2, w["z_lb"] - 1, w["z_lt"] + 4))
    # pads on the glass, over the gasket bead
    rp = (PAD_R0 + PAD_R1) / 2
    cap = cap + union([cyl(rp * math.cos(math.radians(a)), rp * math.sin(math.radians(a)), w["z_glass"], zp0 + 0.01,
                           (PAD_R1 - PAD_R0) / 2) for a in np.arange(0, 360, 360 / N_PADS) + 22.5])
    cut = []
    # drain windows: water on the glass runs out between the pads, over the rim and out here
    for a in (0, 90, 180, 270):
        cut.append(box(WB_SLEEVE_R - 0.5, -CAP_DRAIN_W / 2, w["z_rim"] - 0.4, so + 1, CAP_DRAIN_W / 2, zp0 + 0.8).rotate([0, 0, a + 45]))
    # grip flutes
    for a in range(0, 360, 12):
        cut.append(cyl((so + 0.35) * math.cos(math.radians(a)), (so + 0.35) * math.sin(math.radians(a)), w["z_lb"] - 1, zp1 - 0.5, 0.9))
    return cap - union(cut)

def rrect(w, h, z0, z1, r):
    """Rounded rectangle slab centred on the z axis."""
    return rbox(-w / 2, -h / 2, z0, w / 2, h / 2, z1, r)

def make_usb_boot():
    """TPU boot for the USB-C window, in print orientation: snout tip on the bed (z = 0),
    flange's wall face at z = BOOT_SNOUT + BOOT_FL_T + chamfer, neck and barb above it.
    Print +y is up when fitted, so the rain hood sits over the top of the snout."""
    ow, oh = USB_PLUG_W - BOOT_GRIP, USB_PLUG_H - BOOT_GRIP          # opening
    orr = max(0.3, USB_PLUG_R - BOOT_GRIP / 2)
    sw, sh, sr = ow + 2 * BOOT_WALL, oh + 2 * BOOT_WALL, orr + BOOT_WALL   # snout outside
    nw, nh = USBC_WIN_W + BOOT_FIT, USBC_WIN_H + BOOT_FIT              # neck in the window
    d = (BOOT_FL_W - sw) / 2                                            # 45-degree shoulder run
    fw, fh, fr = sw + 2 * d, sh + 2 * d, sr + d                         # flange = snout outline offset by d
    z_f0 = BOOT_SNOUT + d                                               # flange straight edge starts
    z_wall = z_f0 + BOOT_FL_T                                           # wall-side face of the flange
    z_in = z_wall + W                                                   # wall's inner face
    parts = [
        rrect(sw, sh, 0, BOOT_SNOUT + 0.01, sr),                        # snout
        Manifold.batch_hull([rrect(sw, sh, BOOT_SNOUT, BOOT_SNOUT + 0.01, sr),   # 45-degree shoulder
                             rrect(fw, fh, z_f0, z_f0 + 0.01, fr)]),
        rrect(fw, fh, z_f0, z_wall, fr),                                # flange
        rrect(nw, nh, z_wall - 0.01, z_in + 0.01, 0.5),                 # neck (press fit in the window)
        Manifold.batch_hull([rrect(nw + 2 * BOOT_BARB, nh + 2 * BOOT_BARB, z_in, z_in + 0.15, 0.8),
                             rrect(nw - 0.6, nh - 0.6, z_in + 1.0, z_in + 1.01, 0.5)]),   # barb, lead-in on top
    ]
    # sealing bead on the flange's wall face, around the neck
    bw, bh = (nw + fw) / 2, (nh + fh) / 2
    parts.append(rrect(bw + 0.8, bh + 0.8, z_wall - 0.01, z_wall + 0.35, fr / 2 + 0.4)
                 - rrect(bw - 0.8, bh - 0.8, z_wall - 1, z_wall + 1, fr / 2 - 0.4))
    # rain hood over the top half of the snout, open underneath so water drains
    g = 1.5
    hw, hh, hr = sw + 2 * g, sh + 2 * g, sr + g
    hood = (rrect(hw + 2 * 1.4, hh + 2 * 1.4, 0, BOOT_SNOUT + d, hr + 1.4)
            - rrect(hw, hh, -1, BOOT_SNOUT + d, hr)
            - box(-fw, -fh, -1, fw, -1.0, BOOT_SNOUT + d + 1))
    parts.append(hood)
    boot = union(parts) - rrect(ow, oh, -1, z_in + 2, orr)
    return boot, z_wall

def make_tube_boot():
    """Rain boot for the tube's bayonet collar, as fitted with z = 0 at the lid top (prints that
    way up: skirt rim on the bed, 45-degree roof, chimney on top). It stays put while the tube
    turns; the window cap overhangs the chimney top, so rain runs off the cap onto the roof."""
    r_si = BAY_RCO - TBOOT_GRIP                       # skirt inner (stretches over the collar)
    r_so = r_si + TBOOT_WALL
    r_vi = WB_COLLAR_R + TBOOT_LUG_CLR                # chimney inner: slides over the cap collar
    r_vo = r_vi + TBOOT_CHIMNEY_WALL
    z_r0 = BAY_LIP_TOP - LID_TOP + TBOOT_ROOF_CLR     # roof underside at the skirt
    t45 = TBOOT_WALL * math.sqrt(2)                   # vertical thickness of a 45-degree wall
    z_r1 = z_r0 + (r_si - r_vo)                       # roof underside reaches the chimney
    cap_bottom = make_cap().bounding_box()[2] + (BAY_ZB0 - LID_TOP)
    z_top = cap_bottom - TBOOT_CAP_GAP
    skirt = cyl(0, 0, 0, z_r0 + t45, r_so)
    roof = cyl(0, 0, z_r0 + t45 - 0.01, z_r1 + t45, r_so, r_vo)      # outside of the 45-degree roof
    chimney = cyl(0, 0, z_r1 + t45 - 0.01, z_top - 0.6, r_vo)
    rim = cyl(0, 0, z_top - 0.61, z_top, r_vo, r_vi + 0.4)            # top slopes outward: drips run off
    hollow = (cyl(0, 0, -1, z_r0, r_si)                                # over the collar
              + cyl(0, 0, z_r0 - 0.01, z_r0 + (r_si - r_vi), r_si, r_vi)   # under the roof, 45 degrees
              + cyl(0, 0, -1, z_top + 1, r_vi))                        # round the tube
    return (skirt + roof + chimney + rim) - hollow

def make_gasket():
    """Flat ring with a trapezoid bead directly under the cap's pads."""
    base = cyl(0, 0, 0, GASKET_BASE, WINDOW_D / 2 - 0.2) - cyl(0, 0, -1, GASKET_BASE + 1, GASKET_ID / 2)
    rp = (PAD_R0 + PAD_R1) / 2
    z0, z1 = GASKET_BASE - 0.01, GASKET_T
    bead = (cyl(0, 0, z0, z1, rp + 0.6, rp + 0.25)
            - cyl(0, 0, z0 - 0.01, z1 + 0.01, rp - 0.6, rp - 0.25))
    return base + bead


# ---------------------------------------------------------------- run
if __name__ == "__main__":
    base, lid, tube = make_base(), make_lid(), make_tube()
    save(base, "base.stl")
    save(lid.translate([0, 0, -IH]), "lid.stl")                      # prints right side up
    save(make_tube_gasket(), "tube_gasket_TPU.stl")
    save(tube, "fov_tube.stl")
    # window cap printed upside down (dew-shield rim on the bed)
    save(make_cap().mirror([0, 0, 1]).translate([0, 0, win_geometry()["z_top"]]), "window_cap.stl")
    save(make_gasket(), "window_gasket_TPU.stl")
    save(make_usb_boot()[0], "usb_boot_TPU.stl")
    save(make_tube_boot(), "tube_boot_TPU.stl")
    # panel printed outer face down: rotate so +X (outer face) becomes the bed
    panel = make_panel().rotate([0, 90, 0])
    save(panel.translate([0, 0, -panel.bounding_box()[2]]), "thermo_panel.stl")
    r_top, z0, zf = tube_geometry()
    print(f"inner box {IX:.1f} x {IY:.1f} x {IH:.1f} mm")
    print(f"outer (excl. pod/lugs/ears) {IX+2*W:.1f} x {IY+2*W:.1f} x {IH+F+LID_T:.1f} mm")
    print(f"field stop radius {r_top:.2f} mm -> FOV {FOV_DEG:.0f} deg, "
          f"full vignetting at {2*math.degrees(math.atan((r_top+R_SENSOR)/TUBE_L)):.1f} deg")
