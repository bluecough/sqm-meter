# SQM daughter board

A shield for the Arduino UNO Q that carries the meter's sensors, so it goes together with no
jumper wires: the board plugs straight into the UNO Q's headers.

![Top](images/board-top.png)

| Part | How it's fitted | Connection |
|---|---|---|
| **TSL2591 light sensor** | the ams **TSL25911FN** chip itself, centred under the light tube | I2C 0x29, INT to D3 (jumper) |
| **NEO-M8N GPS** | the u-blox module itself, soldered flat, with an edge-launch **SMA** antenna jack | TXD to D0, RXD to D1, TIMEPULSE (PPS) to D2 |
| **BMP581 pressure sensor** | the Bosch chip (successor to the BMP388; the pads also take a BMP388 or BMP390) | I2C 0x47, INT to D5 (jumper) |
| **MLX90614ESF-BAA** IR cloud sensor | TO-39, soldered through the board, needs its own opening in the lid | I2C (SMBus) 0x5A |
| **Accelerometer / IMU (optional)** | sockets and holes for the Adafruit **LSM9DS1** (3387), a **Qwiic / STEMMA QT** socket, and 0.1" I2C pads | I2C; LSM9DS1 INT1 to D4 (jumper) |

The Modulino Thermo stays on the UNO Q's own Qwiic connector, as now.

JLCPCB solders the TSL2591, NEO-M8N, BMP581, the UNO Q header pins, the SMA jack, the Qwiic
socket and all the small parts. You solder the MLX90614 and, if you want them, the LSM9DS1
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
  Qwiic boards...): plug a Qwiic cable into J4 at the right edge.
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
   TSL2591, U2 BMP581, U4 NEO-M8N, D1 BAT54C), and that the Qwiic socket's opening faces the
   board's right edge. JLC's rotation convention differs for some packages; rotate in the preview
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
| J4 | JST SM04B-SRSS-TB (Qwiic) | C160404 |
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

`scripts/routed.ses` is the routing used for the files in `fab/`; pass it instead of
`board.ses` to rebuild exactly this board. Or open `sqm-shield.kicad_pcb` in KiCad 7 or later and
edit it directly. DRC shows no clearance errors or unconnected pads.
