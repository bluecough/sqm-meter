#!/usr/bin/env python3
"""Export the Specctra DSN for routing, leaving GND out (the ground pours connect it)."""
import sys
import pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
for fp in b.GetFootprints():
    for p in fp.Pads():
        if p.GetNetname() == "GND" and fp.GetReference() not in ("U2", "C2"):   # keep the LGA ground routed
            p.SetNetCode(0)
assert pcbnew.ExportSpecctraDSN(b, sys.argv[2])
