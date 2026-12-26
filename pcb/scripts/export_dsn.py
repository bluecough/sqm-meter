#!/usr/bin/env python3
"""Export the Specctra DSN for routing. GND is left to the ground pours (except at the small
chips, whose ground pads the pours can't reach). The antenna line is already drawn and locked."""
import sys
import pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
for fp in b.GetFootprints():
    for p in fp.Pads():
        n = p.GetNetname()
        if n == "GND" and fp.GetReference() not in ("U2", "C7", "C8", "U4", "C5", "C6", "U3", "C4", "J4", "J13"):
            p.SetNetCode(0)
assert pcbnew.ExportSpecctraDSN(b, sys.argv[2])
