# SQM meter — Arduino UNO Q

A sky quality meter built on an Arduino UNO Q (4 GB): a TSL2591 light sensor behind a
baffled 20° field-of-view tube, a Modulino Thermo for temperature and humidity, and a
NEO-7M GPS with a helix GNSS antenna, in a 3D-printed enclosure.

The board serves a web UI with live readings, history and calibration, an **ASCOM Alpaca
ObservingConditions** device (no Windows driver needed), and the raw GPS **NMEA stream over
TCP**.

## Repository layout

```
applab/sqm-meter/        the Arduino App Lab app — copy this folder to the board
├── app.yaml
├── sketch/sketch.ino    STM32 microcontroller: sensors + GPS UART -> Bridge
└── python/              Linux side: web UI, calibration, Alpaca, NMEA server
    ├── main.py
    ├── alpaca.py
    ├── gps.py
    └── index.html
cad/
├── sqm_case.py          parametric enclosure (generates every STL)
└── requirements.txt
stl/                     print files, rebuilt by GitHub Actions from cad/sqm_case.py
```

## Print files

| File | Material | Orientation / notes |
|---|---|---|
| `base.stl` | ASA or PETG, light colour | As exported, no supports |
| `lid.stl` | ASA or PETG | As exported (upside down) |
| `thermo_panel.stl` | ASA or PETG | As exported (outer face down) |
| `fov_tube.stl` | Black ASA or PETG | Upright, flange down, 0.12–0.16 mm layers |
| `window_ring.stl` | Black ASA or PETG | As exported (notches on the bed), 0.12–0.16 mm layers |
| `window_gasket_TPU.stl` | TPU (AMS) | Flat, bead up, 0.1 mm layers, 100 % infill |
| `window_ring_key.stl` | Any | Tool for turning the window ring |

The STLs are generated, not hand-edited. To change a dimension, edit the parameters at the
top of `cad/sqm_case.py` and push; the **Build STLs** workflow regenerates `stl/` (also
downloadable as a workflow artifact). To build locally:

```bash
pip install -r cad/requirements.txt
python3 cad/sqm_case.py        # writes the STLs next to the script
```

Measure your boards first and adjust: `USBC_YC`, `TSL_BW` / `TSL_BH` / `TSL_CHIP_DX` /
`TSL_CHIP_DY`, `GPS_L` / `GPS_W` / `GPS_SO_H`, `GLASS_T`, `THREAD_CLR`, `GASKET_BEAD`.

## Hardware

- M3 self-tapping screws: 4× lid, 4× UNO Q, 4× Modulino, 2× panel roof
- 4× M3×12 bolts + nuts: FOV tube to lid
- 25 mm round glass or IR-cut filter, 0.5 mm (window)
- SMA female bulkhead → right-angle SMA male pigtail, RG316, 10–15 cm
- Qwiic cable (Modulino), Dupont F-F jumpers (TSL2591, GPS)

## Wiring (all 3.3 V logic)

| Device | Pin | UNO Q |
|---|---|---|
| TSL2591 | VIN / GND / SDA / SCL | 3.3V / GND / SDA / SCL (next to AREF) |
| Modulino Thermo | Qwiic | Qwiic connector |
| NEO-7M | VCC / GND / TXD / RXD / PPS | 3.3V / GND / D0 / D1 / D2 (optional) |

Tape over the board LEDs inside the box (UNO Q, GPS) so they can't leak light into the sensor.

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

## Endpoints

| Port | What |
|---|---|
| 5001 | Web UI; `/api/current`, `/api/sqm`, `/api/tsl2591`, `/api/environment`, `/api/gps`, `/api/history?hours=6`, `/csv` |
| 11111 | ASCOM Alpaca ObservingConditions: SkyQuality, SkyBrightness, Temperature, Humidity, DewPoint; `GPS.Position` and `SQM.Reading` actions |
| 32227/udp | Alpaca discovery |
| 10110 | Raw NMEA over TCP (map to a virtual COM port for N.I.N.A. etc.) |

### ASCOM

ASCOM Chooser → **Alpaca → Enable Discovery → Discover Now**, pick **SQM Meter**, and let it
create the driver. If discovery finds nothing, use **Alpaca → Create Alpaca Driver (Admin)**
and enter the board's IP, port 11111, device 0 under Properties. Give the board a fixed IP.

## Calibrate

1. Cap the tube, wait 5 min, then **Measure dark** on the web page.
2. On a clear moonless night, beside a reference SQM at zenith, enter its reading under
   **Add calibration session**. Repeat on a few nights; sessions are averaged.
