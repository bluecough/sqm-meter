#!/usr/bin/env python3
"""Import the Freerouting session, add ground pours on both layers, fill, run DRC.
python3 finish_board.py unrouted.kicad_pcb board.ses out.kicad_pcb drc.txt"""
import sys
import pcbnew

src, ses, out, rpt = sys.argv[1:5]
b = pcbnew.LoadBoard(src)


def sexp(text):
    """Tiny s-expression reader (enough for Specctra .ses)."""
    import re
    toks = re.findall(r'\(|\)|"[^"]*"|[^\s()]+', text)
    stack = [[]]
    for t in toks:
        if t == "(":
            stack.append([])
        elif t == ")":
            v = stack.pop()
            stack[-1].append(v)
        else:
            stack[-1].append(t.strip('"'))
    return stack[0][0]


def find(node, key):
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == key]


tree = sexp(open(ses).read())
routes = find(tree, "routes")[0]
res = find(routes, "resolution")[0]
scale = {"um": 1000}[res[1]] / int(res[2])             # session units -> nm
LAYERS = {"F.Cu": pcbnew.F_Cu, "B.Cu": pcbnew.B_Cu}
n_tr = n_via = 0
FIXED = ("RF_ANT", "RF_IN")                     # drawn by build_board.py, locked
have_vias = [v.GetPosition() for v in b.GetTracks() if v.GetClass() == "PCB_VIA"]
for netnode in find(find(routes, "network_out")[0], "net"):
    if netnode[1] in FIXED:
        continue
    n = b.FindNet(netnode[1])
    for w in find(netnode, "wire"):
        path = find(w, "path")[0]
        layer, width = LAYERS[path[1]], int(float(path[2]) * scale)
        xy = [float(v) for v in path[3:]]
        pts = [(int(xy[i] * scale), int(-xy[i + 1] * scale)) for i in range(0, len(xy), 2)]
        for a, c in zip(pts, pts[1:]):
            t = pcbnew.PCB_TRACK(b)
            t.SetStart(pcbnew.VECTOR2I(*a)); t.SetEnd(pcbnew.VECTOR2I(*c))
            t.SetWidth(width); t.SetLayer(layer); t.SetNet(n)
            b.Add(t); n_tr += 1
    for v in find(netnode, "via"):
        vx, vy = int(float(v[2]) * scale), int(-float(v[3]) * scale)
        if any(abs(vx - h.x) < 50000 and abs(vy - h.y) < 50000 for h in have_vias):
            continue                                # one of build_board.py's stitching vias
        via = pcbnew.PCB_VIA(b)
        via.SetPosition(pcbnew.VECTOR2I(int(float(v[2]) * scale), int(-float(v[3]) * scale)))
        via.SetWidth(pcbnew.FromMM(0.6)); via.SetDrill(pcbnew.FromMM(0.3))
        via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); via.SetNet(n)
        b.Add(via); n_via += 1
print("imported", n_tr, "track segments,", n_via, "vias")


def drop_stubs():
    """Remove router leftovers: track segments with an end that touches nothing."""
    removed = 0
    seen = set()
    for t in [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK"]:
        key = (t.GetLayer(), t.GetNetCode(), *sorted([(t.GetStart().x, t.GetStart().y), (t.GetEnd().x, t.GetEnd().y)]))
        if key in seen:
            b.Remove(t)
            removed += 1
        seen.add(key)
    while True:
        tracks = [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK"]
        ends = {}
        for t in tracks:
            for pnt in (t.GetStart(), t.GetEnd()):
                k = (pnt.x // 1000, pnt.y // 1000, t.GetLayer())
                ends[k] = ends.get(k, 0) + 1
        vias = [(v.GetPosition().x // 1000, v.GetPosition().y // 1000) for v in b.GetTracks() if v.GetClass() == "PCB_VIA"]

        def anchored(pnt, layer, net):
            if ends[(pnt.x // 1000, pnt.y // 1000, layer)] > 1 or (pnt.x // 1000, pnt.y // 1000) in vias:
                return True
            for fp in b.GetFootprints():
                for pd in fp.Pads():
                    if pd.GetNetCode() == net and pd.IsOnLayer(layer) and pd.HitTest(pnt):
                        return True
            return False
        dead = [t for t in tracks if not t.IsLocked() and not (anchored(t.GetStart(), t.GetLayer(), t.GetNetCode()) and anchored(t.GetEnd(), t.GetLayer(), t.GetNetCode()))]
        if not dead:
            return removed
        for t in dead:
            b.Remove(t)
        removed += len(dead)


print("removed", drop_stubs(), "dangling stubs")




gnd = b.FindNet("GND")
bb = b.GetBoardEdgesBoundingBox()
for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
    z = pcbnew.ZONE(b)
    z.SetLayer(layer)
    z.SetNet(gnd)
    z.SetIsFilled(False)
    z.SetLocalClearance(pcbnew.FromMM(0.25))
    z.SetMinThickness(pcbnew.FromMM(0.2))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetThermalReliefGap(pcbnew.FromMM(0.3))
    z.SetThermalReliefSpokeWidth(pcbnew.FromMM(0.35))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)   # drop copper islands no pad ties to ground
    o = z.Outline()
    o.NewOutline()
    m = pcbnew.FromMM(0.5)
    for x, y in [(bb.GetLeft() - m, bb.GetTop() - m), (bb.GetRight() + m, bb.GetTop() - m),
                 (bb.GetRight() + m, bb.GetBottom() + m), (bb.GetLeft() - m, bb.GetBottom() + m)]:
        o.Append(int(x), int(y))
    b.Add(z)

pcbnew.ZONE_FILLER(b).Fill(b.Zones())


def stitch():
    """Ground-stitching via in every pour piece on one side, at a spot well inside the pours on
    both sides, so no piece of the ground pour is left on its own."""
    zs = {z.GetLayer(): z for z in b.Zones() if not z.GetIsRuleArea()}
    added = 0
    for la, lb in ((pcbnew.F_Cu, pcbnew.B_Cu), (pcbnew.B_Cu, pcbnew.F_Cu)):
        fa, fb = zs[la].GetFilledPolysList(la), zs[lb].GetFilledPolysList(lb)
        for i in range(fa.OutlineCount()):
            piece = pcbnew.SHAPE_POLY_SET()
            piece.AddOutline(fa.Outline(i))
            for j in range(fa.HoleCount(i)):
                piece.AddHole(fa.Hole(i, j))
            if piece.Area() < pcbnew.FromMM(1) ** 2 * 4:
                continue
            if any(v.GetClass() == "PCB_VIA" and v.GetNetname() == "GND" and piece.Contains(v.GetPosition())
                   for v in b.GetTracks()):
                continue
            inner = piece.CloneDropTriangulation()
            inner.Deflate(pcbnew.FromMM(0.55), 16)
            spot = None
            for k in range(inner.OutlineCount()):
                for n in range(inner.Outline(k).PointCount()):
                    pt = inner.Outline(k).CPoint(n)
                    if fb.Contains(pt) and fb.Collide(pt, pcbnew.FromMM(0.0)) and \
                       all(fb.Contains(pcbnew.VECTOR2I(pt.x + dx, pt.y + dy))
                           for dx, dy in ((550000, 0), (-550000, 0), (0, 550000), (0, -550000))):
                        spot = pt
                        break
                if spot:
                    break
            if spot is None:
                continue
            v = pcbnew.PCB_VIA(b)
            v.SetPosition(pcbnew.VECTOR2I(spot.x, spot.y))
            v.SetWidth(pcbnew.FromMM(0.6)); v.SetDrill(pcbnew.FromMM(0.3))
            v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); v.SetNet(gnd)
            b.Add(v)
            added += 1
    return added


n_st = stitch()
if n_st:
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
print("stitching vias added:", n_st)
b.Save(out)
pcbnew.WriteDRCReport(b, rpt, pcbnew.EDA_UNITS_MILLIMETRES, True)
print(open(rpt).read()[-1500:])
