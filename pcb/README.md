# SQM daughter board

A shield for the Arduino UNO Q that carries the meter's sensors, so it goes together with no
jumper wires: the board plugs straight into the UNO Q's headers.

![Top](images/board-top.png)

## v2 and v3

**v2** (the boards ordered in December 2026) has its UNO Q header holes and mounting holes
mirrored: they were taken from KiCad's `Arduino_UNO_R3` footprint, which is drawn as seen from
underneath. Its power/analog row is along the top edge and its digital row along the bottom, the
other way round from the UNO Q, so **v2 can't plug in**. Everything else on v2 works: it
hangs under the lid on four spacers and connects to the UNO Q with a 7-wire harness (below).
The case in `cad/` on this branch is built for that. v2's order files are in commit `b3c4a3f`.

**v3** (the files in `fab/` now) puts the headers and holes where the UNO Q has them, seen from
above with its USB-C on the left: digital row along the top, power/analog along the bottom.
The parts stay where they were; the Qwiic socket moved 6 mm and C3 sits by the 3.3 V pin. v3
also has a **second Qwiic socket, J13**, on the left edge (below).
Header pins and holes are checked against the UNO R3 drawing (3V3, SCL, SDA, D0, D1, D2
all land on the UNO Q's own pins). v3 plugs straight in; it needs its own case layout, not made
yet.

## v2 in the case: Qwiic cable plus 3 wires (simplest)

The board's Qwiic socket **J4** is wired straight to its 3.3 V, GND, SDA and SCL, so one Qwiic
cable powers the board and carries every I2C part on it (TSL2591, BMP581, MLX90614, LSM9DS1). The
UNO Q has one Qwiic connector and the Modulino Thermo uses it, so chain them:
**UNO Q → Modulino Thermo → J4** (the Modulino has two Qwiic sockets; no addresses clash). The
sketch looks for every sensor on both buses, so nothing needs changing in software.

Only the GPS's serial line isn't on Qwiic (its I2C pins are left open on v2), so add three
wires, about 15 cm, soldered into v2's holes from underneath, with a 3-pin **right-angle** male
header piece at the UNO Q end:

| v2 hole | Wire to UNO Q pin |
|---|---|
| bottom edge, group of 8, hole 8 | **D0** (UNO Q RX, from the GPS's TX) |
| bottom edge, group of 8, hole 7 | **D1** (UNO Q TX, to the GPS's RX) |
| bottom edge, group of 8, hole 6 | **D2** (GPS PPS; optional, the software doesn't use it yet) |

The Qwiic cable carries the common ground, so the GPS wires need no ground of their own. Hold
v2 component side up with the SMA jack on the left to count the holes (see below). The board
draws about 35–70 mA at 3.3 V, mostly the GPS while it gets a fix.

## v2 in the case: the full harness (no Qwiic cable)

Solder 7 wires, about 15 cm long, into v2's header holes (from underneath, solder on top). At
the UNO Q end, use **right-angle** 2.54 mm male header pins (they sit only ~3 mm above the
sockets, under the board): a 3-pin piece for D2 D1 D0, a 2-pin piece for SCL SDA, and a 4-pin
piece for 3V3 5V GND GND with the 5V pin snipped off.

Hold v2 component side up with the SMA jack on the left. The **top** edge has 14 holes (8 then
6), the **bottom** edge 18 (10 then 8). Count holes from the left of each group:

| v2 hole | Wire to UNO Q pin |
|---|---|
| top edge, group of 8, hole 4 | **3V3** |
| top edge, group of 8, hole 6 | **GND** |
| bottom edge, group of 10, hole 1 | **SCL** (next to AREF on the UNO Q) |
| bottom edge, group of 10, hole 2 | **SDA** |
| bottom edge, group of 8, hole 6 | **D2** (GPS PPS) |
| bottom edge, group of 8, hole 7 | **D1** (UNO Q TX, to the GPS's RX) |
| bottom edge, group of 8, hole 8 | **D0** (UNO Q RX, from the GPS's TX) |

Leave the 5V hole (top edge, group of 8, hole 5) unconnected. The interrupt holes (bottom edge,
group of 8, holes 3 to 5 = D5, D4, D3) only matter if you bridge the INT jumpers. Before
powering up, check with a meter that 3V3 and GND on the board aren't shorted, and that each wire
reaches the right UNO Q pin.

| Part | How it's fitted | Connection |
|---|---|---|
| **TSL2591 light sensor** | the ams **TSL25911FN** chip itself, centred under the light tube | I2C 0x29, INT to D3 (jumper) |
| **NEO-M8N GPS** | the u-blox module itself, soldered flat, with an edge-launch **SMA** antenna jack | TXD to D0, RXD to D1, TIMEPULSE (PPS) to D2 |
| **BMP581 pressure sensor** | the Bosch chip (successor to the BMP388; the pads also take a BMP388 or BMP390) | I2C 0x47, INT to D5 (jumper) |
| **MLX90614ESF-BAA** IR cloud sensor | TO-39, soldered through the board, needs its own opening in the lid | I2C (SMBus) 0x5A |
| **Accelerometer / IMU (optional)** | sockets and holes for the Adafruit **LSM9DS1** (3387), two **Qwiic / STEMMA QT** sockets (v3), and 0.1" I2C pads | I2C; LSM9DS1 INT1 to D4 (jumper) |

The Modulino Thermo stays on the UNO Q's own Qwiic connector, as now.

JLCPCB solders the TSL2591, NEO-M8N, BMP581, the UNO Q header pins, the SMA jack, the Qwiic
sockets and all the small parts. You solder the MLX90614 and, if you want them, the LSM9DS1
sockets and a backup-cell lead.

Everything runs from the UNO Q's 3.3 V pin and shares the header I2C bus (the SDA / SCL pins
next to AREF), with 4.7 kΩ pull-ups on the board (R1, R2). A4 and A5 are left unconnected: on
the UNO Q they are a separate I2C bus, not the same pins as SDA / SCL as on an UNO R3.

I2C addresses on the bus: TSL2591 0x29, BMP581 0x47, MLX90614 0x5A, LSM9DS1 0x6B and 0x1E (and
the Modulino Thermo, on its own Qwiic bus, 0x44). No clashes.

## GPS antenna

The NEO-M8N's antenna input goes to an edge-launch **SMA jack** (J5) on the left edge, through a
47 pF DC block, so the SMA cable or adapter you use with the NEO-7M plugs straight in. The jack
straddles the board edge (centre pin on top, ground legs top and bottom). It's in the assembly
files as the Samtec SMA-J-P-H-ST-EM1 (LCSC C5199907), the part the footprint is drawn for. If
JLCPCB won't fit it, or it's out of stock, buy the same part (DigiKey, Mouser) and solder it
yourself; another edge-launch SMA jack for 1.6 mm boards with 5.66 mm ground-leg spacing also fits.

- **Passive antenna:** leave **ANT PWR** (JP6) open.
- **Active antenna** (one that takes power through the cable, like most helix and puck GPS
  antennas sold with an LNA): bridge **ANT PWR** with solder. The module then feeds its
  antenna supply (VCC_RF, about 3 V) up the cable through 10 Ω and a 27 nH choke, decoupled by
  10 nF, following u-blox's active-antenna design.

Don't bridge JP6 with a passive antenna: some are a DC short, which would load VCC_RF.

The board keeps signal tracks out from under the GPS module and keeps solid ground under the
antenna line, as u-blox recommends.

**Backup supply:** V_BCKP is fed from 3.3 V through a BAT54C, so the module works with nothing
else fitted (it cold-starts, about 30 s to a fix, after a power cut). For faster warm starts after
a power cut, solder a 3 V coin cell's leads to the **CELL + -** pads (J8); the diode picks
whichever is higher, so the cell is only used when the board is off.

The NEO-M8N talks at 9600 baud NMEA by default, like the NEO-7M, so the sketch doesn't need
changing for it.

## Accelerometer / IMU (optional)

- **Adafruit LSM9DS1 (3387, classic blue board, 33 x 20 mm):** solder a 1x9 and a 1x5 female
  socket at J6 and J7 and plug it in face up, pin labels matching the silkscreen (pin order is
  from Adafruit's own board file). Four M2.5 holes sit under its mounting holes for standoffs cut
  to the socket height. Only VIN, GND, SDA, SCL and INT1 are wired; the module's own pull-ups set
  I2C mode. It runs from 3.3 V on VIN. The newer black STEMMA QT LSM9DS1 (4634) has a different
  footprint: use the Qwiic socket for that one.
- **Any Qwiic / STEMMA QT breakout** (Adafruit LIS3DH, LIS2DH12, ADXL343, MMA8451, SparkFun
  Qwiic boards...): plug a Qwiic cable into J4 at the right edge or, on v3, J13 at the left edge.
  The two sockets are wired in parallel (3.3 V, GND, SDA, SCL), so the board can sit in the
  middle of a Qwiic chain: the UNO Q (or the Modulino) on one, another Qwiic board on the other.
  J13 sits under the LSM9DS1 module, which stands 8.5 mm up on its sockets, so its plug goes in
  from the side with the module fitted. (The right edge has no room for a second socket: the
  UNO's mounting hole is above J4 and the MLX90614 below it.) Every Qwiic board on the chain
  shares the bus, so check its address doesn't clash with 0x29, 0x47, 0x5A, 0x6B or 0x1E.
- **Anything else on I2C:** the 4 pads at J3 (3V3, GND, SDA, SCL).

## Why chips, not modules

The TSL25911FN on the board is the same sensor chip as on the breakout, so it responds the same.
The BMP581 is Bosch's newer pressure sensor, more precise than the BMP388 (used because the
BMP388 and BMP390 were out of stock); its pins sit exactly where the BMP388's do, checked against
Adafruit's BMP388 and SparkFun's BMP581 board files, so either chip fits.

The meter's calibration also depends on the optics in front of the light chip
(the window and the tube), and those change with the new case, so do one calibration session
against your reference meter after the swap.

The light sensor sits in a copper pour on both layers (copper blocks light; bare FR4 doesn't), so
order the board with **black solder mask** too. Keep the UNO Q's LED matrix off at night.

## Ordering (JLCPCB)

Files are in `fab/`:

| File | Use |
|---|---|
| `sqm-shield-gerbers.zip` | upload for the board: 2 layers, 1.6 mm, **black** solder mask, ENIG (best for the small chips) |
| `sqm-shield-bom.csv` | BOM for **PCB Assembly**, top side |
| `sqm-shield-cpl.csv` | pick-and-place positions for the assembly |
| `sqm-shield.step` | 3D outline of the board (for the case design) |

1. Upload `sqm-shield-gerbers.zip`. Board size reads 68.6 x 53.3 mm.
2. Turn on **PCB Assembly**, top side, then upload the BOM and CPL.
3. The UNO Q header pins (J9 to J12) are through-hole parts on the underside, so JLCPCB solders
   them by hand: the order may switch to Standard PCBA or add a through-hole fee. If you'd rather
   not pay it, untick them and solder 1x10, 1x8, 1x8 and 1x6 male headers yourself, plastic under
   the board and long pins pointing down.
4. Check stock. The extended parts are the TSL25911FN (C176812), NEO-M8N-0 (C6330769), BMP581
   (C5362283), SMA jack (C5199907), Qwiic socket (C160404), BAT54C (C37704) and 27 nH inductor
   (C98072). The SMA jack's legs are soldered on both sides of the board, so JLCPCB's review may
   ask for its hand-soldering option at a small extra cost.
5. In the placement preview, check each chip's pin-1 dot sits on the board's pin-1 mark (U1
   TSL2591, U2 BMP581, U4 NEO-M8N, D1 BAT54C), and that the Qwiic sockets' openings face the
   board's edges (J4 the right edge, J13 the left). JLC's rotation convention differs for some packages; rotate in the preview
   if one is off.

Parts placed by JLC:

| Ref | Part | LCSC |
|---|---|---|
| U1 | TSL25911FN light sensor | C176812 |
| U2 | BMP581 pressure sensor | C5362283 |
| U4 | NEO-M8N-0 GPS module | C6330769 |
| J9, J12 | 1x8 male pin headers, 2.54 mm, on the underside (pins down into the UNO Q) | C492407 |
| J10 | 1x6 male pin header, 2.54 mm, underside | C37208 |
| J11 | 1x10 male pin header, 2.54 mm, underside | C57369 |
| J5 | Samtec SMA-J-P-H-ST-EM1 edge-launch SMA jack | C5199907 |
| J4, J13 | JST SM04B-SRSS-TB (Qwiic) | C160404 |
| D1 | BAT54C | C37704 |
| L1 | 27 nH 0603 | C98072 |
| C9 | 47 pF 0603 C0G | C1671 |
| C10 | 10 nF 0603 | C57112 |
| R4 | 10 Ω 0603 | C22859 |
| C1 | 1 µF 0603 (TSL2591 decoupling, as its datasheet asks) | C15849 |
| C4, C6, C7, C8 | 100 nF 0603 | C14663 |
| C3, C5 | 10 µF 0603 | C19702 |
| R1, R2 | 4.7 kΩ 0603 (I2C pull-ups) | C23162 |
| R3 | 10 kΩ 0603 (TSL2591 INT pull-up) | C25804 |

You solder (through-hole):

| Ref | Part |
|---|---|
| U3 | MLX90614ESF-BAA (3 V version) |
| J6, J7 | optional: 1x9 and 1x5 female sockets, 2.54 mm, for the LSM9DS1 |
| J3 | optional 1x4 header |
| J8 | optional coin-cell leads (+ on the square pad) |

## Assembly notes

- **SMA jack** (if you fit it yourself): slide it onto the board edge so the centre pin lies on the centre pad, solder the
  centre pin and the two ground legs on top, then the two ground legs underneath.
- **MLX90614:** the pads are labelled SCL, SDA, VDD, VSS. Match them to the pin drawing in the
  Melexis datasheet (it shows the bottom view and where the tab is) before soldering, and keep
  the leads long enough for the sensor's window to reach its opening in the lid.
- **Interrupt jumpers** (JP3, JP4, JP5) are open: bridge one with solder only if you want that
  sensor's interrupt on D3, D4 or D5. The sketch doesn't need them.
- Trim the socket and sensor leads under the board so they can't touch the UNO Q.

## Rebuilding the board

The board is generated by scripts in `scripts/` (KiCad 7 Python and Freerouting 2.x):

```bash
cd pcb/scripts
python3 build_board.py unrouted.kicad_pcb           # parts, nets, outline, antenna line, keep-outs
python3 export_dsn.py unrouted.kicad_pcb board.dsn   # most ground is left to the pours
java -jar freerouting-2.1.0.jar -de board.dsn -do board.ses -mp 200
python3 finish_board.py unrouted.kicad_pcb board.ses ../sqm-shield.kicad_pcb drc.txt
cd .. && sh scripts/export_fab.sh                   # gerbers, drill, BOM, CPL into fab/
```

`scripts/routed.ses` is the routing used for the files in `fab/` (v3); pass it instead of
`board.ses` to rebuild exactly this board. Or open `sqm-shield.kicad_pcb` in KiCad 7 or later and
edit it directly. DRC shows no clearance errors or unconnected pads.
