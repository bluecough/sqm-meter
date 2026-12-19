"""Tilt mount: bolts to the base's two mounting tabs, tilts the meter 10 degrees, and clamps onto
a vertical sheet-metal lip about 2 mm thick.

    python3 mount.py        -> mount_tilt_clamp.stl (+ fit checks)

Box frame: the base's own coordinates (underside at z = -F). Lip frame: the lip is the plane
x = 0 (thickness LIP_T), its top edge along y at z = 0, metal below. The meter's long axis runs
along the lip. LEAN picks which way the sky sensor leans: "pod" puts the pod side (+x) low and
the sensor leans toward it; "usb" is the mirror image. The clamp screws go in the jaw on the
high side, where there's room for a screwdriver under the meter.
"""
import math
import numpy as np
import trimesh
import sqm_case as S
from sqm_case import box, cyl, union, Manifold

TILT_DEG  = 10.0     # tilt of the meter from level
LEAN      = "pod"    # "pod": sensor leans toward the pod side (pod side low); "usb": the other way
LIP_T     = 2.0      # sheet-metal lip thickness
LIP_CLR   = 0.4      # slot clearance (slot = LIP_T + LIP_CLR)
LIP_DEPTH = 18.0     # how far the slot goes down over the lip (the lip must be at least this tall)
JAW_T     = 7.0      # clamp wall thickness (the screw side holds an M4 nut)
CEIL_T    = 4.0      # material above the slot, where the lip's top edge bears
GAP_MIN   = 6.0      # web height at the low side, between the clamp top and the pad
PAD_T     = 5.0      # plate under the box
PAD_X     = (8.0, 62.0)            # pad extent under the box (box frame x)
COM_X     = 42.0     # put the lip under this box x (≈ centre of mass incl. lid and board)
RIB_T     = 5.0
RIB_Y     = (2.5, 24.0, 46.5, 69.0, 90.5)
SCREW_Y   = (24.0 - 11.5, 69.0 + 11.5)   # clamp screws, between the ribs
M4_HOLE, M4_NUT_AF, M4_NUT_T = 4.5, 7.0, 3.2
EAR_HOLES = [(S.EAR_X[0], -S.W - 5.5), (S.EAR_X[0], S.IY + S.W + 5.5)]

def tilt_transform():
    """4x4 matrix taking box-frame points to lip-frame points."""
    sgn = 1 if LEAN == "pod" else -1
    a = math.radians(sgn * TILT_DEG)            # positive about +y: the +x (pod) side goes down
    R = np.array([[math.cos(a), 0, math.sin(a), 0], [0, 1, 0, 0], [-math.sin(a), 0, math.cos(a), 0], [0, 0, 0, 1]])
    T0 = np.eye(4); T0[:3, 3] = [-COM_X, -S.IY / 2, S.F + PAD_T]       # pad underside at COM_X -> origin
    M = R @ T0
    # lift so the pad underside clears the clamp top by GAP_MIN at its lowest corner
    corners = np.array([[x, y, -S.F - PAD_T, 1] for x in PAD_X for y in (0, S.IY)])
    zmin = (M @ corners.T)[2].min()
    T1 = np.eye(4); T1[:3, 3] = [0, S.IY / 2 - S.IY / 2, (CEIL_T + GAP_MIN) - zmin]
    return T1 @ M

def xf(m, M):
    return m.transform(M[:3, :].tolist())

def pad_box_frame():
    """Plate under the base, box frame; hull of the body area and the two tab discs."""
    z0, z1 = -S.F - PAD_T, -S.F
    body = box(PAD_X[0], 0, z0, PAD_X[1], S.IY, z1)
    tabs = [cyl(x, y, z0, z1, 7.5) for x, y in EAR_HOLES]
    pad = Manifold.batch_hull([body, *tabs])
    return pad - union([cyl(x, y, z0 - 1, z1 + 1, M4_HOLE / 2) for x, y in EAR_HOLES])

def make_mount():
    M = tilt_transform()
    slot_w = LIP_T + LIP_CLR
    cx0, cx1 = -slot_w / 2 - JAW_T, slot_w / 2 + JAW_T
    yo = S.IY / 2                                 # box y -> lip y
    y0, y1 = RIB_Y[0] - RIB_T / 2 - yo, RIB_Y[-1] + RIB_T / 2 - yo
    top = CEIL_T
    # clamp: block with the slot, 45-degree chamfers on its top edges
    ch = 2.0                                      # steep top chamfers: still >45 deg with the tilt
    clamp = Manifold.batch_hull([box(cx0, y0, -LIP_DEPTH, cx1, y1, top - 4),
                                 box(cx0 + ch, y0, -LIP_DEPTH, cx1 - ch, y1, top)])
    clamp = clamp - box(-slot_w / 2, y0 - 1, -LIP_DEPTH - 1, slot_w / 2, y1 + 1, 0)
    # lead-in so it slides over the lip easily
    clamp = clamp - Manifold.batch_hull([box(-slot_w / 2, y0 - 1, -LIP_DEPTH + 1.5, slot_w / 2, y1 + 1, -LIP_DEPTH + 1.51),
                                         box(-slot_w / 2 - 1.2, y0 - 1, -LIP_DEPTH - 0.01, slot_w / 2 + 1.2, y1 + 1, -LIP_DEPTH)])
    pad = xf(pad_box_frame(), M)
    # pad underside strips (box frame) for the hulls
    def pad_strip(xa, xb, ya, yb):
        return xf(box(xa, ya, -S.F - PAD_T, xb, yb, -S.F - PAD_T + 0.5), M)
    web = []
    for yr in RIB_Y:                                  # ribs across the lip, full pad width
        web.append(Manifold.batch_hull([pad_strip(PAD_X[0] + 1, PAD_X[1] - 1, yr - RIB_T / 2, yr + RIB_T / 2),
                                        box(cx0 + ch, yr - RIB_T / 2 - yo, top - 0.5, cx1 - ch, yr + RIB_T / 2 - yo, top)]))
    hw = (cx1 - cx0) / 2 - ch                     # spine as wide as the clamp top: no ledges to bridge
    web.append(Manifold.batch_hull([pad_strip(COM_X - hw, COM_X + hw, y0 + yo, y1 + yo),   # spine along the lip
                                    box(-hw, y0, top - 0.5, hw, y1, top)]))
    m = clamp + union(web) + pad
    # clamp screws: M4 through the jaw on the high side, nut trapped in it, slot open at its lower edge
    side = -1 if LEAN == "pod" else 1          # high side: -x when the pod side is low
    zs = -LIP_DEPTH / 2
    xn = side * (slot_w / 2 + JAW_T / 2)
    nut_w = M4_NUT_AF + 0.3
    cut = []
    for ys in SCREW_Y:
        ys -= S.IY / 2
        cut.append(Manifold.cylinder(JAW_T + 2, M4_HOLE / 2, M4_HOLE / 2, 32).rotate([0, 90, 0]).translate([slot_w / 2 - 0.5 if side > 0 else -(slot_w / 2 - 0.5) - (JAW_T + 2), ys, zs]))
        cut.append(box(xn - (M4_NUT_T + 0.3) / 2, ys - nut_w / 2, -LIP_DEPTH - 1, xn + (M4_NUT_T + 0.3) / 2, ys + nut_w / 2, zs + nut_w / 2 / math.cos(math.radians(30)) - 0.3))
    return m - union(cut), M

def check(m, M):
    base, lid = S.make_base(), S.make_lid()
    asm = xf(base + lid, M)
    print(f"mount∩box {(m ^ asm).volume():.3f} mm3 (0 = the box sits on the pad without overlap)")
    # contact: thin layer just under the base underside should overlap the pad
    layer = xf(box(-10, -20, -S.F - 0.3, 110, 120, -S.F - 0.01), M)
    print(f"pad contact area under the base ≈ {(layer ^ m).volume() / 0.29:.0f} mm2")
    for x, y in EAR_HOLES:
        p = M @ np.array([x, y, -S.F, 1])
        print(f"tab hole ({x:.1f},{y:.1f}) -> lip frame ({p[0]:.1f},{p[1]:.1f},{p[2]:.1f})")
    lip = box(-LIP_T / 2, -50, -60, LIP_T / 2, 150, 0)
    print(f"lip∩mount {(lip ^ m).volume():.3f} mm3; slot {LIP_T + LIP_CLR:.1f} mm for a {LIP_T} mm lip, {LIP_DEPTH} mm deep")
    n = np.array(M[:3, :3]) @ np.array([0, 0, 1])
    print(f"sensor axis tilt {math.degrees(math.acos(n[2])):.1f}° from vertical, leaning toward {'-x (USB side)' if n[0] < 0 else '+x (pod side)'}")
    tube_top = M @ np.array([S.TUBE_C[0], S.TUBE_C[1], 75, 1])
    lo = np.asarray(asm.to_mesh().vert_properties)[:, :3]
    print(f"meter's lowest point {lo[:, 2].min():+.1f} mm vs the lip top, at x {lo[lo[:, 2].argmin(), 0]:+.1f} mm from the lip")
    print(f"tube top {tube_top[0]:+.1f} mm sideways from the lip; COM_X under lip")
    # printability, pad face down
    flip = m.rotate([0, 180 - TILT_DEG * 0, 0])
    # print orientation: pad top on the bed -> rotate the pad plane to horizontal, upside down
    a = math.radians(TILT_DEG)
    pr = xf(m, np.linalg.inv(M)).mirror([0, 0, 1])          # back to the box frame, flipped
    mm = pr.to_mesh(); t = trimesh.Trimesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts))
    zmin = t.bounds[0][2]; nrm, c, ar = t.face_normals, t.triangles_center, t.area_faces
    bad = (nrm[:, 2] < -0.75) & (c[:, 2] > zmin + 0.3)
    hs = sorted(set(np.round(c[bad, 2] - zmin, 0).tolist()))
    print(f"print (pad face down): {ar[bad].sum():.0f} mm2 of >45° overhang at heights {hs[:10]}; size {np.round(t.extents, 1)}; volume {m.volume() / 1000:.1f} cm3")
    return pr

if __name__ == "__main__":
    m, M = make_mount()
    pr = check(m, M)
    zmin = pr.bounding_box()[2] if False else None
    mm = pr.to_mesh(); v = np.asarray(mm.vert_properties)[:, :3]
    out = pr.translate([0, 0, -v[:, 2].min()])
    S.save(out, "mount_tilt_clamp.stl")
    print("wrote mount_tilt_clamp.stl")
