# SQM meter — Arduino UNO Q

A sky quality meter built on an Arduino UNO Q (4 GB): a TSL2591 light sensor behind a
baffled 20° field-of-view tube, a Modulino Thermo for temperature and humidity, and a
NEO-7M GPS with a helix GNSS antenna, in a 3D-printed enclosure.

The board serves a web UI with live readings, history and calibration, an **ASCOM Alpaca
ObservingConditions** device (no Windows driver needed), and the raw GPS **NMEA stream over
TCP**.

Optional add-ons, found automatically by the sketch: a barometer (BMP388, BMP390 or BMP581), an
**MLX90614 IR thermometer that detects cloud**, and an **accelerometer that follows the telescope**
when the meter rides on it (slews, settle times, bumps, pointing). The daughter board on the
`custom-board` branch carries all of them; see [Add-on sensors](#add-on-sensors-cloud-and-telescope-motion).

**[Try the live demo](https://bluecough.github.io/sqm-meter/demo/)**: the real web UI running on
two years of simulated readings at a sample location. Buttons that would change the board show a
notice instead. (The page is served by GitHub Pages from [`docs/demo/`](docs/demo/).)

![Render of the v2 case for the daughter board: PETG body, black FOV tube and window cap, orange TPU tube boot and SMA plug, the Synta finder foot on the side and the Modulino pod at the back](docs/images/case_hero.png)

More renders of the enclosure CAD are in [`docs/images/`](docs/images/).

## Repository layout

```
applab/sqm-meter/        the Arduino App Lab app — copy this folder to the board
├── app.yaml
├── sketch/sketch.ino    STM32 microcontroller: sensors + GPS UART -> Bridge
└── python/              Linux side: web UI, calibration, Alpaca, NMEA server
    ├── main.py
    ├── alpaca.py
    ├── gps.py
    ├── trends.py        night summaries, Sun and Moon positions
    ├── requirements.txt Skyfield + the JPL DE421 ephemeris (App Lab installs these)
    ├── timesrc.py       clock check: GPS time first, NTP as the backup
    ├── weather.py       nearby rain / snow / fog from Open-Meteo, to tell rain from dew
    ├── postcodes.py     ZIP code / postcode lookup by country (zippopotam.us)
    ├── alerts.py        clear-sky alert: MQTT publish and Pushover
    ├── skyest.py        alert extras: Bortle estimate (Moon-corrected), expected sky, seeing words
    └── index.html
cad/
├── sqm_case.py          parametric enclosure (generates the case STLs)
├── mount.py             optional tilt mount for a sheet-metal lip
└── requirements.txt
stl/                     print files, rebuilt by GitHub Actions from cad/sqm_case.py
pcb/                     daughter board for the UNO Q (KiCad), JLCPCB order files in pcb/fab/
docs/
├── images/              renders of the case
└── demo/                the web UI on simulated data (opens without a board)
```

## Print files

| File | Material | Orientation / notes |
|---|---|---|
| `base.stl` | ASA or PETG, light colour | As exported, no supports |
| `lid.stl` | ASA or PETG | As exported (right side up; the bayonet collar prints upward) |
| `thermo_panel.stl` | ASA or PETG | As exported (outer face down) |
| `fov_tube.stl` | Black ASA or PETG | Upright, flange down, supports off, 0.12–0.16 mm layers |
| `lens_chimney.stl` | Black PETG | Holds the half-ball lens over the TSL2591. As exported (board end down), no supports, 0.1 mm layers |
| `lens_chimney_test.stl` | Black PETG | Optional: three chimneys with the lens 0.8 / 1.0 / 1.2 mm above the chip (1 / 2 / 3 ribs on the collar) |
| `shield_spacer.stl` | PETG | 4 off: daughter board to lid, 12.3 mm |
| `chimney_ring_TPU.stl` | TPU (AMS) | Light seal between the chimney's collar and the lid, flat, 100 % infill |
| `mlx_washer_TPU.stl` | TPU (AMS) | Seal under the MLX90614's flange, flat, 100 % infill |
| `sma_plug_TPU.stl` | TPU (AMS) | Fills the SMA jack's slot in the wall, as exported (outer face down), 100 % infill |
| `tube_gasket_TPU.stl` | TPU (AMS) | Flat, bead up, 0.1 mm layers, 100 % infill |
| `window_cap.stl` | Black ASA or PETG | As exported (upside down, dew-shield rim on the bed), no supports, 0.12–0.16 mm layers |
| `window_gasket_TPU.stl` | TPU (AMS) | Flat, bead up, 0.1 mm layers, 100 % infill |
| `tube_boot_TPU.stl` | TPU (AMS) | Rain boot over the tube's twist-lock. As exported (skirt rim on the bed), no supports, 0.16 mm layers, 3 walls |
| `usb_boot_TPU.stl` | TPU (AMS) | Rain boot for the USB-C window. As exported (snout tip on the bed), no supports, 0.16 mm layers, 3 walls, 100 % infill |
| `synta_foot_test.stl` | PETG | Optional: the first 15 mm of the base's finder foot, to try in your telescope's finder shoe before printing the base. As exported, no supports |
| `mount_tilt_clamp.stl` | PETG (or ASA) | Optional tilt mount, no screws. As exported (lip slot on the bed), no supports, 4 walls, 40 % infill |

The STLs are generated, not hand-edited. To change a dimension, edit the parameters at the
top of `cad/sqm_case.py` and push; the **Build STLs** workflow regenerates `stl/` (also
downloadable as a workflow artifact). To build locally:

```bash
pip install -r cad/requirements.txt
python3 cad/sqm_case.py        # writes the STLs next to the script
```

Measure your parts first and adjust: `USBC_YC`, `SH_LID_GAP` (the daughter board's tallest part
plus 0.7 mm), `SMA_AXIS_DZ` / `SMA_REACH` (the SMA jack), `MLX_CAP_D` / `MLX_FLANGE_D` /
`MLX_CAN_H` (your MLX90614), `DIE_Z` / `LENS_GAP` (lens height), `GLASS_D` / `GLASS_T`,
`WB_CLR` / `WB_RAMP` (window cap fit), `GASKET_BEAD`, `USB_PLUG_W` / `USB_PLUG_H` (the plastic
body of your USB-C cable's plug, for the rain boot).

## Hardware

| Part | Notes | Buy |
|---|---|---|
| Arduino UNO Q 4 GB (ABX00173) | runs the sketch and the Linux app | |
| TSL2591 light sensor breakout | sky brightness, behind the 20° FOV tube | [Amazon](https://www.amazon.com/dp/B0C1C55P57) |
| Arduino Modulino Thermo | temperature and humidity, in the vented pod | |
| BMP388 pressure sensor, STEMMA QT (optional) | station and sea-level pressure, in the pod beside the Modulino | [Adafruit 3966](https://www.adafruit.com/product/3966) |
| MLX90614 IR thermometer, 3 V (optional) | cloud detection: on the daughter board, or a Qwiic breakout on the Modulino's chain | |
| Accelerometer (optional) | telescope motion: Adafruit LSM9DS1 (3387) on the daughter board, or a Modulino Movement or Qwiic LIS3DH, LIS2DH12 or ADXL343 | |
| NEO-7M GPS module | position and time, on Serial1 (D0/D1) | [Amazon](https://www.amazon.com/dp/B0GYPF89XL) |
| Helix GNSS antenna, SMA | sits on the lid over the bulkhead | [Amazon](https://www.amazon.com/dp/B0FPKPBW7G) |
| Window: 20 mm × 1 mm IR-cut filter glass (650 nm, AR coated) | protects the sensor and blocks near-infrared, like the filter in a commercial SQM | [Amazon](https://www.amazon.com/dp/B07P1BYM6W) |

Also:

- M3 self-tapping screws: 4× lid, button head, 10–14 mm (into the inside corner lugs), 4× UNO Q, 4× Modulino, 2× panel roof
- Other window glass sizes: set `GLASS_D` / `GLASS_T` in `cad/sqm_case.py`
- SMA female bulkhead → right-angle SMA male pigtail, RG316, 10–15 cm
- Qwiic cable (Modulino), a second 50–100 mm Qwiic / STEMMA QT cable if you fit the BMP388, Dupont F-F jumpers (TSL2591, GPS)

## Assembly: daughter board, lens and lid

On this branch the case is built for the SQM daughter board (`pcb/`, the v2 boards). The board
hangs under the lid on four spacers, so the lid, board, lens and sensors come off as one unit,
and a 7-wire harness joins it to the UNO Q (wiring in [pcb/README.md](pcb/README.md)).

![Case for the daughter board](docs/images/case_board_hero.png)

![Section through the lens and tube](docs/images/case_board_section.png)

You need: a 4 mm half-ball lens (Edmund #45-934 N-BK7, or #21-899 B270), 4 × M2.5 × 18 mm
screws, and a short SMA patch cable (SMA male at the case end; a right-angle plug lets the cable
run down the wall) to the GPS antenna.

1. **Lens.** Drop the lens into `lens_chimney.stl`, flat side down, from the top: it sits on a
   ledge that puts its flat face 1.0 mm above the TSL2591's chip. A dab of glue on the very rim
   (not the dome) keeps it in if the bore is loose.
2. **Chimney.** Push the TPU chimney ring over the chimney onto its collar. Stand the chimney on
   the board over the TSL2591 with its notch over C1 (the capacitor just left of the chip).
3. **MLX90614.** Fit the TPU washer over its cap and put its leads through the board's holes,
   leaving them long (the can needs to sit about 11 mm above the board).
4. **Board to lid.** Turn the lid upside down. Set the 4 spacers on the board's corner holes,
   lower the board onto the lid with the chimney entering its socket and the MLX90614's cap
   entering its hole, and screw it up with the M2.5 screws into the lid's pilots, snug, not
   tight: the TPU ring and washer take up the slack. Then push the MLX90614 up until its flange
   presses the washer, and solder its leads from underneath.
5. **Harness.** Either plug a Qwiic cable from the board's J4 into the Modulino Thermo's spare
   socket and solder just the three GPS wires (D0, D1, D2), or solder the full 7-wire harness
   (both in `pcb/README.md`), and plug their right-angle pins
   into the UNO Q. With the Qwiic option both Qwiic cables (UNO Q to Modulino, Modulino to J4)
   go through the 9.5 mm hole into the pod: feed the plugs through one at a time, then seal
   round the cables with foam or putty.
6. **SMA.** Push the TPU plug onto the SMA jack's thread, flange outwards. Lower the lid onto the
   base: the jack drops into the slot in the USB-C wall with the plug filling it. Screw the lid
   down (M3 × 12–16 mm, the lid is 5 mm thick now).
7. **Antenna.** Outside, screw the patch cable onto the jack (about 6 mm of thread shows past
   the wall), finger-tight plus an eighth of a turn. Tie the cable round the finder foot's stem
   (on the long wall beside it) so its weight doesn't hang on the jack, and wrap the joint in self-amalgamating tape if it's
   outdoors. Unscrew the cable before you lift the lid.

The tube fits as before:

1. Lay the TPU tube gasket, bead up, in the ring recess around the tube socket.
2. Line up the tube's three tabs with the three gaps in the lid collar, drop the tube in, and
   twist it **clockwise about 45°** until it stops. The lip ramps down as you turn, so it gets
   firm over the last part of the twist as the gasket squeezes. That pressure is the light
   seal and stops it working loose.
3. To remove it, twist anticlockwise and lift.

The tube is shorter and slimmer than the breakout version: its field stop is 45 mm above the
lens, so the field is the same 20° (10° half-width) as before. The lens gathers about 10 times
the light; recalibrate against your reference after fitting it.

**Checking the lens height (optional).** `lens_chimney_test.stl` has three chimneys with the
lens 0.8, 1.0 and 1.2 mm above the chip (1, 2 and 3 ribs on the collar). The chip's depth under
its clear cover is an estimate (`DIE_Z`), so if you want to check: in a dark room, aim the meter
at a small light 3 m or more away, note the reading straight on, then tilt the meter until the
reading is 0.75 magnitude fainter (half the light). That angle should be about 9°. Use the
chimney that comes closest.

**The MLX90614's view.** With its 90° field (the -BAA version) it also sees part of the tube
beside it, which reads a little warmer than clear sky. Clear-versus-cloudy still shows as a big
difference; if you want a cleaner sky reading, the MLX90614ESF-BCC (35° field, same pins, 3 V)
sees past the tube.

**Window.** The glass sits on the TPU window gasket (bead up) in the shallow pocket at the top
of the tube, and the window cap, which is also the dew shield, clamps it with a bayonet like the
tube's: three lugs inside the cap drop through the three gaps in the collar round the tube top,
then twist the cap **clockwise about 45°** until it stops. The collar's underside ramps down,
pulling the cap's 8 pads onto the glass and squashing the gasket bead about 0.35 mm, so it
gets firm over the last part of the twist. If the cap won't drop, turn it until it falls about
5 mm into place. Hold the tube while you turn the cap (easiest with the tube off the lid).
Water on the glass runs out between the pads and through the 4 windows in the cap's side.
Turn anticlockwise to take it off and clean the glass.

The lid sits on a tongue along the top of the base walls and is held by 4 screws into the
inside corner lugs. The holes are counterbored (6.2 mm wide, 2.2 mm deep) so M3 button-head
(ISO 7380) or low pan-head screws sit below the lid top. Use M3 × 12–16 mm with the 5 mm
lid; socket-head cap screws are too tall to sit flush.

## FOV tube rain boot

`tube_boot_TPU.stl` keeps rain out of the tube's twist-lock. Without it, water can run in through
the three entry gaps in the lid collar and sit around the flange. The boot's skirt stretches over the
outside of the lid collar, a 45-degree roof covers the gaps and sheds water outward, and a chimney
rises round the tube to just under the window cap. The cap overhangs the chimney, so rain runs off
the cap onto the roof and off the lid. The boot stays put on the lid; the tube turns inside it.

1. Fit the tube in the lid and twist it locked as usual, with the window cap **off**.
2. Slide the boot down over the top of the tube (the chimney clears the collar the cap locks onto),
   then push the skirt down over the lid collar until it sits on the lid.
3. Put the window cap back on. Its bottom edge ends 0.75 mm above the chimney.

To take the tube out, peel the skirt off the lid collar, then twist the tube out with the boot
loose on it. The boot's outside is only about 0.5 mm from the GPS antenna, so if your antenna is
wider than 27.5 mm, check that it clears. It sits below the tube top, out of the sensor's view.

## USB-C rain boot

`usb_boot_TPU.stl` closes the USB-C window around the cable. Its neck presses into the 14 × 8 mm
window and a small barb clicks in behind the wall; the flange (with a sealing bead) sits on the
outside of the wall, a 10 mm snout grips the plastic body of the plug, and a hood over the top of
the snout keeps rain off the joint. The hood is open underneath so water drains out.

The opening is sized for a plug body of `USB_PLUG_W` × `USB_PLUG_H` (default 12.0 × 6.5 mm), made
0.4 mm smaller so it squeezes. Measure the moulded plastic part of your cable's plug (not the
metal tip) with calipers, set the two values in `cad/sqm_case.py` and rebuild. The plug body
needs to stick out of the wall at least 10 mm, which most cables do.

1. With no cable in it, push the boot's neck into the window from outside, hood **up**, until
   the barb clicks behind the wall and the flange sits flat on the wall.
2. Push the cable's plug through the boot and into the UNO Q. Unplugging leaves the boot in place.
3. Let the cable hang down from the boot in a loop (a drip loop) before it goes anywhere, so water
   runs off the bottom of the loop and not along the cable into the boot.

It keeps rain out; it isn't made to be submerged.

## On a telescope: the finder foot

The base has a **Synta / Vixen-style finder foot** on its long -Y wall, printed with it, so the
meter slides straight into a telescope's finder shoe, the same way a finder or red-dot does. The
foot runs along the meter's view direction, so the sky sensor and the cloud sensor look along
the telescope; the shoe's own thumbscrew holds it, and the meter needs no screws or brackets.

1. Loosen the shoe's thumbscrew, slide the foot in (either end first: both ends are chamfered)
   with the meter's tube pointing the same way as the telescope, and tighten the thumbscrew.
2. On the web page, point the telescope straight up and press **Set zenith** on the Telescope
   motion card, so its altitude is the telescope's (see the main README).

Shoes vary: Vixen-style ones take about 31 mm across the bottom of the dovetail, Synta / Sky-Watcher
ones 32–34 mm. The foot is 32.5 mm wide with 60° flanks and 7 mm tall, on a 4 mm stem that keeps
the shoe's walls off the box. Print `synta_foot_test.stl` and try it in your shoe
first; if it's tight or loose, change `FOOT_W` (and `FOOT_ANG` / `FOOT_H` if your shoe's flanks
differ) at the top of `cad/sqm_case.py` and rebuild.

On the telescope the MLX90614's 90° view takes in part of the tube and dew shield, which are
warmer than the sky, so it reads cloudier than it is; the light sensor's 20° view clears the
tube unless a dew shield reaches far past the meter. The MLX90614ESF-BCC (35° view) suits a
telescope better.

## Tilt mount (optional, no screws)

`mount_tilt_clamp.stl` clips onto a **vertical sheet-metal lip about 2 mm thick** (it needs at
least 18 mm of lip) and takes the meter by the same finder foot, tilted **10°** from vertical, with
the sky sensor leaning away from the lip. There are no screws:

![Meter on the tilt mount](docs/images/case_tilt_mount.png)

- **Lip:** the slot's outer jaw is a 3 mm spring with a ridge near its lower edge that squeezes
  the metal (about 60–80 N in PETG, so it won't shake loose; the lip's faces lock it against
  tipping).
- **Meter:** the foot drops into a dovetail channel from above and stands on the channel's
  floor; gravity keeps it seated, and a springy tongue in the channel's back snaps over the
  foot's top end so a bump or gust can't lift it out.

1. Push the slot down over the lip until the lip's edge touches the top of the slot. Start it
   at one end and rock it on if it's tight.
2. Lower the meter's foot into the channel, wide face toward the back, and push down until the
   tongue clicks over the top of the foot.
3. To take the meter off, press the tongue's tab outward (away from the meter) and lift.

The meter's long side runs along the lip and its centre of mass sits about 50 mm out from the
lip. Change `TILT_DEG`, `LEAN` (`"away"` or `"toward"` the lip), `LIP_T`, `LIP_GRIP` (the jaw's
squeeze) and `LIP_DEPTH` at the top of `cad/mount.py` for a different angle, lip thickness or
height, then run `python cad/mount.py`. Print it in PETG or ASA: PLA springs creep in the sun.

## Daughter board

`pcb/` has a plug-on board for the UNO Q that carries the sensors, so the meter needs no jumper
wires. JLCPCB solders the chips: the TSL2591 (the same TSL25911FN as on the breakout) under the
light tube, a u-blox NEO-M8N GPS and a Bosch BMP581 pressure sensor. You add an SMA antenna jack, an
MLX90614 IR sensor for cloud detection, and optionally an accelerometer: the board has sockets
for an Adafruit LSM9DS1, a Qwiic / STEMMA QT socket and 0.1" I2C pads. The Modulino Thermo stays
on Qwiic. See [pcb/README.md](pcb/README.md) for what's on it and how to order it from JLCPCB,
assembled.

The case on this branch is built for it (see Assembly above). The sketch doesn't read the
BMP581 or MLX90614 yet; until it does, the TSL2591 and the GPS should work as before.

![Daughter board](pcb/images/board-top.png)

## Wiring (all 3.3 V logic)

| Device | Pin | UNO Q |
|---|---|---|
| TSL2591 | VIN / GND / SDA / SCL | 3.3V / GND / SDA / SCL (next to AREF) |
| Modulino Thermo | Qwiic | Qwiic connector |
| BMP388 (optional) | STEMMA QT / Qwiic | the Modulino's second Qwiic socket (daisy chain) |
| NEO-7M | VCC / GND / TXD / RXD / PPS | 3.3V / GND / D0 / D1 / D2 (optional) |

Tape over the board LEDs inside the box (UNO Q, GPS) so they can't leak light into the sensor.

### BMP388 pressure sensor (optional)

Plug a short Qwiic / STEMMA QT cable from the Modulino Thermo's free Qwiic socket to either of
the BMP388's sockets. Both sensors share the Qwiic bus (Modulino 0x44/0x45, BMP388 0x77 or 0x76),
so no code or address changes are needed: the sketch finds the BMP388 at start-up and re-checks
every minute if it's plugged in later.

Mount it in the vented pod, so it reads outside air: stick it to the inside of the pod's back wall,
centred and below the cable hole, with a square of double-sided foam tape on the back of the
board (parts facing into the pod). That leaves about 4 mm to the back of the Modulino. No
reprint is needed.

With it fitted you get station pressure (as measured at the meter) and sea-level pressure
(reduced with the GPS altitude, like a weather report) on the Environment card, a 3-hour
rising/steady/falling trend, pressure on the History chart beside humidity, a `pressure_hpa`
column in the logs, Pressure in the ASCOM Alpaca
ObservingConditions device (station pressure, as ASCOM specifies), and the barometer in Siri's
weather sentence. Without one, ASCOM reports Pressure as not implemented, as before.

## Add-on sensors: cloud and telescope motion

The sketch looks for every sensor below on both I2C buses (the header SDA / SCL that the
daughter board uses, and the UNO Q's Qwiic connector with the Modulino) at start-up, and again
every minute for ones that are missing, so nothing needs configuring. The TSL2591 card on the
web page lists what it found (hover for the addresses), and `/api/hardware` gives the details.

| Sensor | Address | What it adds |
|---|---|---|
| BMP388 / BMP390 | 0x77 or 0x76 | pressure (as above) |
| BMP581 / BMP585 | 0x47 or 0x46 | pressure; the daughter board's barometer |
| MLX90614 | 0x5A | cloud sensor card, SkyTemperature and CloudCover in ASCOM, cloud messages |
| LSM9DS1 | 0x6B and 0x1E | telescope motion card with gyro and compass |
| LSM6DSOX (Arduino Modulino Movement) | 0x6A or 0x6B | telescope motion with gyro, no compass |
| LIS3DH / LIS2DH12, ADXL343 | 0x18 / 0x19, 0x53 | telescope motion from the accelerometer alone (no azimuth) |

The daughter board's NEO-M8N GPS speaks the same 9600-baud NMEA as the NEO-7M (with `GN`
sentences for the combined GPS, GLONASS and Galileo fix), so nothing changes for it. The v2
board connects either by a 7-wire harness to the header pins, or more simply by a Qwiic cable
from its Qwiic socket (J4) to the Modulino Thermo's spare socket plus three wires for the GPS
(D0, D1, D2): see `pcb/README.md` on the `custom-board` branch. The sketch finds the sensors on
whichever bus they're on. Both buses run at 100 kHz because the MLX90614 can't go faster.

### Cloud sensor (MLX90614)

A clear sky is cold in the thermal infrared, often 20–40 °C below the air; cloud reads warm,
close to its own temperature. The app corrects the raw sky reading for the air temperature the
way the AAG CloudWatcher does (by default: corrected sky = measured sky − 0.33 × air temperature,
using the Modulino's air temperature, or the sensor's own when there's no Modulino) and calls
the sky **clear** below −5 °C, **partly cloudy** from −5 to 0 °C and **overcast** above, the
CloudWatcher's defaults. A change has to last 2 minutes to count, and a reading that swings by
more than 1.5 °C over 15 minutes is marked as cloud passing. Change the limits under *Clear and
overcast limits* on the card after a few nights, or with
`POST /api/settings/cloud {"clear": -8, "cloudy": -2}`; the correction factors K1–K7 can be set
the same way.

The sensor must see the sky directly: glass and acrylic are opaque at its wavelengths, so it
looks through its own opening in the lid, not the meter's window. Dew or rain on its lens reads
as cloud; the card says so when the air is nearly saturated. With a sensor fitted:

- the **Cloud sensor** card shows the corrected and raw sky temperatures, the state and how long
  it has held, a 6-hour sparkline and a rough cloud cover in %,
- Siri's sky sentence says what the sensor sees (instead of guessing cloud from the sky
  brightness), and `what=clouds` gives the details,
- the Bortle estimate uses the minutes the sensor saw clear instead of the forecast, and
  Trends gets each night's clear hours from the sensor,
- ASCOM gets SkyTemperature (the measured sky, °C) and CloudCover (the estimate), so N.I.N.A.'s
  safety monitor or weather panel can use them,
- the clear-sky alert can message you when the sky clears or clouds over (below).

### Telescope motion (accelerometer)

Mounted on a telescope, the meter becomes a motion logger. Switch the page to **Telescope** with
the Station / Telescope buttons at the top (the board remembers it for every device, as it does
the theme, which cards are folded, the GPS-position fade and the 3D view's pier side); in
**Station** mode, the default for a meter fixed in place, the Telescope motion card is hidden.
The accelerometer still flags off-zenith readings in either mode. Once a second the sketch sends the
accelerometer's mean (gravity, so the tilt), its spread (vibration), the biggest jolt and, with
the LSM9DS1, the turn rate and the magnetic field. The **Telescope motion** card shows:

- **altitude** of the pointing axis, and **azimuth** once the compass has learned (below),
  with RA / Dec when the azimuth is aligned,
- the state: **still**, **slewing**, **settling** (after a slew or a knock, until the vibration
  stays below the still level for 3 s), **vibrating** (wind) and **tracking** (a slow altitude
  drift of 0.7–20″ a second while still),
- each **slew** with its angle (from the gyro, or from the change in tilt without one), time,
  top speed and **settle time**, and each **bump** (a jolt over 20 mg, or 8 × the sensor's
  noise) with its settle time; the median settle time tells you how long to wait before
  exposing,
- the vibration level in mg and, when there is some, its frequency.

Sky readings taken while the meter points lower than 75° or slews are flagged on the Sky
brightness card and in Siri's sentence, and left out of the night statistics, the clear-sky
reference and the Bortle estimate, since those assume a zenith reading.

**3D view.** The card spans the whole row, with a 3D model of the mount beside the readings,
like the 3D view in Astro-Physics' APCC. It shows a German equatorial mount on a pier: the polar
axis aimed at the pole, the declination axis, the counterweight and the telescope, moving with
the telescope, along with the horizon, the meridian, the celestial equator, the pole, the zenith
zone where sky readings count, and a trail of where it has pointed over the last 30 minutes.
Below the view it gives the hour angle, the declination, and which side of the pier the telescope is on.
Drag to turn the view (double-click or **Reset** to go back); **Side** and **Above** jump to
those views; **Alt-az** swaps in a fork mount on a tripod.
The equatorial model is drawn in the manner of an EQ6-class mount on a pier (generic,
not any one maker's): the azimuth base and latitude yoke, the RA housing along the polar axis
with its motor box and polar-scope cap, the declination housing across the top, a dovetail
saddle and bar, tube rings, and the counterweight on its shaft.

**Model…** sets the sizes so it looks like your rig: pick a telescope (80 mm or 120–130 mm
refractor, 8″ or 11″ SCT, 8″ Newtonian, 8″ RC) and a mount class (EQ5, EQ6, large like an
EQ8 or CEM120, Astro-Physics Mach2 class, or strain-wave like an AM5 / RST-135 or the larger
AM7 / RST-300). The mount class also picks the head's look: **EQ6 style** (white castings, yoke
and polar-scope cap), **Mach2 style** (dark, solid castings with drive boxes on both axes) or
**Strain-wave** (compact squared-off blocks, no counterweight unless you give it a shaft
length), which you can also choose on its own under **Head**. Or type the tube length and diameter, the rings (saddle to tube), the distance
from the RA axis to the saddle, the mount head's width, the counterweight shaft (0 for none), and the stand
(a steel **pier**, the default, or a steel tripod) with its height to the mount head, in
millimetres. The telescope sits as far out from the RA axis as on the
real mount, and the whole model is scaled to fit the sky dome. The model and the mount type are
saved on the board, so every device shows the same. The model assumes the counterweight hangs below the axis, as it does after a GoTo; after
tracking past the meridian, before the mount flips, press **Flip side**. Without an azimuth
(the compass still learning, or an accelerometer with no compass) it shows the altitude as a
ring on the sky.

**Correcting the pointing.** If the view is wrong, press **Correct the pointing…** while the
telescope is still. A dashed telescope appears: drag it (or tap the sky) to where the telescope
really points, use the altitude and azimuth sliders, or switch to **RA / Dec from the mount**
and type what SynScan, N.I.N.A. or the hand controller says (it works that out to altitude and
azimuth from the GPS position and the clock). **Apply correction** sends only what you changed:
the altitude is put right by tilting the pointing axis (so it stays right at other altitudes,
unlike an offset), the azimuth by the compass alignment, the same as Align. More than about
10° out, use Set zenith instead. **Undo last change** puts back the axis and alignment from
before the last correction, Set zenith or Align.

**Pointing axis.** On the daughter board the LSM9DS1 lies flat, so its +Z axis is the meter's
view. If the meter rides on the telescope at an angle, or the accelerometer is a Qwiic board in
any orientation, point the telescope straight up and press **Set zenith** (under *Pointing axis
and compass*): from then on the altitude is the telescope's. **Use the board's own axis** undoes
it.

**Compass.** The LSM9DS1's magnetometer axes don't line up with its accelerometer's, and the
steel in a mount shifts the field. The app keeps still readings at up to 40 orientations while
the telescope moves between targets, fits the hard-iron offset once they cover enough of the
sky, and picks the axis mapping that keeps the field's dip angle the same at every orientation
(as it is for a fixed place). That takes 6 to 10 targets spread over 25° or more of altitude.
The azimuth is then magnetic; point at a known object (or read your mount's azimuth), type
its azimuth and press **Align** to turn it into true azimuth. Near the zenith there's no
azimuth. Steel nearby bends the field differently at different pointings, so treat azimuth and
RA / Dec as a guide to a few degrees, not as plate solving. **Forget the compass** starts the
learning again (after moving the meter to another mount, say).

## Install (Arduino App Lab)

1. App Lab → My Apps → Create new app → `sqm-meter` (this also generates `sketch/sketch.yaml`).
2. Copy the app over the generated files:

```bash
scp -r applab/sqm-meter/* arduino@<board>.local:~/ArduinoApps/sqm-meter/
```

3. Reopen the app in App Lab and press **Run**.

WiFi is set on the board, not in the code:

```bash
sudo nmcli device wifi connect "SSID" password "PASSWORD"
```

or from a phone, with the setup hotspot below.

### Wi-Fi setup from a phone

When the board has no network (no Wi-Fi saved yet, or the saved one is out of reach), it starts
its own Wi-Fi network, **SQM-Setup-XXXX**, so whoever has the meter can set it up without a
keyboard or App Lab:

1. Join **SQM-Setup-XXXX** on a phone, with the password on the meter's label. The setup page
   opens by itself; if it doesn't, open any `http://` address.
2. Pick your network, type its password and tap **Join**.
3. The setup network closes and the board joins yours. Put the phone back on your network and
   open `http://<board>.local:5001`. If the board can't join, the setup network comes back in
   about a minute and the page says why (usually a wrong password).

It waits 2 minutes after startup (5 minutes if the Wi-Fi drops later, so a router restart
doesn't set it off). While it's up, it gives a saved network another try every 10 minutes
unless someone is using the page. The board has one Wi-Fi radio, so the hotspot only runs while
it's off your network. It works on iPhone and Android, with nothing to install.

The setup network has its own password, made on the board at install and kept in
`/etc/sqm-wifi-setup.json` (root only). Wi-Fi passwords typed into the page go straight into
the board's NetworkManager settings (root only) and are never logged.

Install once (it prints the setup network's name and password: put those on the case label):

```bash
scp board/sqm-wifi-setup.py board/sqm-wifi-setup.service arduino@<board-ip>:/tmp/
ssh -t arduino@<board-ip> 'test -x /usr/sbin/dnsmasq || sudo apt-get install -y dnsmasq-base; \
  sudo install -m 755 /tmp/sqm-wifi-setup.py /usr/local/bin/ && \
  sudo install -m 644 /tmp/sqm-wifi-setup.service /etc/systemd/system/ && \
  sudo /usr/local/bin/sqm-wifi-setup.py --show && \
  sudo systemctl daemon-reload && sudo systemctl enable --now sqm-wifi-setup'
```

Try it without forgetting your Wi-Fi: this turns the hotspot on for 3 minutes, then the board
rejoins your network (your SSH session drops meanwhile):

```bash
ssh arduino@<board-ip> 'sudo systemd-run --unit sqm-wifi-test /usr/local/bin/sqm-wifi-setup.py --test 180'
```

Show the label details again with `sudo sqm-wifi-setup.py --show`; see what it did with
`journalctl -u sqm-wifi-setup` (or `-u sqm-wifi-test` for a test run).

## Endpoints

| Port | What |
|---|---|
| 5001 | Web UI; `/api/current`, `/api/sqm`, `/api/tsl2591`, `/api/environment`, `/api/weather`, `/api/gps`, `/api/cloud`, `/api/motion`, `/api/hardware`, `/api/history?hours=6`, `/csv` (tonight's log), `/api/logs`, `/logs/<file>`, `/api/trends`, `/api/night` |
| 11111 | ASCOM Alpaca ObservingConditions: SkyQuality, SkyBrightness, Temperature, Humidity, DewPoint, Pressure (with a barometer), SkyTemperature and CloudCover (with an MLX90614); `GPS.Position` and `SQM.Reading` actions |
| 32227/udp | Alpaca discovery |
| 10110 | Raw NMEA over TCP (map to a virtual COM port for N.I.N.A. etc.) |

### ASCOM

ASCOM Chooser → **Alpaca → Enable Discovery → Discover Now**, pick **SQM Meter**, and let it
create the driver. If discovery finds nothing, use **Alpaca → Create Alpaca Driver (Admin)**
and enter the board's IP, port 11111, device 0 under Properties. Give the board a fixed IP.

### Alpaca discovery

App Lab runs the app in a Docker container, and Docker doesn't forward UDP broadcasts, so ASCOM's
**Discover Now** can't reach the app directly. A small responder runs on the board itself instead.
Install it once, from your computer:

```bash
scp board/alpaca-discovery.py board/alpaca-discovery.service arduino@<board>.local:/tmp/
ssh -t arduino@<board>.local 'sudo install -m 755 /tmp/alpaca-discovery.py /usr/local/bin/ && \
  sudo install -m 644 /tmp/alpaca-discovery.service /etc/systemd/system/ && \
  sudo systemctl daemon-reload && sudo systemctl enable --now alpaca-discovery'
```

Check it with `systemctl status alpaca-discovery`. It starts on every boot. Without it, add the
device manually: **Alpaca → Create Alpaca Driver (Admin)**, then the board's IP, port 11111, device 0.

### GPS on the PC (virtual COM port)

ASCOM has no GPS device type, so the position is not part of the Alpaca device. Instead, the
board re-serves the NEO-7M's raw NMEA sentences on **TCP port 10110** (NMEA-over-TCP). Most
astronomy software only reads NMEA from a **serial (COM) port**, so a virtual COM port on the
PC bridges the two: the software opens `COMx`, and the bridge connects to the board's TCP port
and passes the sentences through, as if the GPS were plugged into the PC by USB.

**Check the stream first** (PowerShell on the PC):

```powershell
$c = New-Object Net.Sockets.TcpClient("<board-ip>", 10110)
$r = New-Object IO.StreamReader($c.GetStream()); 1..10 | % { $r.ReadLine() }; $c.Close()
```

You should see lines like `$GPRMC,...` and `$GPGGA,...`. Without a fix they still arrive,
just with empty position fields.

**Set up HW VSP3** (HW group's free Virtual Serial Port; the free version creates one port,
which is all this needs):

1. Install **HW VSP3** and run it as administrator (creating a COM port needs admin).
2. On the **Virtual Serial Port** tab:
   - **Port Name**: a free COM number, e.g. `COM9`
   - **IP Address**: the board's IP (give the board a fixed IP; see Install)
   - **Port**: `10110`
3. On the **Settings** tab, leave **NVT Enable** unchecked. The board sends raw TCP, not
   Telnet/RFC 2217.
4. Back on the Virtual Serial Port tab, click **Create COM**. The status should show it
   connected, and the counters should climb about 8 sentences a second.
5. If a program asks for a baud rate, use **9600**. A virtual port ignores it, but some
   software insists on a value.

**Use it in your software**

- **N.I.N.A.**: Options → General → Astrometry → set the GNSS source to **NMEA** and import the
  location. N.I.N.A. scans COM ports for NMEA data and fills in latitude, longitude and
  elevation, which it can then sync to the mount. Menu labels vary a little between versions.
- **Stellarium**: Location window → **Get location from GPS**, with the GPS set to the COM port
  and 9600 baud.
- Anything else that takes an "NMEA GPS on COMx" works the same way.

Only one program can open a COM port at a time. If two programs need the GPS, create a
second virtual port (the paid HW VSP version), or use the web page or
`curl http://<board-ip>:5001/api/gps` for the second. The ASCOM device's `GPS.Position` action
also returns the position as JSON for scripts.

**Alternatives**: com0com with com2tcp/hub4com (open source) can do the same bridging, and
GPSGate can split one GPS across several virtual ports.

## Restart from the web page

The **Restart ▾** menu at the top right of the web page shows whether the app and the helper
services are running, and can **Restart app**, **Stop app**, **Restart helper services**
(Alpaca discovery and the Apple Home bridge) or **Reboot board**. Each asks for a second click,
and the page reloads itself when the board is back.

**Stop app** shuts the app down gracefully: it writes out the minute of readings in progress
and its settings before exiting (App Lab's Stop button does the same). The page that stopped it
keeps a **Start app** button; once that page is closed, start the app from App Lab or with
`curl -X POST -H "X-SQM-Action: 1" http://<board-ip>:5002/start/app`.

The same helper also reports the board's **Wi-Fi signal**, shown as bars and dBm in the top
bar (hover for the network, band and link rate); the indicator is hidden until the helper is
installed.

The app can't restart itself from inside its App Lab container, so a small helper on the
board's Linux side does it (port 5002). It runs only those fixed actions; browsers can call it
only from the meter's own page. Install once:

```bash
scp board/sqm-control.py board/sqm-control.service arduino@<board-ip>:/tmp/
ssh -t arduino@<board-ip> 'sudo install -m 755 /tmp/sqm-control.py /usr/local/bin/ && \
  sudo install -m 644 /tmp/sqm-control.service /etc/systemd/system/ && \
  sudo systemctl daemon-reload && sudo systemctl enable --now sqm-control'
```

Check it with `curl http://<board-ip>:5002/status`. Restart app runs
`arduino-app-cli app stop user:sqm-meter` then `app start` as the `arduino` user; if that fails,
the menu shows the command's output.

## Apple Home and Siri

### Apple Home (HomeKit)

A small bridge on the board shows the meter in the Home app as **SQM Meter** with five
sensors, so Siri answers "What's the outside temperature?" or "What's the dew point?". None of
them raises alerts: dew shows as the Dew Point value (and on the web page), not as a
notification.

| Accessory | HomeKit type | Value |
|---|---|---|
| Outside Temperature | temperature sensor | °C (Home shows your units) |
| Outside Humidity | humidity sensor | % |
| Dew Point | temperature sensor | the dew point (Home shows your units) |
| Sky Quality | light sensor | sky brightness in mag/arcsec² (Home labels it "lux"; HomeKit has no sky-quality type) |
| Sky Light | light sensor | real illuminance from the TSL2591, lux |

It runs on the board's Linux side, outside the App Lab container (HomeKit finds accessories by
Bonjour multicast, which Docker doesn't pass through), and reads the app's own API. Install once:

```bash
scp board/sqm-homekit.py board/sqm-homekit.service arduino@<board-ip>:/tmp/
ssh -t arduino@<board-ip> 'sudo apt-get install -y python3-venv && \
  sudo python3 -m venv /opt/sqm-homekit && sudo /opt/sqm-homekit/bin/pip install "HAP-python[QRCode]" && \
  sudo install -m 755 /tmp/sqm-homekit.py /opt/sqm-homekit/ && \
  sudo install -m 644 /tmp/sqm-homekit.service /etc/systemd/system/ && \
  sudo systemctl daemon-reload && sudo systemctl enable --now sqm-homekit'
```

**Getting the HomeKit setup code.** The bridge makes its own 8-digit code (like `123-45-678`)
the first time it starts and keeps it until you reset the pairing. Print it from your computer:

```bash
ssh -t arduino@<board-ip> 'sudo cat /var/lib/sqm-homekit/setup-code.txt'
```

Or show the bridge's log, which has the same code and a QR code you can scan with the Home app
(make the terminal window wide enough for the QR code to draw properly):

```bash
ssh -t arduino@<board-ip> 'sudo journalctl -u sqm-homekit --no-pager | grep -A40 "setup code" | tail -45'
```

If you installed the bridge before this note was added, update its service file first so the
QR code reaches the log: copy `board/sqm-homekit.service` again as in the install step, then
`sudo systemctl daemon-reload && sudo systemctl restart sqm-homekit`.

If the file doesn't exist, the bridge isn't running yet. Check why with
`ssh -t arduino@<board-ip> 'systemctl status sqm-homekit --no-pager; sudo journalctl -u sqm-homekit -n 30 --no-pager'`.

Then on the iPhone: Home app → **+** → **Add Accessory** → **More options…** → **SQM Meter** →
**Add Anyway** (it isn't Apple-certified) → enter the 8-digit setup code. A home hub (HomePod
or Apple TV) is needed for remote access, automations and notifications. Status:
`systemctl status sqm-homekit`; to pair again from scratch:
`sudo systemctl stop sqm-homekit && sudo rm /var/lib/sqm-homekit/accessory.state && sudo systemctl start sqm-homekit`.

In daylight Sky Quality switches itself to inactive instead of showing a number: Siri reads the value as lux, so a daytime 6 would come out as "very dark". Even at night Siri calls the number lux, so for sky quality ask the Shortcut below, which says what the number means.

### Siri Shortcuts (spoken SQM, GPS and weather)

`/api/say` returns a ready-to-speak sentence, which covers what HomeKit can't (GPS, exact sky
quality, Bortle class):

| URL | Example |
|---|---|
| `http://<board-ip>:5001/api/say?what=sky` | "The sky is 21.35 magnitudes per square arcsecond, about Bortle 3…" It follows the conditions: by day "It's daytime… Sunset is at 4:30 PM", in twilight "It's nautical twilight, so the sky is still darkening…", with the Moon up "The Moon is up and 80 percent lit, which brightens the sky", and it warns when the sky is well brighter than your usual clear Moon-free nights (probably cloud), when readings are jumping around (passing cloud), and when dew or fog is likely on the window, or when it's raining or rained recently (see [Rain or dew](#rain-or-dew)) |
| `…/api/say?what=weather` | "It's 38 degrees with 88 percent humidity. The dew point is 34 degrees… The barometer reads 30.02 inches and falling." (barometer only with a BMP388) |
| `…/api/say?what=dew` | "Humidity is 88 percent. The dew point is 34 degrees, 4 degrees below the air temperature of 38…" |
| `…/api/say?what=gps` | "GPS has a 3D fix with 9 satellites, at 40.75 degrees north…" |
| `…/api/say?what=time` | "The clock is correct, checked against GPS." |
| `…/api/say?what=clouds` | "The cloud sensor reads the sky at -13 degrees after correction, so it's clear. It has been clear since 9:40 PM." (with an MLX90614) |
| `…/api/say?what=scope` | "The telescope is still, pointing 52 degrees above the horizon at azimuth 141. It's tracking. The last slew settled in 4 seconds." (with an accelerometer) |
| `…/api/say?what=tonight` | "Sunset is at 4:30 PM. Astronomical darkness runs from 6:09 PM to 5:37 AM. The Moon is 80 percent lit, sets at 3:17 AM…" |
| `…/api/say` | all of sky, weather and GPS |

They answer in the units picked with the **°F / °C** switch at the top of the web page
(Celsius also gives metres); add `&units=us` or `&units=metric` to override. In the **Shortcuts** app: **+** → add **Get Contents of
URL** with one of the URLs → add **Speak Text** with *Contents of URL* → name the shortcut
(e.g. "Sky report"). Then "Hey Siri, sky report". Siri's own HomeKit answer to "What's the
humidity?" can't be changed, so for humidity with the dew point and the gap to the air
temperature, make a shortcut from the `what=dew` URL and call it something like "Dew check". It needs the phone on your home Wi-Fi (or a
VPN to it).

## MCP endpoint (for AI assistants)

`http://<board-ip>:5001/mcp` is a [Model Context Protocol](https://modelcontextprotocol.io) server
(Streamable HTTP), so an assistant such as Claude can read the meter directly. Its tools only read;
none of them changes the meter, its calibration or its logs.

| Tool | What it returns |
|---|---|
| `get_current` | live sky brightness, Bortle, light sensor, temperature, humidity, dew point, pressure, GPS, clock, location, calibration summary |
| `get_tonight` | sunset, twilights, sunrise, moonrise/set, dark and Moon-down windows, Moon illumination |
| `get_history` | per-minute sky brightness and temperature for the last 0.1–72 h |
| `list_nights` | one summary per logged night (medians, darkest value, dark hours, Moon, GPS drift) |
| `get_night` | minute-by-minute detail for one night (`date` = YYYY-MM-DD) |
| `list_logs` | the nightly CSV files on the board |
| `get_calibration` | reference sessions, offset, dark levels and their temperature curve |
| `say` | the same sentence Siri speaks (`what` = all, sky, weather, dew, gps, time, tonight) |

**Claude Desktop** (Settings → Developer → Edit Config), in `claude_desktop_config.json`
(needs Node.js; `mcp-remote` bridges the board's HTTP endpoint to the app):

```json
{
  "mcpServers": {
    "sqm-meter": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://<board-ip>:5001/mcp", "--allow-http"]
    }
  }
}
```

Restart Claude Desktop, then ask things like "how dark is it now?" or "which were my three darkest
nights this month?".

**Claude Code:** `claude mcp add --transport http sqm-meter http://<board-ip>:5001/mcp`

Like the web page, it has no password, so keep it on your own network; don't forward the port to
the internet (claude.ai's web connectors need a public HTTPS address, so they can't reach it
anyway). Requests from a web page on another site are refused.

## Tonight card

The **Tonight** card on the web page lists the night's sunset, the ends of civil, nautical and
astronomical twilight (Sun 6°, 12° and 18° below the horizon), the morning twilights, sunrise,
moonrise and moonset, the hours of astronomical darkness, the stretch that is dark with the
Moon down, and how much of the Moon is lit. A bar shows the night from noon to noon, shaded by
how bright the sky is, with the Moon's time above the horizon under it and a line at now. The
times come from the same JPL ephemeris as Trends, at the GPS position (or the ZIP / entered
location), and show in the viewing device's local time. The web page also tells the board its
time zone, so Siri speaks the times locally (`what=tonight` above).

Under those it gives the Moon's distance from Earth's centre and how wide it looks, the next
perigee (closest) and apogee (farthest) with their distances, and the next full and new Moon. A
full Moon closer than 362,000 km is marked **supermoon** (roughly the popular "within 90% of its
closest approach" rule); it is about 30% brighter than one at apogee, which shows in moonlit
sky readings. Distances are in miles with °F and kilometres with °C.

## Log files

The app writes one CSV per night to `~/ArduinoApps/sqm-meter/python/logs/` on the board, named
`sqm_YYYY-MM-DD.csv` for the evening the night starts. A night runs from local solar noon to
noon (from the GPS longitude; the board's time zone until the first fix), so a whole session
lands in one file. Each row is the average of one minute of readings, about 1,440 rows and
roughly 250 KB per day. Temperature and humidity are logged every minute even in daylight,
when the light sensor is saturated. The History chart (up to 72 h) is rebuilt from these files
when the app starts, so a reboot doesn't clear it. Its 6, 12 and 24 month views show one point
per night from the same files: the day's temperature range (low to high, noon to noon) with
its mean, and the sky brightness with the Moon down. A second chart under it plots humidity
and, once a BMP388 is fitted, pressure (sea level when the GPS altitude is known, station
pressure otherwise; inHg with °F, hPa with °C): every minute in the hour views, a daily low–high
band with the mean in the month views. The first long view after installing
reads every file once (up to a minute on the board for two years); after that it's cached.

With add-on sensors the rows gain columns: `sky_temp_c` (corrected sky temperature), `ir_sky_c`
and `ir_amb_c` (the MLX90614's raw sky and body temperatures) and `cloud` (clear, cloudy or
overcast) from the cloud sensor; `imu_alt_deg`, `imu_az_deg` (once the compass has learned),
`imu_vib_mg`, `imu_moving_s` (seconds of slewing in the minute) and `imu_bumps` from the
accelerometer. Files from before get the new header the first time they're written to.

Manage them in the **Log files** section of the web page:

- **Download** or **Delete** a file (Delete asks for a second click).
- Tick several files and use **Delete selected**.
- **Delete files older than** a date: pick the date, press **Preview** to see the list, then
  **Delete** and confirm. Nights before that date are deleted; that night and later are kept.
- **Delete automatically after N days** removes old nights once an hour. 0 (the default)
  keeps everything until you delete it.

A `sqm_log.csv` from earlier versions (one row per reading) shows in the same list and can be
deleted the same way. The same actions are available over HTTP:

```bash
curl -X POST -H "Content-Type: application/json" -d '{"date":"2026-12-01","dry_run":true}' http://<board-ip>:5001/api/logs/delete_older
curl -X POST -H "Content-Type: application/json" -d '{"date":"2026-12-01","dry_run":false}' http://<board-ip>:5001/api/logs/delete_older
```

## Location and time without GPS

The **Backup location and time** card on the web page sets the fallbacks used when the GPS has no fix
(indoors, antenna unplugged, cold start):

- **Location:** pick the **Country** (United States by default), enter its ZIP code or
  postcode and press **Look up and use**. Your browser looks it up (zippopotam.us, free, no
  account) and sends the coordinates to the board, so the board itself doesn't need internet; if
  the browser can't reach the service, the board tries. About 70 countries are covered. In the
  United Kingdom, Guernsey, Jersey and the Isle of Man the service only knows the first half of
  the postcode (SW1A of SW1A 1AA), in Canada the first three characters (M5V) and in the
  Netherlands the four digits (1012): type the full code if you like and the page keeps that
  part. For a country that isn't listed, choose **Other country** and enter latitude and
  longitude. Order of use: a live GPS fix, then the ZIP / postcode / entered location, then the
  last GPS position seen. It sets where each night's log file starts and
  drives twilight and Moon times in Trends.
- **Time:** the board has no battery-backed clock, so it can be wrong after booting without
  network. The app checks its clock against, in order: GPS time (when there is a fix), an NTP
  server (default `pool.ntp.org`, every 15 min), a web server's clock if NTP's UDP port 123 is
  blocked, and finally the clock of the computer that has the web page open. While the board
  clock agrees to within 2 s it is used as is; otherwise the measured offset is added to every
  timestamp (logs, history, Alpaca). Leave the NTP server blank to turn NTP off.
- **Local and sidereal time:** the GPS card shows the local time in the ZIP code's or
  postcode's time zone (looked up once from its coordinates through Open-Meteo, and kept with the
  location; this browser's time zone until then or without one) and the local mean sidereal time at the
  GPS longitude (or the ZIP / postcode / entered longitude without a fix), both ticking from the board's
  GPS-checked clock.

Same from the command line:

```bash
curl -X POST -H "Content-Type: application/json" -d '{"zip":"10001"}' http://<board-ip>:5001/api/location/zip
curl -X POST -H "Content-Type: application/json" -d '{"zip":"SW1A","country":"GB"}' http://<board-ip>:5001/api/location/zip
curl -X POST -H "Content-Type: application/json" -d '{"server":"pool.ntp.org"}' http://<board-ip>:5001/api/time/ntp
curl http://<board-ip>:5001/api/time
```

## Rain or dew

The humidity sensor can't tell dew from rain: either way the air is close to saturated. So once an
hour the board asks [Open-Meteo](https://open-meteo.com) (free, no account or key) for the
weather at its location: the current weather, cloud cover, wind, and how much rain fell in the
last 6 hours. Then:

- The Environment card shows **Weather nearby** (for example "Light rain · 0.08 in past 6 h"),
  **Cloud cover nearby** and **Wind nearby** (speed at 10 m, the direction it blows from, and
  gusts when they're well above the average; mph with °F, km/h with °C), and its tag reads **raining**, **snowing** or **wet after rain** in place of
  **dew risk** when that's the reason for the humidity.
- Siri and the MCP `say` tool say "Open-Meteo reports light rain nearby, so expect wet optics"
  or "It rained about 2 hours ago, so things are still wet from the rain" in place of "Dew is
  likely", and the weather sentence ends with the wind. At night the sky sentence warns that a wet window makes the reading unreliable.
- It checks again straight away when the location changes. With no answer for 2½ hours (no
  internet, service down) it falls back to the dew wording.

The same hourly lookup also fills three rows for observing:

| Row | What it is | Rough guide |
|---|---|---|
| **Jet stream** | Wind at 250 hPa (about 10 km up), now and the highest in the next 12 h | under 40 kt good seeing, 40–80 fair, over 80 poor |
| **Air quality** | US AQI and PM2.5, from Open-Meteo's [air-quality service](https://open-meteo.com/en/docs/air-quality-api) (CAMS) | AQI 0–50 good, 51–100 moderate, over 100 unhealthy for sensitive groups and worse |
| **Transparency (aerosols)** | Aerosol optical depth at 550 nm: haze, smoke and dust between you and the stars | under 0.1 excellent, 0.1–0.2 good, 0.2–0.4 hazy, over 0.4 very hazy |

Strong winds aloft are a rule of thumb for poor seeing, not a seeing forecast; local and
low-level turbulence matter too. At night Siri's sky sentence mentions a strong jet stream or
high aerosols when they'd affect the view, and the weather sentence mentions air quality when the
AQI is over 100.

Open-Meteo blends weather models with recent observations (radar-based nowcasts in North
America), so it can miss a brief local shower. The location is rounded to 0.01° (about 1 km)
before it's sent to either service. Turn the lookup off with the **Check nearby weather online** box on the
Backup location and time card, or:

```bash
curl -X POST -H "Content-Type: application/json" -d '{"enabled":false}' http://<board-ip>:5001/api/settings/weather
curl http://<board-ip>:5001/api/weather
```

Apple Home isn't affected: it shows the Dew Point value and raises no dew or rain alerts.

## Trends

The **Trends** section of the web page reads the nightly log files (pick 14, 30 or 90 nights,
a year, or all):

- **Sky brightness per night**: the median with the Moon below the horizon, the median over all
  dark time, and the darkest 95th percentile, with the Moon's illuminated fraction as bars.
  Only astronomical darkness counts (Sun more than 18° below the horizon), worked out from the
  logged GPS position. Values are recomputed from `raw_norm` with the current calibration, so
  nights logged before a calibration change still compare.
- **GPS position per night**: each night's average position as east, north and altitude
  offsets in metres from the average over the range. The text under the chart gives the
  normal wander within a night and the largest change between nights, and says whether that
  change is bigger than GPS noise (a sign the meter or antenna moved).
- **Night of**: click any night in the charts or the table to see it minute by minute: sky
  brightness and temperature with twilight and Moon-up shading, the GPS fixes scattered
  around that night's average (with the 2DRMS circle), and altitude and satellites over time.
- **Sun and Moon** (the card under Trends): the Sun's and Moon's height above the horizon for
  the same night, every 10 minutes from local noon to noon, with the horizon, the −18° line
  where astronomical darkness starts, and a line for now when it's tonight. The curves cover
  the whole night, including hours that weren't logged or are still to come.
  A link under it opens [Astrospheric](https://www.astrospheric.com)'s cloud, seeing and
  transparency forecast for the location in use (North America only).

Hover over a chart for values. The same data is available as JSON from
`/api/trends?nights=30` and `/api/night?date=YYYY-MM-DD`.

### Sun and Moon positions

Trends and the night view use NASA JPL's **DE421** ephemeris through
[Skyfield](https://rhodesmill.org/skyfield/) for twilight, Moon-up times and the Moon's phase
(accurate to milliarcseconds; the Moon's lit fraction to better than 0.001). App Lab installs
Skyfield and the ephemeris (the `skyfield-data` package, about 17 MB) from
`python/requirements.txt` the first time the app starts after you copy the file over, so that
start takes a few minutes. The Trends section says which source is in use. If Skyfield can't be
installed, the app falls back to built-in Astronomical Almanac formulas (about 0.3° for the
Moon), and you can also put a `de421.bsp` file in the app's `python` folder yourself.

## Clear-sky alert

The **Clear-sky alert** card near the bottom of the page (click its title to fold it) sends you
one message on a day when tonight looks clear, by MQTT, by [Pushover](https://pushover.net), or
both.

**How it decides.** Once a day, at the time you set (15:00 by default, local time for the
location in use), the board takes Open-Meteo's hourly cloud cover forecast for the rest of
tonight's astronomical darkness. If there's a stretch at least as long as you asked for (2 h by
default) with cloud at or below your limit (20% by default), it sends the alert; otherwise it
records "not clear" and doesn't look again until the next day. If the board can't get a
forecast at the check time (no internet yet), it tries again every 5 minutes. Changing the
rules lets that day's check run again. It needs **Check nearby weather online** switched on.

The forecast comes from Open-Meteo rather than Astrospheric: Astrospheric's forecast data is
only available through its paid Pro API. The alert carries a link to Astrospheric's forecast
for the location in use so you can check its cloud, seeing and transparency maps.

**Seeing and your sky.** The message also says what to expect in the clear stretch:

- **Seeing** and **transparency** from [7Timer!](https://www.7timer.info)'s free ASTRO
  forecast (3-hourly; seeing in arcseconds, e.g. "average, about 1.25–1.5″"), plus the strongest
  jet-stream wind from Open-Meteo (strong winds aloft blur the image). Seeing forecasts are
  rough: treat them as a hint.
- **Expected sky brightness and Bortle class**, from the meter's own readings. The board takes
  last night's astronomical darkness on the hours Open-Meteo says were clear (30% cloud or
  less; with a cloud sensor, the minutes it saw clear instead, and with an accelerometer only
  the minutes the meter pointed at the zenith), and takes the Moon's light out of each minute with the Krisciunas & Schaefer moonlight
  model, from the Moon's height and how much of it was lit. Minutes when the Moon gave more
  than three quarters of the light are skipped, since the model is only good to about 20%. The
  median is your sky without the Moon, and its Bortle class. Tonight's Moon is then added back
  to give the brightness to expect with the Moon down and while it's up.
  After a cloudy night, or one too moonlit to use, the last good estimate is kept, and the
  message names the night it came from. The first estimate needs one night with at least 30
  usable minutes and a known location. Bortle classes are from zenith readings: 1 at 21.99
  mag/arcsec² or darker, 2 at 21.89, 3 at 21.69, 4 at 20.49, 5 at 19.50, 6 at 18.94, 7 at 18.38,
  8–9 brighter.

The card shows both lines under tonight's forecast, and **Send a test** includes them so you can
see what tonight's alert would say.

**Cloud sensor messages.** With an MLX90614 fitted, the card offers one more box: *Also send one
when the cloud sensor sees the sky clear after cloud, or cloud over after clear*. During
astronomical darkness the board then sends "Sky clearing" when the sensor turns clear after at
least 20 minutes of cloud, and "Clouds coming in" when it turns cloudy or overcast after at
least 20 minutes of clear sky, at most one message per half hour, on the same channels. MQTT
messages carry `"kind": "cloud-sensor"` and a `cloud_sensor` object (state, corrected and raw
sky temperature, estimated cover), so a home automation can tell them from the forecast alert
(`"kind": "clear-sky"`).

**MQTT.** Enter the broker's address, port (1883, or 8883 with TLS), username, password and a
topic (`sqm/alerts/clear-sky` by default). The board publishes once at QoS 1, not retained. Use the broker's IP address if you can: the
app runs in a container that can't look up `.local` names the usual way, so for those it asks
on the LAN itself (multicast DNS), which works only if the container can reach it.
The message is JSON by default:

```json
{"title": "Clear sky tonight",
 "message": "Clear sky forecast tonight: 9:10 PM to 2:00 AM (4.8 h of astronomical darkness with cloud at or below 12%). Moon 23% lit, 3.1 h dark with the Moon down. Seeing good, about 1–1.25″ (7Timer), jet stream up to 35 kn (good), transparency good. Expected sky: about 20.3 mag/arcsec² with the Moon down, 19.9 while it's up. Bortle 5 (suburban sky), from last night's clear hours, Moon-corrected.",
 "url": "https://www.astrospheric.com/?Latitude=…&Longitude=…&Loc=Forecast",
 "url_title": "Astrospheric forecast", "source": "sqm-meter", "kind": "clear-sky",
 "priority": 0, "priority_name": "normal", "night": "2026-12-24",
 "seeing": {"source": "7Timer", "seeing_code": 4, "seeing_arcsec": "1–1.25″", "seeing": "good",
            "seeing_best_code": 4, "seeing_worst_code": 4, "transparency_code": 3, "transparency": "good",
            "transparency_mag_per_airmass": "0.4–0.5", "jet_max_kn": 35, "jet_seeing": "good"},
 "sky": {"bortle": "5", "bortle_words": "suburban sky", "site_mpsas": 20.26, "expected_moon_down": 20.26,
         "expected_moon_up": 19.9, "from_night": "2026-12-23", "clear_checked": true,
         "moon_corrected_minutes": 148, "minutes": 212}}
```

or plain text (`title: message url`) if you pick that. A test message has `"kind": "test"`.
To watch for it:

```bash
mosquitto_sub -h <broker-ip> -u <user> -P <password> -t 'sqm/alerts/#' -v
```

**Pushover.** On [pushover.net](https://pushover.net/apps/build) create an application (any
name, e.g. SQM meter) and copy its API token; your user key is on the Pushover dashboard.
Paste both into the card and tick Pushover. The notification opens the Astrospheric link when
tapped.

**Priority.** Each kind of message has its own priority, used by both channels: the clear-sky
forecast (also used for tests), and, with the cloud sensor, *sky clearing* and *clouds coming
in*. The levels are Pushover's: **Lowest** (no notification), **Quiet** (no sound), **Normal**,
**High** (sounds even in your Pushover quiet hours) and **Emergency** (keeps sounding every few
minutes until you acknowledge it in the app; set how often and for how long, up to 3 hours).
MQTT has no priority of its own, so the JSON message carries `priority` (-2 to 2) and
`priority_name` (`lowest`, `quiet`, `normal`, `high`, `emergency`) for Home Assistant or
Node-RED to act on; for example, Emergency for *clouds coming in* to close a roof.

**Send a test** sends a message on each channel you've ticked and shows which worked. The card
also shows tonight's forecast window, the hourly cloud cover through the dark, when the daily
check ran and what it found, and the last alert sent.

The MQTT password and the Pushover token and user key are stored only in the board's
`settings.json` and are never sent back to the page; leave a box blank to keep what's saved.
Or from the command line:

```bash
curl -X POST -H "Content-Type: application/json" \
  -d '{"enabled":true,"mqtt":true,"host":"<broker-ip>","user":"sqm","password":"<password>","max_cloud":20,"min_hours":2,"after":"15:00"}' \
  http://<board-ip>:5001/api/settings/alert
curl -X POST http://<board-ip>:5001/api/alert/test -H "Content-Type: application/json" -d '{}'
curl http://<board-ip>:5001/api/alert
```

## Calibrate

Fit the window glass before calibrating: the IR-cut filter changes how much light reaches the
sensor, so a calibration made without it (or with a different glass) doesn't carry over.

1. Cap the tube, wait 5 min, then **Measure dark** on the web page.
2. On a clear moonless night, beside a reference SQM at zenith, enter its reading under
   **Add calibration session**. Repeat on a few nights; sessions are averaged.

### Temperature-matched dark levels

The TSL2591's dark signal grows with temperature, so one dark level measured in winter is too
small in summer (and the other way round), which matters most at dark sites. Each **Measure dark**
is saved with the air temperature from the Modulino. With one dark, or several within 3 °C of each
other, the same dark is used at every temperature, as before. Once you have two or more that are
at least 3 °C apart, the meter fits a curve through them (dark = e^(a + b·T), the usual way a
photodiode's dark signal behaves) and subtracts the dark that matches each minute's temperature.
That applies to live readings, the logs, History, Trends and the Night view, so earlier nights are
recalculated with the curve too.

- Measure a dark on a cold night and again on a warm one, and add more over the year. A new dark
  within 1 °C of an older one replaces it; up to 12 are kept.
- Beyond the measured range the curve is held 8 °C past the warmest or coldest dark, rather than
  guessed further. The Calibration card says when the current temperature is outside the range.
- Each dark is listed with its temperature on the Calibration card, where you can delete one.
  **Clear all darks** removes them all.
- The curve can't make the dark fall as it gets warmer, and it can't double faster than every 3.5 °C,
  so one noisy dark can't throw it off badly.
