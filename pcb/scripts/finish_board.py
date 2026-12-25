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
for netnode in find(find(routes, "network_out")[0], "net"):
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
        via = pcbnew.PCB_VIA(b)
        via.SetPosition(pcbnew.VECTOR2I(int(float(v[2]) * scale), int(-float(v[3]) * scale)))
        via.SetWidth(pcbnew.FromMM(0.6)); via.SetDrill(pcbnew.FromMM(0.3))
        via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); via.SetNet(n)
        b.Add(via); n_via += 1
print("imported", n_tr, "track segments,", n_via, "vias")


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
    o = z.Outline()
    o.NewOutline()
    m = pcbnew.FromMM(0.5)
    for x, y in [(bb.GetLeft() - m, bb.GetTop() - m), (bb.GetRight() + m, bb.GetTop() - m),
                 (bb.GetRight() + m, bb.GetBottom() + m), (bb.GetLeft() - m, bb.GetBottom() + m)]:
        o.Append(int(x), int(y))
    b.Add(z)

pcbnew.ZONE_FILLER(b).Fill(b.Zones())
b.Save(out)
pcbnew.WriteDRCReport(b, rpt, pcbnew.EDA_UNITS_MILLIMETRES, True)
print(open(rpt).read()[-1500:])
