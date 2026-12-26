#!/usr/bin/env python3
"""
SQM enclosure for an Arduino UNO Q (ABX00173, 4 GB) with the SQM daughter board (pcb/,
v2): the board hangs under the lid on four spacers and is wired to the UNO Q with a short
harness. A half-ball lens over the TSL2591 sits in a black chimney that rises to the lid, where
the baffled field-of-view tube twists on. A vented, thermally separated pod holds a Modulino
Thermo.

Parts (all print without supports in the orientation they are exported):
  base.stl         - box, standoffs, USB-C window, SMA slot, Modulino pod, Synta finder foot
  thermo_panel.stl - louvered pod front panel the Modulino Thermo screws to
  lid.stl          - lid: tube bayonet, lens-chimney socket, MLX90614 opening, spacer pilots
  fov_tube.stl     - baffled tube + window seat (twists onto the lid)
  lens_chimney.stl - holds the 4 mm half-ball lens over the TSL2591 and carries the light to the lid
  lens_chimney_test.stl - three chimneys, lens 0.8 / 1.0 / 1.2 mm above the die (1 / 2 / 3 ribs)
  shield_spacer.stl - 4 spacers between the daughter board and the lid
  synta_foot_test.stl - a short copy of the finder foot, to try in your telescope's shoe first

Units: mm.  Requires:  pip install manifold3d trimesh numpy
Run:     python3 sqm_case.py   (writes STLs next to this script)

Coordinates (base): origin = inner floor corner. X runs along the board's long
edge (USB-C wall at x=0), Y across it, Z up. Seen from above, +Y is the UNO Q's digital-header
edge.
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
BX, BY = 1.5, 7.7                 # UNO Q offset from inner walls (x = USB-C wall gap); the -Y gap
                                  # keeps the daughter board above it clear of the corner lugs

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
IY = BY + BRD_W + 7.7     # inner width: both boards clear the corner lugs, so they drop straight in

# SQM daughter board (pcb/, v2). Its header holes don't line up with the UNO Q's (v2 has them
# mirrored), so it hangs under the lid on four spacers and a 7-wire harness goes to the UNO Q.
# Positions below are in the board's own frame from pcb/scripts/build_board.py (mm, KiCad
# top view: x from the SMA edge at -27.94 to 40.64, y down the page from -2.54 to 50.8).
SH_X0 = 2.6               # SMA-end board edge from the USB-C wall's inner face (room for the jack's body)
SH_Y0 = BY + 50.8         # box y of the board frame's y = 0 line (frame y runs toward -Y)
HARNESS_CLR = 6.0         # above the UNO Q's headers: right-angle pins + wire (see README)
UNO_HDR_TOP = STANDOFF_H + PCB_T + 8.5          # top of the UNO Q's female headers
SH_BOT = UNO_HDR_TOP + HARNESS_CLR              # daughter board underside
SH_TOP = SH_BOT + PCB_T
SH_LID_GAP = 12.3         # board top to lid underside: the LSM9DS1 on 8.5 mm sockets is 11.6 mm tall
IH = SH_TOP + SH_LID_GAP  # inner height (lid underside)

def sh(fx, fy):
    """Daughter-board frame -> box XY."""
    return (SH_X0 + 27.94 + fx, SH_Y0 - fy)
SH_HOLES = [(-13.97, 0.0), (38.1, 5.08), (38.1, 33.02), (-12.7, 48.26)]   # H5-H8 (3.2 mm)
SH_TSL = (24.0, 12.0)             # U1 TSL25911FN centre
SH_C1 = (20.8, 12.0)              # its 1 uF capacitor (0603, long axis along y)
SH_MLX = (30.0, 36.0)             # U3 MLX90614 can centre
SH_SMA = (-25.54, 41.4)           # J5 edge SMA: axis line (y) and pad position
SMA_REACH = 9.74                  # jack reaches this far past the board edge (body + 1/4-36 thread)
SMA_AXIS_DZ = 0.6                 # axis above the board top (centre pin lies on the top pad)
SMA_SLOT_R = 3.6                  # U-slot in the -X wall (thread 6.35 mm, TPU plug fills it)
SMA_RECESS = 1.2                  # wall thinned outside round the slot so more thread sticks out
SPACER_OD, SPACER_ID = 5.0, 2.9   # printed spacers for M2.5 screws
SPACER_PILOT = 2.1                # M2.5 self-tapping pilot in the lid underside
SPACER_PILOT_DEPTH = 4.3
# MLX90614 (TO-39): the cap pushes up through the lid until its flange meets a TPU washer under
# the lid; solder its leads to the board after that. MEASURE yours.
MLX_CAP_D, MLX_FLANGE_D, MLX_CAN_H = 8.6, 9.4, 4.4   # cap, flange, flange underside -> cap top
MLX_WASHER_T = 0.6

# Lid screw lugs, inside the corners. Each starts above the boards on a 45-degree
# corbel growing out of the two corner walls, so it prints without supports.
CORNER_R = 5.0            # outer corner radius of the box and lid (inner = CORNER_R - W)
# Synta / Vixen finder foot on the -Y wall, printed with the base. It slides along the meter's
# view direction (+Z) into a telescope's finder shoe, so the sky sensor and the cloud sensor
# look along the telescope; the shoe's own thumbscrew holds it. The tilt mount (mount.py) takes
# the same foot, so no screws or tabs are needed for either. Shoes vary (Vixen ~31 mm, Synta
# 32-34 mm across the bottom of the dovetail): MEASURE yours, or print synta_foot_test.stl first.
FOOT_W     = 32.5         # wide face (the face that goes down into the shoe)
FOOT_H     = 7.0          # dovetail height
FOOT_ANG   = 60.0         # flank angle to the wide face
FOOT_NECK_W, FOOT_NECK_H = 20.0, 4.0   # stem between the dovetail and the wall: clears the shoe's walls
FOOT_XC    = None         # set below: centred on the wall
FOOT_CH    = 0.8          # chamfer on both ends, for an easy start into the shoe
LUG_R = 4.0               # lug radius
LUG_IN = 3.2              # lug centre from each inner wall
LUG_DEPTH = 13.0          # full-round lug height below the rim (pilot hole lives here)

# Lid
# Lid screws sit in counterbores so the heads are below the lid top and the GPS antenna's
# base sits flat (it overlaps the +X/-Y screw). Fits M3 button heads (ISO 7380: 5.7 x 1.65)
# and low pan heads up to ~2.1 mm. The head bears on the full lug below; only the clearance
# ring at the wall side grazes the air gap above the tongue.
LID_CB_D, LID_CB_DEPTH = 6.2, 2.2
LID_T  = 5.0            # lid prints right side up (no lip); located by a tongue on the base
TONGUE_W, TONGUE_H = 1.2, 2.0   # tongue on the inner edge of the base wall tops
GROOVE_CLR = 0.25               # lid groove clearance around the tongue

# Lens: N-BK7 (Edmund #45-934) or B270 (#21-899) half-ball, 4 mm, flat side down over the
# TSL2591 in the lens chimney. The ledge sets the flat face LENS_GAP above the light-sensitive die.
LENS_D, LENS_T = 4.0, 2.0
DIE_Z = 0.40          # die surface above the board (0.65 mm package, die under ~0.25 mm of clear mould)
LENS_GAP = 1.0        # flat face above the die (ray-traced: ~10x the light, 8.8 deg HWHM)
TEST_GAPS = (0.8, 1.0, 1.2)
TSL_PKG = (2.4, 2.0, 0.65)   # TSL25911FN as placed (x, y, height), plus its pads
CH_RO = 7.0           # chimney outer radius
CH_TOP_GAP = 0.6      # chimney top below the lid top (the tube flange sits there)
CH_COLLAR_R, CH_COLLAR_T = 9.0, 1.4   # collar under the lid; a TPU ring seals it to the lid
CH_RING_T = 0.8       # that ring's thickness (squashed ~0.3 by the spacers)

# Field of view
FOV_DEG   = 20.0      # full angle (Unihedron SQM-L is ~20 deg FWHM)
L_OPT     = 45.0      # lens -> field stop distance (as the old tube's sensor aperture -> stop)
TUBE_BORE = 10.5      # bore radius between baffles
TUBE_RO   = 13.0      # tube outer radius (slimmer than before so the MLX90614 fits beside it)
N_BAFFLES = 3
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
FLANGE_R, FLANGE_T = 14.2, 4.0

# Quarter-turn bayonet: 3 tabs on the flange drop through gaps in a collar on the
# lid, then a clockwise twist carries them under the collar's lip. The lip ramps
# down along the twist, pulling the flange onto a TPU gasket (light seal + lock).
BAY_N        = 3
BAY_TAB_W    = 30.0     # tab angular width, deg
BAY_TAB_OUT  = 2.0      # tab radial reach beyond the flange
BAY_C        = 3.5      # tab top height at the flange edge (45-deg top face)
BAY_GAP_W    = 36.0     # entry gap angular width, deg
BAY_TWIST    = 45.0     # clockwise twist to lock, deg
BAY_RAMP_DEG = 22.0     # ramp length past the gap edge, deg
BAY_RAMP     = 0.6      # ramp drop (pulls the flange down this much minus clearance)
BAY_CLR      = 0.25     # tab-to-lip clearance before the ramp
BAY_WALL     = 2.4      # collar wall thickness
BAY_LIP_T    = 1.4      # lip thickness at its inner edge

# TPU gasket under the flange (bead design, like the window gasket)
TG_RIN, TG_ROUT = 7.6, 13.7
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
SLEEVE_HOLE = 9.5                # two Qwiic cables (UNO Q -> Modulino -> daughter board), plugs one at a time; then seal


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

FOOT_XC = IX / 2
FOOT_Z0, FOOT_Z1 = -F, IH - 0.5                   # bottom of the base to just under the lid
FOOT_YN = -W - FOOT_NECK_H                        # dovetail's narrow face (box y)
FOOT_YW = FOOT_YN - FOOT_H                        # its wide face

def foot_section(clr=0.0, shrink=0.0):
    """Dovetail cross-section (x, y) in the box frame, grown by clr on the flanks and the wide face."""
    run = FOOT_H / math.tan(math.radians(FOOT_ANG))
    hw = FOOT_W / 2 + clr / math.sin(math.radians(FOOT_ANG)) - shrink
    yw, yn = FOOT_YW - clr + shrink, FOOT_YN
    hn = hw - run * (yn - yw) / FOOT_H
    return CrossSection([(FOOT_XC - hw, yw), (FOOT_XC + hw, yw), (FOOT_XC + hn, yn), (FOOT_XC - hn, yn)])

def make_foot():
    z0, z1, c = FOOT_Z0, FOOT_Z1, FOOT_CH
    ext = lambda cs, za, zb: Manifold.extrude(cs, zb - za).translate([0, 0, za])
    dove = Manifold.batch_hull([ext(foot_section(shrink=c), z0, z0 + 0.01), ext(foot_section(), z0 + c, z1 - c),
                                ext(foot_section(shrink=c), z1 - 0.01, z1)])
    neck = box(FOOT_XC - FOOT_NECK_W / 2, FOOT_YN - 0.5, z0, FOOT_XC + FOOT_NECK_W / 2, -W + 0.5, z1)
    return dove + neck

def make_foot_test(length=15.0):
    """The foot's bottom `length` mm on a strip of wall, printed standing like the base: slide it
    into the shoe (chamfered end first) to check the fit before printing the base."""
    cap = box(FOOT_XC - FOOT_W, FOOT_YW - 1, FOOT_Z0, FOOT_XC + FOOT_W, 1, FOOT_Z0 + length)
    wall = box(FOOT_XC - FOOT_W / 2 - 6, -W, FOOT_Z0, FOOT_XC + FOOT_W / 2 + 6, 0, FOOT_Z0 + length)
    return ((make_foot() ^ cap) + wall).translate([-FOOT_XC, 0, -FOOT_Z0])

LUGS = [(LUG_IN, LUG_IN), (IX - LUG_IN, LUG_IN), (LUG_IN, IY - LUG_IN), (IX - LUG_IN, IY - LUG_IN)]
LUG_CORNERS = [(0.0, 0.0), (IX, 0.0), (0.0, IY), (IX, IY)]
TUBE_C = sh(*SH_TSL)                              # tube axis = TSL2591 position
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
WIRE_Z = ROOF_Z0 - 9.5           # hole and sleeve stay under the wall top
PANEL_SCREWS = [(POD_X0 + POD_BACK / 2, IY / 2 + s * 20.0) for s in (-1, 1)]


# ---------------------------------------------------------------- base
def make_base():
    shell = rbox(-W, -W, -F, IX + W, IY + W, IH, CORNER_R) + make_foot()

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
    for hx, hy in BRD_HOLES:
        so.append(cyl(BX + hx, BY + hy, -0.01, STANDOFF_H, 3.0)
                  - cyl(BX + hx, BY + hy, 0.5, STANDOFF_H + 1, STANDOFF_PILOT / 2))
    # the daughter board's SMA jack comes out through a U-slot in the USB-C wall (open at the
    # top, so the jack drops in with the lid); the wall is thinned outside so more thread shows
    return (base + union(so)) - sma_slot(clr=0.0) - sma_recess()


def sma_axis():
    """(y, z) of the SMA jack's axis in box coordinates."""
    return sh(*SH_SMA)[1], SH_TOP + SMA_AXIS_DZ

def sma_slot(clr=0.0, z_top=None):
    """U-slot through the -X wall: round bottom under the jack's thread, open to the wall top."""
    y, z = sma_axis()
    r = SMA_SLOT_R + clr
    zt = IH + TONGUE_H + 1 if z_top is None else z_top
    return (xcyl(-W - 1, 1, y, z, r) + box(-W - 1, y - r, z, 1, y + r, zt))

def sma_recess():
    """Shallow pocket on the wall's outside round the slot (the TPU plug's flange fills it)."""
    y, z = sma_axis()
    r = SMA_SLOT_R + 2.2
    return xcyl(-W - 1, -W + SMA_RECESS, y, z, r) + box(-W - 1, y - r, z, -W + SMA_RECESS, y + r, IH + TONGUE_H + 1)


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
    # socket for the lens chimney (its collar and TPU ring seal against the lid underside)
    cut.append(cyl(tx, ty, IH - 1, LID_TOP + 1, CH_RO + 0.2))
    # recess that locates the flange gasket
    cut.append(cyl(tx, ty, LID_TOP - TG_BASE, LID_TOP + 1, TG_ROUT + 0.2)
               - cyl(tx, ty, LID_TOP - TG_BASE - 1, LID_TOP + 2, TG_RIN - 0.2))
    # MLX90614: the cap goes up through the lid, its flange stops on a TPU washer underneath
    mx, my = sh(*SH_MLX)
    cut.append(cyl(mx, my, IH - 1, LID_TOP + 1, MLX_CAP_D / 2 + 0.15))
    cut.append(cyl(mx, my, LID_TOP - 0.6, LID_TOP + 0.01, MLX_CAP_D / 2 + 0.15, MLX_CAP_D / 2 + 0.75))  # chamfer
    # blind pilots for the daughter board's spacer screws (1 mm of lid left above them)
    for hx, hy in SH_HOLES:
        x, y = sh(hx, hy)
        cut.append(cyl(x, y, IH - 1, IH + SPACER_PILOT_DEPTH, SPACER_PILOT / 2))
    return (lid - union(cut)) + bayonet_collar().translate([tx, ty, 0])

def make_tube_gasket():
    """TPU ring under the tube flange: thin base + bead (compresses even in hard TPU)."""
    rp = (TG_RIN + TG_ROUT) / 2
    base = cyl(0, 0, 0, TG_BASE, TG_ROUT) - cyl(0, 0, -1, TG_BASE + 1, TG_RIN)
    z0, z1 = TG_BASE - 0.01, TG_BASE + TG_BEAD
    bead = cyl(0, 0, z0, z1, rp + 0.8, rp + 0.3) - cyl(0, 0, z0 - 0.01, z1 + 0.01, rp - 0.8, rp - 0.3)
    return base + bead


# ---------------------------------------------------------------- FOV tube
def lens_z(gap=LENS_GAP):
    """Lens flat face height in box coordinates."""
    return SH_TOP + DIE_Z + gap

def tube_geometry():
    """(field-stop radius, bore start, field stop) in tube coordinates (flange underside z = 0).
    The stop sits L_OPT above the lens, so the field matches the old 45 mm tube."""
    r_top = L_OPT * math.tan(math.radians(FOV_DEG / 2))
    z0 = FLANGE_T
    h0 = tube_pose()[0] - lens_z()                  # lens -> locked flange underside
    return r_top, z0, L_OPT - h0

def env_r(h):
    """Radius of the cone holding every ray that can reach the lens, h above the lens."""
    r_top = L_OPT * math.tan(math.radians(FOV_DEG / 2))
    return LENS_D / 2 + (r_top - LENS_D / 2) * h / L_OPT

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
    h0 = tube_pose()[0] - lens_z()
    cut.append(cyl(0, 0, -1, z0 + 0.01, env_r(h0 + z0) + 0.4))      # opening above the chimney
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
        zr = z0 + (zf - z0) * i / (N_BAFFLES + 1)
        rings.append(ring(zr, env_r(zr + h0) + 0.4))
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
    return r_top + (r_top + LENS_D / 2) / L_OPT * (z - zf)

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


# ---------------------------------------------------------------- daughter-board parts
def make_chimney(gap=LENS_GAP, ribs=0):
    """Lens chimney, local coords: z = 0 on the board top, axis on the TSL2591, +x as in the box.
    It holds the half-ball flat side down on a ledge `gap` above the die, rises to just under the
    lid top through the lid's socket, and its collar presses a TPU ring against the lid's
    underside (light seal). Stepped bore: each step's flat face looks up, like a baffle.
    Prints as exported: board end on the bed, no supports."""
    z_top = LID_TOP - CH_TOP_GAP - SH_TOP
    z_flat = DIE_Z + gap                              # lens flat face = ledge top
    z_ring = IH - SH_TOP - (CH_RING_T - 0.3)          # collar top (ring squashed 0.3 mm)
    z_c0 = z_ring - CH_COLLAR_T
    body = (cyl(0, 0, 0, z_top, CH_RO)
            + cyl(0, 0, z_c0, z_ring, CH_COLLAR_R)
            + cyl(0, 0, z_c0 - (CH_COLLAR_R - CH_RO), z_c0 + 0.01, CH_RO, CH_COLLAR_R))   # 45-degree underside
    for k in range(ribs):                             # 1 / 2 / 3 ribs mark the test heights
        a = math.radians(90 + 25 * k)
        body = body + cyl((CH_COLLAR_R + 0.4) * math.cos(a), (CH_COLLAR_R + 0.4) * math.sin(a), z_c0, z_ring, 0.7)
    lr = LENS_D / 2
    cut = [cyl(0, 0, -1, z_flat - 0.45, 2.0),                       # over the chip and its pads
           cyl(0, 0, z_flat - 0.46, z_flat + 0.01, 2.0, lr - 0.4),   # 45-degree roof: the ledge prints
           cyl(0, 0, z_flat, z_flat + LENS_T + 0.1, lr + 0.03)]      # lens pocket (snug)
    cx, cy = SH_C1[0] - SH_TSL[0], -(SH_C1[1] - SH_TSL[1])
    cut.append(box(cx - 0.75, cy - 1.6, -1, cx + 0.75, cy + 1.6, 1.25))  # notch for C1 and its pads
    # stepped bore above the lens: each step clears the ray envelope at its own top
    z, lz = z_flat + LENS_T + 0.1, z_flat
    while z < z_top + 0.5:
        z1 = min(z + 2.5, z_top + 1)
        cut.append(cyl(0, 0, z - 0.01, z1, env_r(z1 - lz) + 0.4))
        z = z1
    return body - union(cut)

def make_chimney_test():
    """Three chimneys with the lens 0.8 / 1.0 / 1.2 mm above the die (1 / 2 / 3 ribs)."""
    parts = [make_chimney(g, k + 1).translate([k * (2 * CH_COLLAR_R + 6), 0, 0]) for k, g in enumerate(TEST_GAPS)]
    return union(parts)

def ring_part(r_in, r_out, t):
    return cyl(0, 0, 0, t, r_out) - cyl(0, 0, -1, t + 1, r_in)

def make_spacer():
    return ring_part(SPACER_ID / 2, SPACER_OD / 2, SH_LID_GAP)

def make_sma_plug():
    """TPU plug that fills the SMA slot round the jack's thread, in box coordinates. Prints as
    exported after mirroring (outer face on the bed)."""
    y, z = sma_axis()
    squeeze = 0.15
    r = SMA_SLOT_R + squeeze
    zt = IH + TONGUE_H                                 # flush with the tongue: the lid's groove caps it
    inner = (xcyl(-W + SMA_RECESS - 0.01, 0.0, y, z, r)
             + box(-W + SMA_RECESS - 0.01, y - r, z, 0.0, y + r, IH))
    tongue = box(-TONGUE_W, y - r, IH - 0.01, 0.0, y + r, zt)
    rf = SMA_SLOT_R + 2.2 + squeeze
    flange = (xcyl(-W, -W + SMA_RECESS, y, z, rf) + box(-W, y - rf, z, -W + SMA_RECESS, y + rf, IH))
    plug = inner + tongue + flange
    return plug - xcyl(-W - 1, 1, y, z, 3.0)          # thread is 6.35 mm: 0.18 mm squeeze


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
    save(make_chimney(), "lens_chimney.stl")
    save(make_chimney_test(), "lens_chimney_test.stl")
    save(make_spacer(), "shield_spacer.stl")
    save(make_foot_test(), "synta_foot_test.stl")
    save(ring_part(CH_RO + 0.25, CH_COLLAR_R - 0.3, CH_RING_T), "chimney_ring_TPU.stl")
    save(ring_part(MLX_CAP_D / 2 + 0.2, MLX_FLANGE_D / 2 + 1.5, MLX_WASHER_T), "mlx_washer_TPU.stl")
    plug = make_sma_plug().rotate([0, -90, 0])
    save(plug.translate([-plug.bounding_box()[0], -plug.bounding_box()[1], -plug.bounding_box()[2]]), "sma_plug_TPU.stl")
    # panel printed outer face down: rotate so +X (outer face) becomes the bed
    panel = make_panel().rotate([0, 90, 0])
    save(panel.translate([0, 0, -panel.bounding_box()[2]]), "thermo_panel.stl")
    r_top, z0, zf = tube_geometry()
    print(f"inner box {IX:.1f} x {IY:.1f} x {IH:.1f} mm")
    print(f"outer (excl. pod and finder foot) {IX+2*W:.1f} x {IY+2*W:.1f} x {IH+F+LID_T:.1f} mm; "
          f"foot {FOOT_W} mm wide, {FOOT_Z1 - FOOT_Z0:.1f} mm long, stands {FOOT_NECK_H + FOOT_H:.0f} mm off the -Y wall")
    print(f"field stop radius {r_top:.2f} mm -> FOV {FOV_DEG:.0f} deg, "
          f"full vignetting at {2*math.degrees(math.atan((r_top+LENS_D/2)/L_OPT)):.1f} deg; "
          f"tube stop {zf:.1f} mm above its flange")
