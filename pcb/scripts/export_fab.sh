#!/bin/sh
# Make the JLCPCB order files from sqm-shield.kicad_pcb:
#   fab/sqm-shield-gerbers.zip   upload this for the bare board
#   fab/sqm-shield-bom.csv       BOM for SMT assembly (top side)
#   fab/sqm-shield-cpl.csv       pick-and-place positions for SMT assembly
# Run from pcb/:  sh scripts/export_fab.sh
set -e
HERE=$(dirname "$0")
PCB=sqm-shield.kicad_pcb
rm -rf fab && mkdir -p fab/gerbers
kicad-cli pcb export gerbers --no-x2 --no-netlist --subtract-soldermask --use-drill-file-origin \
  -l F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts -o fab/gerbers/ "$PCB" >/dev/null
kicad-cli pcb export drill --format excellon --excellon-units mm --excellon-separate-th \
  -o fab/gerbers/ "$PCB" >/dev/null
(cd fab/gerbers && zip -q ../sqm-shield-gerbers.zip *)
kicad-cli pcb export pos --side front --format csv --units mm --smd-only -o fab/pos.csv "$PCB" >/dev/null
python3 "$HERE/make_bom.py" fab/pos.csv fab/sqm-shield-bom.csv fab/sqm-shield-cpl.csv
kicad-cli pcb export step --subst-models -f -o fab/sqm-shield.step "$PCB" >/dev/null
rm -rf fab/gerbers fab/pos.csv
ls -la fab
