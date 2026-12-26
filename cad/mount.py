"""Tilt mount, no screws: clips onto a vertical sheet-metal lip about 2 mm thick and takes the
meter by the Synta finder foot on its -Y wall, tilted 10 degrees from vertical.

    python3 mount.py        -> mount_tilt_clamp.stl (+ fit checks)

The foot drops into a dovetail channel from above until it sits on the channel's floor, and a
springy tongue in the channel's back snaps over the foot's top end; gravity keeps it seated and
the tongue stops it lifting out. Press the tongue's tab outward to lift the meter off. The lip
slides up into a slot whose thin jaw springs against it (a ridge near its lower edge grips the
metal). The same foot fits a telescope's finder shoe.

Frames: built in the box frame of sqm_case.py (the meter upright); the lip is under the channel,
running along the box's x axis and tilted by TILT_DEG about it. Exported in use orientation:
lip vertical, slot opening on the bed.
"""
import math
import numpy as np
import trimesh
import sqm_case as S
from sqm_case import box, union, Manifold, CrossSection

TILT_DEG  = 10.0     # tilt of the meter's view from vertical
LEAN      = "away"   # "away": the sky sensor leans away from the lip; "toward": over it
LIP_T     = 2.0      # sheet-metal lip thickness
LIP_CLR   = 0.4      # slot clearance (slot = LIP_T + LIP_CLR)
LIP_GRIP  = 0.4      # how far the spring jaw's ridge reaches past the lip face (its squeeze)
LIP_DEPTH = 18.0     # how far the slot goes down over the lip (the lip must be at least this tall)
JAW_T     = 6.0      # fixed jaw
SPRING_T  = 3.0      # spring jaw thickness
CEIL_T    = 4.0      # above the slot, where the lip's top edge bears
CH_CLR    = 0.3      # dovetail channel clearance round the foot
BACK_T    = 3.0      # channel back (behind the foot's wide face); the tongue is cut from it
SIDE_T    = 4.0      # channel side walls (beyond the flanks)
FLOOR_T   = 3.0      # channel floor the foot stands on
TONGUE_W  = 12.0     # latch tongue width
TONGUE_SLIT = 1.2
TONGUE_ROOT = 6.0    # tongue joins the back this far above the floor (flex length = the rest)
HOOK_D    = 2.0      # hook reach over the foot's top end
HOOK_T    = 2.5      # hook height (ramp on top, flat catch underneath)
TAB_H     = 4.0      # thumb tab above the hook
GAP       = 2.0      # between the channel floor and the clamp ceiling (filled by the web)


def frame():
    """Lip frame in box coordinates: origin on the lip's top edge, unit vectors along / across / up."""
    a = math.radians(TILT_DEG if LEAN == "away" else -TILT_DEG)
    up = np.array([0.0, -math.sin(a), math.cos(a)])      # world up, seen from the tilted meter
    across = np.array([0.0, math.cos(a), math.sin(a)])
    yb = S.FOOT_YW - CH_CLR - BACK_T                      # channel back
    ym = S.FOOT_YN - 0.5                                  # channel mouth (short of the stem)
    y_l = (yb + ym) / 2
    z_l = S.FOOT_Z0 - FLOOR_T - GAP - CEIL_T * up[2]
    return np.array([0.0, y_l, z_l]), across, up, a

def place(m):
    """Local clamp coordinates (x along the lip, s across it, h up it) -> box frame."""
    o, n, v, _ = frame()
    M = [[1, 0, 0, 0], [0, n[1], v[1], o[1]], [0, n[2], v[2], o[2]]]
    return m.transform(M)

def lbox(x0, s0, h0, x1, s1, h1):
    return place(box(x0, s0, h0, x1, s1, h1))

def channel_parts():
    xc, fw = S.FOOT_XC, S.FOOT_W
    hw = fw / 2 + CH_CLR / math.sin(math.radians(S.FOOT_ANG)) + SIDE_T
    yb = S.FOOT_YW - CH_CLR - BACK_T
    ym = S.FOOT_YN - 0.5
    z0, z1 = S.FOOT_Z0, S.FOOT_Z1
    body = box(xc - hw, yb, z0 - FLOOR_T, xc + hw, ym, z1)
    # the channel: the foot grown by the clearance, open at the top and through the mouth
    ext = lambda cs, za, zb: Manifold.extrude(cs, zb - za).translate([0, 0, za])
    dove = ext(S.foot_section(CH_CLR), z0, z1 + 20)
    stem = box(xc - S.FOOT_NECK_W / 2 - CH_CLR - 1.0, S.FOOT_YN - 0.01, z0, xc + S.FOOT_NECK_W / 2 + CH_CLR + 1.0, ym + 1, z1 + 20)
    # lead-in: flare the channel's top 2 mm so the foot finds it
    flare = Manifold.batch_hull([ext(S.foot_section(CH_CLR), z1 - 2.0, z1 - 1.99), ext(S.foot_section(CH_CLR + 0.8), z1 - 0.01, z1 + 0.01)])
    body = body - dove - stem - flare
    # latch tongue: cut free from the back on both sides and at the top; hook over the foot's top end
    yi = S.FOOT_YW - CH_CLR                                   # back's inner face
    zr = z0 + TONGUE_ROOT
    slits = [box(xc - TONGUE_W / 2 - TONGUE_SLIT, yb - 1, zr, xc - TONGUE_W / 2, yi + 0.6, z1 + 1),
             box(xc + TONGUE_W / 2, yb - 1, zr, xc + TONGUE_W / 2 + TONGUE_SLIT, yi + 0.6, z1 + 1)]
    body = body - union(slits)
    zh = z1 + 0.3                                             # hook underside, just above the foot's top
    tongue_top = box(xc - TONGUE_W / 2, yb, z1 - 0.01, xc + TONGUE_W / 2, yi, zh + HOOK_T + TAB_H)
    hook = Manifold.extrude(CrossSection([(yi - 0.01, zh), (yi + HOOK_D, zh), (yi + HOOK_D, zh + 0.5),
                                          (yi - 0.01, zh + HOOK_T)]), TONGUE_W)
    hook = hook.rotate([90, 0, 90]).translate([xc - TONGUE_W / 2, 0, 0])
    return body + tongue_top + hook, (xc - hw, xc + hw, yb, ym)

def make_mount():
    ch, (x0, x1, yb, ym) = channel_parts()
    slot = LIP_T + LIP_CLR
    s_fix, s_spr = -slot / 2 - JAW_T, slot / 2 + SPRING_T    # fixed jaw on the -s side, spring jaw on +s
    clamp = lbox(x0, s_fix, -LIP_DEPTH, x1, s_spr, CEIL_T)
    clamp = clamp - lbox(x0 - 1, -slot / 2, -LIP_DEPTH - 1, x1 + 1, slot / 2, 0)
    # free the spring jaw from the web above it, so it flexes from the ceiling down
    clamp = clamp - lbox(x0 - 1, slot / 2 + SPRING_T, -LIP_DEPTH - 1, x1 + 1, slot / 2 + SPRING_T + 5, CEIL_T + 0.01)
    # its grip ridge near the lower edge, and lead-ins on both jaws
    ridge_r = 1.5
    ridge = place(Manifold.cylinder(x1 - x0, ridge_r, ridge_r, 48).rotate([0, 90, 0])
                  .translate([x0, slot / 2 + ridge_r - LIP_CLR / 2 - LIP_GRIP, -LIP_DEPTH + 4.0]))
    clamp = clamp + (ridge ^ lbox(x0, -slot / 2, -LIP_DEPTH, x1, slot / 2 + 0.1, 0))
    for sg in (-1, 1):
        clamp = clamp - place(Manifold.batch_hull([box(x0 - 1, sg * slot / 2 - 0.01, -LIP_DEPTH + 1.5, x1 + 1, sg * slot / 2 + 0.01, -LIP_DEPTH + 1.51),
                                                   box(x0 - 1, sg * (slot / 2 + 1.2) - 0.01, -LIP_DEPTH - 0.01, x1 + 1, sg * (slot / 2 + 1.2) + 0.01, -LIP_DEPTH)]))
    # web: the channel's floor block down to the clamp's ceiling (over the fixed jaw and the slot)
    floor = box(x0, yb, S.FOOT_Z0 - FLOOR_T, x1, ym, S.FOOT_Z0 - FLOOR_T + 0.5)
    ceil = lbox(x0, s_fix, CEIL_T - 0.5, x1, slot / 2 + SPRING_T, CEIL_T)
    web = Manifold.batch_hull([floor, ceil])
    m = ch + web + clamp
    # keep the spring jaw free of the web along its whole length
    return m - lbox(x0 - 1, slot / 2 + SPRING_T, -LIP_DEPTH - 1, x1 + 1, slot / 2 + SPRING_T + 5, CEIL_T - 0.5)

def to_print(m):
    """Box frame -> use orientation (lip vertical), slot opening on the bed."""
    _, _, _, a = frame()
    r = m.transform(rot_x(a))
    return r.translate([0, 0, -r.bounding_box()[2]])

def rot_x(a):
    """Rotation about x that turns the lip's up vector to +z."""
    c, s = math.cos(a), math.sin(a)
    # up = (0, -s, c) -> (0, 0, 1)
    return [[1, 0, 0, 0], [0, c, s, 0], [0, -s, c, 0]]

def check(m):
    base, lid = S.make_base(), S.make_lid()
    meter = base + lid
    print(f"mount ∩ meter {(m ^ meter).volume():.3f} mm3 (0 = the foot sits in the channel without overlap)")
    seated = m ^ (S.make_foot() + box(S.FOOT_XC - 30, S.FOOT_YW - 5, S.FOOT_Z0 - 0.05, S.FOOT_XC + 30, -S.W, S.FOOT_Z0))
    print(f"foot end on the channel floor: {seated.volume():.2f} mm3 of 0.05 mm overlap (> 0 = touching)")
    # the hook over the foot's top
    hook_over = m ^ box(S.FOOT_XC - 20, S.FOOT_YW - 0.5, S.FOOT_Z1, S.FOOT_XC + 20, S.FOOT_YN, S.FOOT_Z1 + 1.0)
    print(f"hook over the foot top: {hook_over.volume():.1f} mm3 in the 1 mm above it")
    o, n, v, a = frame()
    lip = lbox(-50, -LIP_T / 2, -60, 150, LIP_T / 2, 0)
    print(f"lip ∩ mount {(lip ^ m).volume():.2f} mm3 (the ridge's squeeze is the only overlap); lip ∩ meter {(lip ^ meter).volume():.3f}")
    up = np.array(v)
    print(f"meter view {math.degrees(math.acos(up[2])):.1f}° from vertical, leaning "
          f"{'away from' if LEAN == 'away' else 'toward'} the lip; lip top edge {o[1] + S.W:+.1f} mm from the -Y wall")
    com = np.array([S.IX / 2, S.IY / 2, 16.0])
    print(f"meter's centre of mass {np.dot(com - o, n):+.1f} mm across from the lip, {np.dot(com - o, v):+.1f} mm above its top edge")
    pr = to_print(m)
    mm = pr.to_mesh(); t = trimesh.Trimesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts))
    zmin = t.bounds[0][2]; nrm, c, ar = t.face_normals, t.triangles_center, t.area_faces
    bad = (nrm[:, 2] < -0.72) & (c[:, 2] > zmin + 0.3)
    print(f"print (lip slot on the bed): {ar[bad].sum():.0f} mm2 facing down steeper than 45° at heights "
          f"{sorted(set(np.round(c[bad, 2] - zmin, 0).tolist()))[:12]}; size {np.round(t.extents, 1)}; "
          f"{m.volume() / 1000:.1f} cm3; watertight {t.is_watertight}")
    # spring jaw stress at the ridge's squeeze (cantilever from the ceiling)
    L, tt, E = LIP_DEPTH - 4.0, SPRING_T, 2000.0
    d = LIP_GRIP
    strain = 1.5 * tt * d / L ** 2
    force = 3 * E * ((S.FOOT_W + 2 * SIDE_T) * tt ** 3 / 12) * d / L ** 3
    print(f"spring jaw: {strain * 100:.2f} % strain, about {force:.0f} N on the lip (PETG)")
    tl = S.FOOT_Z1 - S.FOOT_Z0 - TONGUE_ROOT
    print(f"latch tongue: {1.5 * BACK_T * (HOOK_D + CH_CLR) / tl ** 2 * 100:.2f} % strain when it springs past the foot")
    return pr

if __name__ == "__main__":
    m = make_mount()
    pr = check(m)
    S.save(pr, "mount_tilt_clamp.stl")
    print("wrote mount_tilt_clamp.stl")
