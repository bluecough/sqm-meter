#!/usr/bin/env python3
"""JLCPCB BOM + CPL from KiCad's position file. LCSC numbers for the SMT parts JLC places."""
import csv
import sys

LCSC = {   # value -> (description, LCSC part)
    "TSL25911FN": ("ams TSL25911FN light sensor, ODFN-6", "C176812"),
    "BMP581": ("Bosch BMP581 pressure sensor, LGA-10 2x2", "C5362283"),
    "NEO-M8N-0": ("u-blox NEO-M8N GNSS module", "C6330769"),
    "SMA edge": ("Samtec SMA-J-P-H-ST-EM1 edge-launch SMA jack (straddles the board edge)", "C5199907"),
    "1x10 header": ("2.54 mm 1x10 male pin header, straight (underside, pins down into the UNO Q)", "C57369"),
    "1x8 header": ("2.54 mm 1x8 male pin header, straight (underside)", "C492407"),
    "1x6 header": ("2.54 mm 1x6 male pin header, straight (underside)", "C37208"),
    "Qwiic": ("JST SM04B-SRSS-TB side-entry 4-pin (Qwiic / STEMMA QT)", "C160404"),
    "BAT54C": ("BAT54C dual Schottky, common cathode, SOT-23", "C37704"),
    "27nH": ("27nH 0603 wirewound RF inductor (antenna bias feed)", "C98072"),
    "47pF": ("47pF 50V C0G 0603 (antenna DC block)", "C1671"),
    "10nF": ("10nF 50V X7R 0603", "C57112"),
    "10R": ("10 ohm 1% 0603", "C22859"),
    "100nF": ("100nF 50V X7R 0603", "C14663"),
    "10uF": ("10uF 10V X5R 0603", "C19702"),
    "1uF": ("1uF 50V X5R 0603 (TSL2591 decoupling, per datasheet)", "C15849"),
    "4.7k": ("4.7k 1% 0603", "C23162"),
    "10k": ("10k 1% 0603", "C25804"),
}
pos_in, bom_out, cpl_out = sys.argv[1:4]
rows = list(csv.DictReader(open(pos_in)))
groups = {}
with open(cpl_out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    for r in rows:
        if r["Val"] not in LCSC:
            continue
        w.writerow([r["Ref"], f'{float(r["PosX"]):.3f}mm', f'{float(r["PosY"]):.3f}mm',
                    "Top" if r["Side"].lower().startswith("top") else "Bottom", f'{float(r["Rot"]) % 360:.0f}'])
        groups.setdefault((r["Val"], r["Package"]), []).append(r["Ref"])
with open(bom_out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #", "Description"])
    for (val, pkg), refs in sorted(groups.items()):
        desc, part = LCSC[val]
        w.writerow([val, ",".join(sorted(refs)), pkg, part, desc])
missing = sorted({r["Val"] for r in rows} - set(LCSC))
print("BOM lines:", len(groups), "| not assembled:", missing or "none")
