"""UNO Q Linux side: SQM web server with calibration.

The MCU sketch sends raw data over the Bridge; this process applies the
calibration (zero point, offset, dark), keeps history, logs CSV, and serves:

  GET  /                          web UI
  GET  /api/current               everything below in one object
  GET  /api/sqm                   sky brightness (calibrated mag/arcsec^2)
  GET  /api/tsl2591               latest raw TSL2591 frame + lux
  GET  /api/environment           Modulino Thermo temperature / humidity / dew point
  GET  /api/weather               nearby rain / snow / fog / cloud from Open-Meteo (tells rain from dew)
  GET  /api/history?hours=6       SQM + environment history
  GET  /api/calibration           calibration state
  POST /api/calibration/reference {"reference": 20.85, "minutes": 10}
  POST /api/calibration/offset    {"offset": 0.12}
  POST /api/calibration/dark      {"minutes": 5}     (sensor capped)
  POST /api/calibration/dark/clear
  POST /api/calibration/session/delete {"id": "..."}
  POST /api/calibration/reset
  GET  /api/gps                   GPS (NEO-7M or NEO-M8N) position / fix / satellites / UTC
  GET  /api/cloud                 MLX90614 cloud sensor: corrected sky temperature, clear / cloudy / overcast
  POST /api/settings/cloud        {"clear": -5, "cloudy": 0, "k1": 33, ...}  limits (C) and correction factors
  GET  /api/motion                accelerometer: pointing altitude / azimuth, slews, settling, bumps, vibration
  POST /api/motion/zenith         {}  the telescope (or meter) points straight up now: use this as the axis
  POST /api/motion/zenith/reset   back to the board's own +Z axis
  POST /api/motion/align          {"az": 182.5}  true azimuth the telescope points at now; {"clear": true} to drop
  POST /api/settings/scope3d     {"mount": "eq", "ota_len_mm": 560, "ota_d_mm": 95, "rings_mm": 30, "saddle_mm": 150,
                                  "head_mm": 110, "cw_mm": 330, "stand": "pier", "stand_mm": 1000,
                                  "style": "classic" | "ap" | "harmonic"}  (cw_mm 0: no counterweight)
                                  the Telescope card's 3D model (any of these)
  POST /api/motion/correct        {"alt": 41.2, "az": 182.5}  where the telescope really points now (either one);
                                  tilts the pointing axis and / or sets the azimuth alignment. {"undo": true}
                                  puts back the axis and alignment from before the last zenith / align / correct
  POST /api/motion/compass/reset  forget the learned compass and start again
  GET  /api/hardware              which sensors the sketch found, and where
  GET  /csv                       tonight's log (one CSV per night, one row per minute)
  GET  /api/logs                  list of log files
  GET  /api/trends?nights=30      one summary per night (SQM, Moon, weather, GPS); 0 = all nights
  GET  /api/night?date=YYYY-MM-DD per-minute SQM, Sun/Moon altitude and GPS for one night
  GET  /api/tonight               sunset, twilight, sunrise, moonrise/set and dark windows tonight
  GET  /logs/<name>               download one log file
  POST /api/logs/delete           {"names": ["sqm_2026-12-01.csv", ...]}
  POST /api/logs/delete_older     {"date": "2026-12-01", "dry_run": true}  files older than the date
  POST /api/logs/retention        {"days": 365}   0 = keep forever
  GET  /api/say?what=all          one spoken sentence or three, for Siri Shortcuts:
                                  what = all | sky | clouds | scope | weather | dew | gps | time | tonight,
                                  units = us | metric
                                  (default: the °F / °C choice on the web page)
  POST /api/settings/units        {"unit": "C"}   temperature units for the page and Siri
  POST /api/settings/mode         {"mode": "telescope"}   "station" (fixed, looking up) or "telescope"
                                  (riding on a telescope: the page shows the Telescope motion card)
  POST /api/settings/ui           {"theme": "night", "folds": {"cal": true}, "pos_fade": 3600, "flip": false}
                                  the page's display choices, shared by every device (in /api/current as "ui")
  POST /api/settings/weather      {"enabled": false}  stop the Open-Meteo lookup
  GET  /api/alert                 clear-sky alert: settings (no password), tonight's verdict, last sent
  POST /api/settings/alert        {"enabled", "mqtt", "host", "port", "user", "password", "topic",
                                   "format", "tls", "pushover", "po_token", "po_user", "po_priority",
                                   "pri_clearing", "pri_clouding", "po_retry", "po_expire",
                                   "max_cloud", "min_hours", "after"}
                                  priorities -2 lowest, -1 quiet, 0 normal, 1 high, 2 emergency (Pushover
                                  repeats it every po_retry s until acknowledged, for up to po_expire s):
                                  po_priority for the forecast alert and tests, pri_clearing / pri_clouding
                                  for the cloud sensor's messages; MQTT JSON carries it as "priority"
  POST /api/alert/test            send a test message on each channel that's set up
  GET  /api/time                  clock status: GPS / NTP offsets, correction in use
  POST /api/time/ntp              {"server": "pool.ntp.org"}  set server ('' = off) and check now
  GET  /api/location              location in use (GPS fix, ZIP / manual, or last GPS)
  POST /api/location/zip          {"zip": "10001", "country": "US"}   look up a ZIP / postcode, used without GPS
  POST /api/location/manual       {"lat": 40.75, "lon": -73.99, "place": "back yard"}
  POST /api/location/clear
  POST /api/time/browser          {"t": <ms since 1970>}  the web page's clock, last-resort time

Also started:
  TCP 10110   raw NMEA stream from the GPS (NMEA-over-TCP) for PC software
  TCP 11111   ASCOM Alpaca ObservingConditions device (see alpaca.py)
  UDP 32227   Alpaca discovery
"""
import atexit, csv, io, json, math, os, re, signal, statistics, sys, threading, time, traceback, uuid
from collections import deque
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import urllib.request, urllib.error

from arduino.app_utils import App, Bridge

import alpaca
import mcp_server as mcp
import trends
import skyest
import timesrc
import weather
import postcodes
import alerts
import cloud
import motion
from gps import GPS

PORT = int(os.environ.get("SQM_PORT", "5001"))
ALPACA_PORT = int(os.environ.get("SQM_ALPACA_PORT", "11111"))
NMEA_PORT = int(os.environ.get("SQM_NMEA_PORT", "10110"))
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("SQM_DATA_DIR", HERE)
CAL_FILE = os.path.join(DATA, "calibration.json")
LOG_FILE = os.path.join(DATA, "sqm_log.csv")          # legacy single log (still listed)
LOG_DIR = os.path.join(DATA, "logs")                    # one CSV per night: sqm_YYYY-MM-DD.csv
SETTINGS_FILE = os.path.join(DATA, "settings.json")
os.makedirs(LOG_DIR, exist_ok=True)
INDEX = os.path.join(HERE, "index.html")

GAIN_MULT = [1.0, 25.0, 428.0, 9876.0]
GAIN_NAME = ["low (1x)", "medium (25x)", "high (428x)", "max (9876x)"]
INT_MS = 600.0
LUX_DF = 408.0                       # TSL2591 lux coefficient (Adafruit/ams)
STALE_S = 60
SQM_STALE_S = 150                    # a dark-sky reading takes up to ~56 s

LOG_FIELDS = ["utc", "readings", "mpsas", "mpsas_uncal", "err", "raw_norm", "counts", "samples",
              "gain_idx", "temp_c", "rh", "dewpoint_c", "zero_point", "offset", "dark_norm",
              "gps_lat", "gps_lon", "gps_alt_m", "gps_sats", "gps_hdop", "pressure_hpa",
              "sky_temp_c", "ir_sky_c", "ir_amb_c", "cloud",
              "imu_alt_deg", "imu_az_deg", "imu_vib_mg", "imu_moving_s", "imu_bumps"]

lock = threading.Lock()
gps = GPS()
CLOCK = None                          # set up once settings are loaded (needs the NTP server name)

def wallclock():
    """Current time: the system clock, corrected from GPS (or NTP as the backup) when it is off."""
    return CLOCK.now() if CLOCK else time.time()
tsl = {}                             # latest frame
env = {}                             # latest environment
baro = {}                            # latest BMP388 reading (optional sensor)
sqm = {}                             # latest completed SQM reading
sqm_hist = deque(maxlen=20000)       # raw readings (t, raw_norm, counts, samples, gain), for calibration
chart_hist = deque(maxlen=72 * 60 + 60)   # one point per minute (t, mean raw_norm), for the chart
env_hist = deque(maxlen=72 * 60 + 60)     # one point per minute (t, temp_c, rh), for the chart
acc = {"m": None}                    # readings of the minute being averaged
baro_hist = deque(maxlen=72 * 60 + 60)   # one point per minute (t, station hPa): chart and 3 h tendency
CLOUD = cloud.Cloud()                # MLX90614 sky thermometer (optional)
MOTION = motion.Motion()             # accelerometer / IMU (optional)
hardware = {}                        # what the sketch found: {"tsl": "TSL2591 0x29 header", ...}


# ---------------------------------------------------------------- settings + log files
SETTING_DEFAULTS = {"retention_days": 0,
                    "latitude": None, "longitude": None,            # last GPS position
                    "manual": None,                                  # {zip, place, lat, lon} fallback
                    "ntp_server": "pool.ntp.org",
                    "temp_unit": "F",                                # web page and Siri: "F" or "C"
                    "mode": "station",                               # "station" or "telescope" (shows the motion card)
                    "weather_lookup": True,                          # ask Open-Meteo about rain
                    "alert": None,                                   # clear-sky MQTT alert (see ALERT_DEFAULTS)
                    "cloud": None,                                   # cloud sensor limits (see cloud.DEFAULTS)
                    "motion": None}                                  # pointing axis, compass fit, azimuth offset

def load_settings():
    try:
        with open(SETTINGS_FILE) as f:
            return {**SETTING_DEFAULTS, **json.load(f)}
    except (OSError, ValueError):
        return dict(SETTING_DEFAULTS)

def save_settings():
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(settings, f, indent=2)
    os.replace(tmp, SETTINGS_FILE)

settings = load_settings()
CLOCK = timesrc.Clock(gps, lambda: settings.get("ntp_server", ""))
WX = weather.Weather(lambda: current_site(), lambda: bool(settings.get("weather_lookup", True)), wallclock)


# ---------------------------------------------------------------- location
def current_site():
    """(lat, lon, source): a live GPS fix first, then the ZIP / manual location, then the last
    GPS position seen. None when there is nothing yet."""
    g = gps.view()
    if g.get("fix") and g.get("latitude") is not None and g.get("longitude") is not None:
        return g["latitude"], g["longitude"], "gps"
    m = settings.get("manual")
    if m and m.get("lat") is not None:
        return m["lat"], m["lon"], "zip" if m.get("zip") else "manual"
    if settings.get("latitude") is not None and settings.get("longitude") is not None:
        return settings["latitude"], settings["longitude"], "last_gps"
    return None

def site_view():
    s = current_site()
    return {"in_use": {"lat": s[0], "lon": s[1], "source": s[2]} if s else None,
            "manual": settings.get("manual"),
            "last_gps": {"lat": settings.get("latitude"), "lon": settings.get("longitude")}
                        if settings.get("latitude") is not None else None}

_tz_busy = threading.Lock()

def zip_tz_worker():
    """Find the time zone of the ZIP / entered location once (it stays with that location).
    Retries every 10 minutes until it has an answer, e.g. after booting without internet."""
    if not _tz_busy.acquire(blocking=False):
        return
    try:
        while True:
            m = settings.get("manual")
            if not m or m.get("lat") is None or m.get("tz"):
                return
            try:
                tz = weather.time_zone(m["lat"], m["lon"])
            except Exception as e:
                print(f"sqm-meter: time zone lookup for the ZIP location failed ({e}); retrying in 10 min", flush=True)
                time.sleep(600)
                continue
            with lock:
                if settings.get("manual") is m:          # unless the location changed meanwhile
                    m["tz"] = tz
                    save_settings()
            return
    finally:
        _tz_busy.release()

def zip_tz_lookup():
    threading.Thread(target=zip_tz_worker, daemon=True).start()

NIGHT_RE = re.compile(r"^sqm_(\d{4}-\d{2}-\d{2})\.csv$")
LEGACY_RE = re.compile(r"^sqm_log[\w.-]*\.csv$")

def night_of(ts):
    """Date of the evening a night starts. Nights run local noon to noon: local solar
    time from the GPS longitude when known, otherwise the board's own time zone."""
    site = current_site()
    off = site[1] / 15.0 * 3600 if site else time.localtime(ts).tm_gmtoff
    return datetime.fromtimestamp(ts + off - 12 * 3600, timezone.utc).date()

def night_window(ts):
    """(night date, start, end): local noon to noon, the same boundaries as the log files."""
    site = current_site()
    off = site[1] / 15.0 * 3600 if site else time.localtime(ts).tm_gmtoff
    d = night_of(ts)
    t0 = datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc).timestamp() - off
    return d, t0, t0 + 86400

def night_file(ts):
    return os.path.join(LOG_DIR, f"sqm_{night_of(ts).isoformat()}.csv")

def log_path(name):
    """Map a listed log name to its path; None if it isn't one of ours."""
    if NIGHT_RE.match(name):
        return os.path.join(LOG_DIR, name)
    if LEGACY_RE.match(name):
        return os.path.join(DATA, name)
    return None

def list_logs():
    out = []
    current = os.path.basename(night_file(wallclock()))
    entries = [(n, LOG_DIR) for n in os.listdir(LOG_DIR) if NIGHT_RE.match(n)]
    entries += [(n, DATA) for n in os.listdir(DATA) if LEGACY_RE.match(n)]
    for n, d in entries:
        p = os.path.join(d, n)
        try:
            st = os.stat(p)
        except OSError:
            continue
        m = NIGHT_RE.match(n)
        night = m.group(1) if m else None
        rows = None
        if st.st_size < 5_000_000:
            with open(p, "rb") as f:
                rows = max(0, sum(1 for _ in f) - 1)
        out.append({"name": n, "night": night,
                    "date": night or datetime.fromtimestamp(st.st_mtime).date().isoformat(),
                    "bytes": st.st_size, "rows": rows, "current": n == current,
                    "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds")})
    out.sort(key=lambda x: (x["date"], x["name"]), reverse=True)
    return out

def delete_logs(names):
    deleted, missing = [], []
    for n in names:
        p = log_path(str(n))
        if p and os.path.exists(p):
            os.remove(p)
            deleted.append(n)
        else:
            missing.append(n)
    return deleted, missing

def older_than(date_str):
    cutoff = datetime.strptime(date_str, "%Y-%m-%d").date().isoformat()
    return [f["name"] for f in list_logs() if f["date"] < cutoff]

def apply_retention():
    days = int(settings.get("retention_days") or 0)
    if days > 0:
        cutoff = (night_of(wallclock()) - timedelta(days=days)).isoformat()
        delete_logs([f["name"] for f in list_logs() if f["date"] < cutoff])


# ---------------------------------------------------------------- calibration
DEFAULT_CAL = {"zero_point": 12.6, "mode": "sessions", "manual_offset": 0.0,
               "sessions": [], "dark_norm": 0.0, "dark_utc": None, "darks": []}

def load_cal():
    try:
        with open(CAL_FILE) as f:
            c = {**DEFAULT_CAL, **json.load(f)}
    except (OSError, ValueError):
        return json.loads(json.dumps(DEFAULT_CAL))
    if not c["darks"] and c.get("dark_norm"):          # a single dark from before temperature matching
        c["darks"] = [{"id": "legacy", "utc": c.get("dark_utc"), "temp_c": None,
                       "dark_norm": c["dark_norm"], "n": None, "sem_pct": None}]
    return c

def save_cal():
    tmp = CAL_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cal, f, indent=2)
    os.replace(tmp, CAL_FILE)

cal = load_cal()

def current_offset():
    if cal["mode"] == "manual":
        return cal["manual_offset"]
    s = cal["sessions"]
    return statistics.fmean(x["offset"] for x in s) if s else 0.0

# ---------------------------------------------------------------- temperature-matched dark level
# The TSL2591's dark signal grows roughly exponentially with temperature. Each Measure dark is
# stored with the air temperature; with two or more spanning a few degrees, the dark used for a
# reading is fitted from them as dark(T) = exp(a + b*T), so a winter dark isn't applied in summer.
DARK_MIN_SPAN_C = 3.0        # fit only when the darks cover at least this range
DARK_EXTRAP_C = 8.0          # beyond the measured range, hold the fit this far out
DARK_MAX_KEEP = 12
DARK_REPLACE_C = 1.0         # a new dark this close in temperature to an old one replaces it

def dark_model():
    """('none'|'single'|'fit', params) from the stored darks."""
    ds = [d for d in cal.get("darks", []) if d.get("dark_norm", 0) > 0]
    if not ds:
        return "none", {"mean": 0.0}
    with_t = [d for d in ds if d.get("temp_c") is not None]
    mean = math.exp(statistics.fmean(math.log(d["dark_norm"]) for d in ds))
    if len(with_t) >= 2:
        ts = [d["temp_c"] for d in with_t]
        if max(ts) - min(ts) >= DARK_MIN_SPAN_C:
            ys = [math.log(d["dark_norm"]) for d in with_t]
            tm, ym = statistics.fmean(ts), statistics.fmean(ys)
            b = sum((t - tm) * (y - ym) for t, y in zip(ts, ys)) / sum((t - tm) ** 2 for t in ts)
            b = min(max(b, 0.0), 0.2)              # dark never falls with heat; at most doubles every 3.5 C
            a = ym - b * tm
            return "fit", {"a": a, "b": b, "t_min": min(ts), "t_max": max(ts), "n": len(with_t), "mean": mean}
    return "single", {"mean": mean}

def env_temp():
    return env["temp_c"] if env.get("ok") and wallclock() - env.get("t", 0) < STALE_S * 3 else None

def dark_at(temp_c=None, model=None):
    kind, p = model or dark_model()
    if kind != "fit":
        return p["mean"]
    t = env_temp() if temp_c is None else temp_c
    if t is None:
        t = (p["t_min"] + p["t_max"]) / 2
    t = min(max(t, p["t_min"] - DARK_EXTRAP_C), p["t_max"] + DARK_EXTRAP_C)
    return math.exp(p["a"] + p["b"] * t)

def dark_summary():
    kind, p = dark_model()
    t = env_temp()
    out = {"kind": kind, "darks": cal.get("darks", []), "now_temp_c": r(t, 1),
           "dark_now": float(f"{dark_at(t):.4g}") if kind != "none" else 0.0}
    if kind == "fit":
        out.update(doubling_c=r(math.log(2) / p["b"], 1) if p["b"] > math.log(2) / 100 else None,
                   range_c=[r(p["t_min"], 1), r(p["t_max"], 1)], n=p["n"],
                   extrapolated=t is not None and not (p["t_min"] <= t <= p["t_max"]))
    return out

def cal_summary():
    s = cal["sessions"]
    spread = statistics.stdev(x["offset"] for x in s) if len(s) > 1 else None
    return {"zero_point": cal["zero_point"], "offset": round(current_offset(), 3),
            "mode": cal["mode"], "manual_offset": cal["manual_offset"],
            "session_spread": round(spread, 3) if spread is not None else None,
            "sessions": s, "dark_norm": cal["dark_norm"], "dark_utc": cal["dark_utc"],
            "dark": dark_summary(), "calibrated": cal["mode"] == "manual" or bool(s)}


# ---------------------------------------------------------------- photometry
def raw_norm(counts, samples, gain_idx):
    return counts / (GAIN_MULT[gain_idx] * (INT_MS / 200.0) * samples)

def uncal_mpsas(rn, temp_c=None):
    n = rn - dark_at(temp_c)
    return cal["zero_point"] - 2.5 * math.log10(n) if n > 0 else None

def to_mpsas(rn, temp_c=None):
    u = uncal_mpsas(rn, temp_c)
    return u + current_offset() if u is not None else None

# Bortle class boundaries in mag/arcsec² (class k is between the k-0.5 and k+0.5 edges).
BORTLE_EDGES = [(22.04, 1.0), (21.99, 1.5), (21.89, 2.5), (21.69, 3.5), (20.49, 4.5),
                (19.50, 5.5), (18.94, 6.5), (18.38, 7.5), (17.00, 8.5), (16.31, 9.0)]

def bortle(m):
    """Bortle estimate to one decimal, linear within each class; rounds to the usual whole class."""
    if m >= BORTLE_EDGES[0][0]:
        return 1.0
    for (m0, b0), (m1, b1) in zip(BORTLE_EDGES, BORTLE_EDGES[1:]):
        if m >= m1:
            return round(b0 + (m0 - m) / (m0 - m1) * (b1 - b0), 1)
    return 9.0

def nelm(m):
    return 7.93 - 5 * math.log10(10 ** (4.316 - m / 5) + 1)

def lux(full, ir, g):
    if full <= 0 or full <= ir:
        return 0.0
    cpl = INT_MS * GAIN_MULT[g] / LUX_DF
    return (full - ir) * (1 - ir / full) / cpl

def dew_point(t, rh):
    b, c = 17.62, 243.12
    g = math.log(rh / 100.0) + b * t / (c + t)
    return c * g / (b - g)

def utc(ts=None):
    return datetime.fromtimestamp(ts or wallclock(), timezone.utc).isoformat(timespec="seconds")

def r(x, n):
    return round(x, n) if x is not None else None


# ---------------------------------------------------------------- bridge handlers
def on_tsl_frame(full, ir, gain_idx, saturated, ok):
    with lock:
        tsl.update(full=full, ir=ir, gain_idx=gain_idx, saturated=bool(saturated),
                   ok=bool(ok), t=wallclock())

def on_env_update(temp_c, rh, ok):
    now = wallclock()
    with lock:
        env.update(temp_c=temp_c, rh=rh, ok=bool(ok), t=now)
        if ok:
            roll_minute(now)
            acc["tc"] += temp_c; acc["rh"] += rh; acc["ne"] += 1

def on_baro_update(pressure_pa, temp_c, ok):
    now = wallclock()
    with lock:
        baro.update(hpa=pressure_pa / 100.0, temp_c=temp_c, ok=bool(ok), t=now)
        if ok:
            roll_minute(now)
            acc["pp"] = acc.get("pp", 0.0) + pressure_pa / 100.0
            acc["np"] = acc.get("np", 0) + 1

def cloud_cfg():
    return {**cloud.DEFAULTS, **(settings.get("cloud") or {})}

def motion_cfg():
    c = dict(settings.get("motion") or {})
    s = current_site()
    c["_north"] = not (s and s[0] < 0)               # the compass check needs the hemisphere
    return c

def air_temp():
    """Air temperature from the Modulino, when it's fresh (lock held)."""
    if env.get("ok") and wallclock() - env.get("t", 0) < STALE_S:
        return env["temp_c"]
    return None

def on_mlx_update(obj_c, amb_c, ok):
    now = wallclock()
    with lock:
        roll_minute(now)
        ch = CLOUD.feed(obj_c, amb_c, bool(ok), air_temp(), cloud_cfg(), now)
    if ch:
        threading.Thread(target=cloud_alert, args=(ch,), daemon=True).start()

def on_imu_update(line):
    d = motion.parse(line)
    if not d:
        return
    now = wallclock()
    with lock:
        roll_minute(now)
        _, changes = MOTION.feed(d, now, motion_cfg())
        if changes:
            settings["motion"] = {**(settings.get("motion") or {}), **changes}
            save_settings()

def on_hw(text):
    with lock:
        hardware.clear()
        for part in str(text).split(";"):
            k, _, v = part.partition("=")
            if k.strip():
                hardware[k.strip()] = v.strip()
        hardware["t"] = wallclock()

def flush_minute():
    """Write the averaged minute (lock held): one CSV row and one chart point."""
    if acc.get("m") is None or (acc["n"] == 0 and acc["ne"] == 0 and not acc.get("np")
                                and not CLOUD.has_minute(acc["m"]) and not MOTION.has_minute(acc["m"])):
        acc["m"] = None
        return
    t0 = acc["m"] * 60
    row = {"utc": utc(t0), "readings": acc["n"], "zero_point": cal["zero_point"],
           "offset": r(current_offset(), 3)}
    tc_min = acc["tc"] / acc["ne"] if acc.get("ne") else None
    row["dark_norm"] = float(f"{dark_at(tc_min):.6g}")
    if acc["n"]:          # in bright daylight the sensor saturates and only the environment is logged
        rn = acc["rn"] / acc["n"]
        chart_hist.append((t0 + 30, rn))
        row.update(mpsas=r(to_mpsas(rn, tc_min), 3), mpsas_uncal=r(uncal_mpsas(rn, tc_min), 3),
                   err=r(1.0857 / math.sqrt(acc["counts"]), 4) if acc["counts"] > 0 else None,
                   raw_norm=f"{rn:.6g}", counts=acc["counts"], samples=acc["samples"],
                   gain_idx=acc["gain"])
    if acc["ne"]:
        tc, rh = acc["tc"] / acc["ne"], acc["rh"] / acc["ne"]
        env_hist.append((t0 + 30, tc, rh))
        td = dew_point(tc, rh) if rh > 0 else None
        row.update(temp_c=r(tc, 2), rh=r(rh, 1), dewpoint_c=r(td, 2))
    if acc.get("np"):
        p = acc["pp"] / acc["np"]
        baro_hist.append((t0 + 30, p))
        row.update(pressure_hpa=r(p, 2))
    row.update(CLOUD.take_minute(acc["m"]))
    row.update(MOTION.take_minute(acc["m"]))
    g = gps.view()
    if g.get("fix") and g.get("altitude_m") is not None:
        a0 = settings.get("altitude_m")                   # slow average for sea-level pressure
        a1 = g["altitude_m"] if a0 is None else a0 + (g["altitude_m"] - a0) / 60.0
        settings["altitude_m"] = round(a1, 2)
        if a0 is None or abs(a1 - settings.get("_alt_saved", a1)) > 1.0:
            settings["_alt_saved"] = settings["altitude_m"]
            save_settings()
    if g.get("fix"):
        row.update(gps_lat=g["latitude"], gps_lon=g["longitude"], gps_alt_m=g["altitude_m"],
                   gps_sats=g["satellites_used"], gps_hdop=g["hdop"])
        if g["longitude"] is not None and g["latitude"] is not None and (
                settings.get("longitude") is None or settings.get("latitude") is None
                or abs(settings["longitude"] - g["longitude"]) > 0.05
                or abs(settings["latitude"] - g["latitude"]) > 0.05):
            settings["latitude"] = round(g["latitude"], 3)
            settings["longitude"] = round(g["longitude"], 3)
            save_settings()
    path = night_file(t0)
    upgrade_header(path)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
        f.flush()
        os.fsync(f.fileno())              # on disk now, so pulling the power loses nothing
    acc["m"] = None

checked_headers = set()

def upgrade_header(path):
    """A file started by an older version has fewer columns; rewrite it once with the new header."""
    if path in checked_headers or not os.path.exists(path):
        return
    checked_headers.add(path)
    with open(path, newline="", errors="replace") as f:
        rd = csv.DictReader(log_lines(f))
        if rd.fieldnames == LOG_FIELDS:
            return
        rows = list(rd)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)

def roll_minute(now):
    """Start a new minute (lock held), writing out the previous one."""
    minute = int(now // 60)
    if acc.get("m") != minute:
        flush_minute()
        acc.update(m=minute, rn=0.0, n=0, counts=0, samples=0, gain=0, tc=0.0, rh=0.0, ne=0, pp=0.0, np=0)

def on_sqm_update(counts, samples, gain_idx):
    if samples <= 0:
        return
    now = wallclock()
    rn = raw_norm(counts, samples, gain_idx)
    with lock:
        sqm.update(counts=counts, samples=samples, gain_idx=gain_idx, raw_norm=rn, t=now)
        sqm_hist.append((now, rn, counts, samples, gain_idx))
        roll_minute(now)
        acc["rn"] += rn; acc["n"] += 1
        acc["counts"] += counts; acc["samples"] += samples; acc["gain"] = gain_idx

HIST_S = 72 * 3600

def _ts(v):
    return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()

def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None

def log_lines(f):
    """Lines of a log file with NUL bytes dropped: a power cut can leave a run of zeros where
    the last write was, and the next row is appended straight after them."""
    for line in f:
        yield line.replace("\0", "") if "\0" in line else line

def seed_history():
    """After a restart, refill the history chart (SQM and temperature) from the logs."""
    since, late = wallclock() - HIST_S, wallclock() + 120
    sq, en, bp, sk = {}, {}, {}, {}
    for name in sorted(n for n in os.listdir(LOG_DIR) if NIGHT_RE.match(n))[-4:]:
        try:
            with open(os.path.join(LOG_DIR, name), newline="", errors="replace") as f:
                for row in csv.DictReader(log_lines(f)):
                    try:
                        t = _ts(row["utc"]) + 30
                    except (KeyError, ValueError, AttributeError):
                        continue                  # one damaged row, not the whole night
                    if t < since or t > late:          # a future stamp was misdated
                        continue
                    rn, tc, rh = _num(row.get("raw_norm")), _num(row.get("temp_c")), _num(row.get("rh"))
                    ph = _num(row.get("pressure_hpa"))
                    if ph is not None:
                        bp[t] = ph
                    st = _num(row.get("sky_temp_c"))
                    if st is not None:
                        sk[t] = st
                    if rn is not None:
                        sq[t] = rn
                    if tc is not None and rh is not None:
                        en[t] = (tc, rh)
        except (OSError, csv.Error):
            continue
    merge_history(sq, en)
    with lock:
        for t, p in baro_hist:
            bp[t] = p
        baro_hist.clear(); baro_hist.extend(sorted(bp.items()))
        CLOUD.seed(sorted(sk.items()))
    # data from before the nightly logs existed: the old one-row-per-reading sqm_log.csv
    threading.Thread(target=seed_legacy, args=(since,), daemon=True).start()

def merge_history(sq, en):
    with lock:
        for t, rn in chart_hist:              # what is already in memory wins
            sq[t] = rn
        for t, tc, rh in env_hist:
            en[t] = (tc, rh)
        chart_hist.clear(); chart_hist.extend(sorted(sq.items()))
        env_hist.clear(); env_hist.extend((t, *v) for t, v in sorted(en.items()))

def seed_legacy(since):
    if not os.path.exists(LOG_FILE):
        return
    try:
        with open(LOG_FILE, "rb") as f:
            header = f.readline()
            start, pos, chunk = len(header), os.path.getsize(LOG_FILE), 4 << 20
            while pos > start:                 # walk back from the end to the window start
                pos = max(start, pos - chunk)
                f.seek(pos)
                if pos > start:
                    f.readline()
                line = f.readline().decode(errors="replace")
                if line and _ts(line.split(",", 1)[0]) < since:
                    break
            f.seek(pos)
            if pos > start:
                f.readline()
            text = io.TextIOWrapper(f, encoding="utf-8", errors="replace", newline="")
            cols = header.decode().strip().split(",")
            acc_s, acc_e = {}, {}
            for row in csv.DictReader(text, fieldnames=cols):
                try:
                    t = _ts(row["utc"])
                except (TypeError, ValueError, KeyError):
                    continue
                if t < since:
                    continue
                m = int(t // 60) * 60 + 30
                rn, tc, rh = _num(row.get("raw_norm")), _num(row.get("temp_c")), _num(row.get("rh"))
                if rn is not None:
                    a = acc_s.setdefault(m, [0.0, 0]); a[0] += rn; a[1] += 1
                if tc is not None and rh is not None:
                    a = acc_e.setdefault(m, [0.0, 0.0, 0]); a[0] += tc; a[1] += rh; a[2] += 1
    except (OSError, ValueError, KeyError):
        traceback.print_exc()
        return
    merge_history({t: a[0] / a[1] for t, a in acc_s.items()},
                  {t: (a[0] / a[2], a[1] / a[2]) for t, a in acc_e.items()})

def housekeeping():
    """Close out minutes when readings pause (e.g. daylight), apply retention hourly."""
    last_ret = 0
    while True:
        time.sleep(15)
        with lock:
            if acc.get("m") is not None and acc["m"] < int(wallclock() // 60):
                flush_minute()
            if wallclock() - last_ret > 3600:
                apply_retention()
                last_ret = wallclock()


# ---------------------------------------------------------------- API views (call with lock held)
def view_sqm():
    if not sqm:
        return {"available": False}
    age = wallclock() - sqm["t"]
    m = to_mpsas(sqm["raw_norm"])
    return {"available": True, "stale": age > SQM_STALE_S, "age_s": round(age, 1),
            "utc": utc(sqm["t"]), "mpsas": r(m, 2), "mpsas_uncal": r(uncal_mpsas(sqm["raw_norm"]), 2),
            "err": r(1.0857 / math.sqrt(sqm["counts"]), 3) if sqm["counts"] > 0 else None,
            "bortle": bortle(m) if m is not None else None,
            "nelm": r(nelm(m), 1) if m is not None else None,
            "counts": sqm["counts"], "samples": sqm["samples"], "gain_idx": sqm["gain_idx"],
            "calibrated": cal_summary()["calibrated"],
            "below_dark_floor": m is None,
            "pointing": MOTION.pointing(wallclock())}    # None without an accelerometer

def view_tsl():
    if not tsl:
        return {"available": False}
    age = wallclock() - tsl["t"]
    g = tsl["gain_idx"]
    return {"available": True, "ok": tsl["ok"], "stale": age > 5, "age_s": round(age, 1),
            "full": tsl["full"], "ir": tsl["ir"], "visible": max(tsl["full"] - tsl["ir"], 0),
            "lux": r(lux(tsl["full"], tsl["ir"], g), 5) if tsl["ok"] and not tsl["saturated"] else None,
            "gain_idx": g, "gain": GAIN_NAME[g], "integration_ms": INT_MS,
            "saturated": tsl["saturated"]}

def sea_level_hpa(p, t_c, alt):
    """Station pressure reduced to sea level (hypsometric formula, using the air temperature)."""
    if p is None or alt is None:
        return None
    t = 15.0 if t_c is None else t_c
    return p * (1 - 0.0065 * alt / (t + 0.0065 * alt + 273.15)) ** -5.257

def view_baro():
    if not baro:
        return {"available": False}
    age = wallclock() - baro["t"]
    ok = baro["ok"] and age < STALE_S * 2
    p = baro["hpa"] if ok else None
    t_air = env.get("temp_c") if env.get("ok") else None
    alt = settings.get("altitude_m")
    slp = sea_level_hpa(p, t_air, alt)
    tend, word = None, None
    pts = [(t, v) for t, v in baro_hist if t >= wallclock() - 3.25 * 3600]
    if p is not None and pts and wallclock() - pts[0][0] >= 2.5 * 3600:
        old = [v for t, v in pts if t <= pts[0][0] + 900]
        tend = p - sum(old) / len(old)
        word = "rising" if tend >= 1.0 else "falling" if tend <= -1.0 else "steady"
    return {"available": True, "ok": ok, "stale": age > STALE_S * 2, "age_s": round(age, 1),
            "station_hpa": r(p, 2), "station_inhg": r(p * 0.0295300, 3) if p is not None else None,
            "sea_level_hpa": r(slp, 1), "sea_level_inhg": r(slp * 0.0295300, 2) if slp is not None else None,
            "altitude_m": r(alt, 1), "tendency_3h_hpa": r(tend, 1), "tendency": word,
            "sensor_temp_c": r(baro.get("temp_c"), 1) if ok else None}

def lst_deg(lon, ts=None):
    """Mean sidereal time at a longitude, degrees."""
    d = (ts or wallclock()) / 86400.0 + 2440587.5 - 2451545.0
    return (280.46061837 + 360.98564736629 * d + lon) % 360.0

def view_cloud():
    e = env if env.get("ok") else {}
    return CLOUD.view(cloud_cfg(), wallclock(), rh=e.get("rh"))

def view_motion(track=False):
    site = current_site()
    now = wallclock()
    v = MOTION.view(now, motion_cfg(), site=site, lst_deg=lst_deg(site[1], now) if site else None, track=track)
    v["model"] = settings.get("scope3d") or {}
    return v

def view_hardware():
    if not hardware:
        return {"known": False}
    out = {"known": True, "age_s": round(wallclock() - hardware.get("t", 0)),
           "parts": {k: v for k, v in hardware.items() if k != "t"}}
    return out

def view_env():
    if not env:
        return {"available": False}
    age = wallclock() - env["t"]
    ok = env["ok"]
    t, rh = env["temp_c"], env["rh"]
    td = dew_point(t, rh) if ok and rh > 0 else None
    return {"available": True, "ok": ok, "stale": age > STALE_S, "age_s": round(age, 1),
            "temp_c": r(t, 2) if ok else None, "temp_f": r(t * 9 / 5 + 32, 1) if ok else None,
            "rh": r(rh, 1) if ok else None, "dewpoint_c": r(td, 2),
            "dewpoint_f": r(td * 9 / 5 + 32, 1) if td is not None else None,
            "dew_margin_c": r(t - td, 2) if td is not None else None,
            "dew_risk": (t - td) < 2.5 if td is not None else None}

# ---------------------------------------------------------------- spoken summaries (Siri / Shortcuts)
def _deg(v, pos, neg):
    return f"{abs(v):.2f} degrees {pos if v >= 0 else neg}"

tonight_cache = {}

def view_tonight():
    site = current_site()
    if not site:
        return {"ok": False, "error": "no location yet: wait for a GPS fix or enter a ZIP / postcode"}
    now = wallclock()
    d, t0, t1 = night_window(now)
    key = (d.isoformat(), round(site[0], 2), round(site[1], 2), trends.backend())
    if key not in tonight_cache:
        tonight_cache.clear()
        tonight_cache[key] = trends.tonight(t0, t1, site[0], site[1], now)
    out = dict(tonight_cache[key])
    out["now"] = trends.tonight(now - 60, now + 60, site[0], site[1], now)["now"]   # cheap: 2 samples
    try:
        out["moon_orbit"] = trends.moon_orbit(now)      # distance, next perigee / apogee / full / new
    except Exception as e:                             # never break the Tonight card over it
        out["moon_orbit"] = None
        print(f"sqm-meter: Moon distance failed: {e}", flush=True)
    out.update(night=d.isoformat(), start=round(t0), end=round(t1), site_source=site[2],
               ephemeris=trends.backend())
    return out

def local_tz():
    """The viewer's time zone, sent by the web page, for spoken times (the app's container is UTC)."""
    name = settings.get("tz")
    if name:
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(name)
        except Exception:
            pass
    if settings.get("tz_offset_min") is not None:
        return timezone(timedelta(minutes=settings["tz_offset_min"]))
    return None

def _spoken_time(t):
    tz = local_tz()
    d = datetime.fromtimestamp(t, tz) if tz else datetime.fromtimestamp(t, timezone.utc)
    s = d.strftime("%I:%M %p").lstrip("0")
    return s if tz else s + " UTC"

def say_tonight():
    v = view_tonight()
    if v.get("ok") is False:
        return "I don't know where the meter is yet, so I can't work out tonight's times."
    ev = {}
    for e in v["events"]:
        ev.setdefault(e["key"], e["t"])
    now = wallclock()
    parts = []
    if "sunset" in ev and ev["sunset"] > now:
        parts.append(f"Sunset is at {_spoken_time(ev['sunset'])}.")
    if v["dark"]:
        a, b = v["dark"][0]
        parts.append(("It's astronomically dark until " if a <= now < b else
                      "Astronomical darkness runs from " + _spoken_time(a) + " to ") +
                     (_spoken_time(b) + "." if a <= now < b else _spoken_time(b) + "."))
    elif v["sun_min_alt"] > -18:
        parts.append("It doesn't get astronomically dark tonight.")
    lit = round(v["moon_illum"] * 100)
    moon = f"The Moon is {lit} percent lit"
    rs = [e for e in v["events"] if e["key"] in ("moonrise", "moonset") and e["t"] > now]
    if rs:
        moon += ", " + " and ".join(("rises at " if e["key"] == "moonrise" else "sets at ") + _spoken_time(e["t"]) for e in rs[:2])
    parts.append(moon + ".")
    ml = [iv for iv in v["dark_moonless"] if iv[1] > now]
    if ml:
        a, b = ml[0]
        parts.append(("Dark with no Moon until " + _spoken_time(b) + ".") if a <= now else
                     f"Dark with no Moon from {_spoken_time(a)} to {_spoken_time(b)}.")
    elif v["dark"]:
        parts.append("The Moon is up for all of the dark hours.")
    if "sunrise" in ev:
        parts.append(f"Sunrise is at {_spoken_time(ev['sunrise'])}.")
    return " ".join(parts)

def sky_state():
    """Where the Sun and Moon are now and tonight's events, or None without a location."""
    try:
        v = view_tonight()
    except Exception:
        return None
    return None if v.get("ok") is False else v

def clear_sky_reference():
    """Typical clear, Moon-free sky here: the 75th percentile of recent nights' Moon-down medians
    (cloudy nights read brighter, so the darker end is the clear ones). From the Trends cache only."""
    vals = [h[1].get("sqm_moonless_median") for _, h in sorted(trend_cache.items())[-45:]
            if isinstance(h, list) and len(h) == 2 and isinstance(h[1], dict)]
    vals = sorted(v for v in vals if isinstance(v, (int, float)))
    if len(vals) < 4:
        return None
    return vals[min(len(vals) - 1, int(round(0.75 * (len(vals) - 1))))]

def _ago(h):
    n = math.floor(h + 0.5)                       # same rounding as the web page
    return ("within the last hour" if h < 1 else "about an hour ago" if n == 1
            else f"about {n} hours ago")

def wet_state():
    """('falling', phrase) while it rains or snows nearby, ('recent', phrase) when it rained in the
    last 6 hours, else (None, None). From Open-Meteo; (None, None) when that's off or out of date."""
    w = WX.view()
    if not w.get("known"):
        return None, None
    if w["snowing"]:
        return "falling", f"Open-Meteo reports {w['description']} nearby"
    if w["raining"]:
        return "falling", f"Open-Meteo reports {w['description']} nearby"
    if w["hours_since_rain"] is not None:
        return "recent", f"It rained {_ago(w['hours_since_rain'])}"
    return None, None

def fog_reported():
    w = WX.view()
    return bool(w.get("known") and w.get("fog"))

def say_sky():
    t, q, now = view_tsl(), view_sqm(), wallclock()
    st = sky_state()
    ph = (st or {}).get("now", {}).get("phase")
    ev = {e["key"]: e["t"] for e in (st or {}).get("events", []) if e["t"] > now}
    dark = [iv for iv in (st or {}).get("dark", []) if iv[1] > now]
    nxt_dark = f" Astronomical darkness starts at {_spoken_time(dark[0][0])}." if dark and dark[0][0] > now else ""
    # daylight: the number means nothing for stars, so don't pretend it does
    if (t.get("available") and t.get("saturated")) or ph == "day":
        out = "It's daytime, so there's no sky reading to give yet."
        if "sunset" in ev:
            out += f" Sunset is at {_spoken_time(ev['sunset'])}."
        return out + nxt_dark
    if not q.get("available") or q.get("stale"):
        return "The sky sensor has no recent reading."
    if q["mpsas"] is None:
        return "The sky is darker than the sensor's dark floor, so there's no reliable reading."
    m = q["mpsas"]
    if ph in ("civil", "nautical", "astronomical"):
        evening = bool(dark) and dark[0][0] > now
        name = {"civil": "civil", "nautical": "nautical", "astronomical": "astronomical"}[ph]
        out = (f"It's {name} twilight, so the sky is still {'darkening' if evening else 'getting lighter'}: "
               f"it reads {m:.1f} magnitudes per square arcsecond right now.")
        out += nxt_dark if evening else (f" Sunrise is at {_spoken_time(ev['sunrise'])}." if "sunrise" in ev else "")
        return out
    out = (f"The sky is {m:.2f} magnitudes per square arcsecond, about Bortle {q['bortle']}. "
           f"You should see stars down to about magnitude {q['nelm']:.1f}.")
    pt = q.get("pointing")
    if pt and pt["moving"]:
        out += " The telescope is moving, so that reading mixes different parts of the sky."
    elif pt and not pt["zenith"]:
        out += (f" The meter is aimed {pt['alt_deg']:.0f} degrees above the horizon, not straight up, "
                "so that's not a zenith reading; lower sky reads brighter.")
    cv = view_cloud()
    n = (st or {}).get("now", {})
    lit = round(100 * (st or {}).get("moon_illum", 0))
    if n.get("moon_up") and lit >= 5:
        out += f" The Moon is up and {lit} percent lit, which brightens the sky."
        if "moonset" in ev and dark and ev["moonset"] < dark[0][1]:
            out += f" It sets at {_spoken_time(ev['moonset'])}."
    else:
        ref = clear_sky_reference()
        if cv.get("ok"):
            pass                                     # the cloud sensor says it below
        elif ref is not None and m < ref - 0.7:
            out += (f" That's {ref - m:.1f} brighter than your usual clear, Moon-free sky of {ref:.1f}, "
                    "so it's probably cloudy or hazy.")
        if "moonrise" in ev and dark and ev["moonrise"] < dark[0][1] and lit >= 5:
            out += f" The Moon rises at {_spoken_time(ev['moonrise'])}."
    recent = [to_mpsas(rn) for t0, rn in chart_hist if now - 1800 < t0]
    recent = [v for v in recent if v is not None]
    if len(recent) >= 10 and statistics.pstdev(recent) > 0.15:
        out += " Readings have been jumping around for the last half hour, which usually means passing cloud."
    else:
        old = [rn for t0, rn in chart_hist if now - 2100 < t0 < now - 1500]
        if old:
            d = m - to_mpsas(statistics.median(old))
            if abs(d) >= 0.1:
                out += f" That's {abs(d):.1f} {'darker' if d > 0 else 'brighter'} than half an hour ago."
    if cv.get("ok"):
        out += f" The cloud sensor says the sky is {cv['words']}."
        if cv.get("variable"):
            out += " Its reading is changing a lot, so cloud is passing."
    e = view_env()
    wet, phrase = wet_state()
    humid = e.get("ok") and not e.get("stale") and (e.get("dew_risk") or (e.get("rh") or 0) >= 97)
    if wet == "falling":
        out += f" {phrase}, so the window is wet and the reading isn't reliable."
    elif wet == "recent" and humid:
        out += f" {phrase} and the air is still damp, so the window may be wet, which would make the sky read brighter."
    elif fog_reported():
        out += " Fog is reported nearby, which makes the sky read brighter."
    elif e.get("ok") and not e.get("stale"):
        if e.get("rh") is not None and e["rh"] >= 97:
            out += " Humidity is near 100 percent, so there may be fog or dew on the window."
        elif e.get("dew_risk"):
            out += " Dew may be forming on the window, which would make the sky read brighter."
    w = WX.view()
    if w.get("known") and w.get("jet_seeing") == "poor":
        out += f" The jet stream overhead is strong, about {w['jet_kn']} knots, so expect poor seeing."
    a = w.get("air") or {}
    if a.get("known") and a.get("aod") is not None and a["aod"] >= 0.2:
        out += (f" Aerosol optical depth is {a['aod']:.2f}, so haze or smoke is dimming the sky"
                f"{' a lot' if a['aod'] >= 0.4 else ''}.")
    if not q.get("calibrated"):
        out += " The meter isn't calibrated yet."
    return out

def say_weather(metric=False, wet_said=False):
    e = view_env()
    if not e.get("available") or not e.get("ok") or e.get("stale"):
        return "The temperature sensor has no recent reading."
    t, td = (e["temp_c"], e["dewpoint_c"]) if metric else (e["temp_f"], e["dewpoint_f"])
    unit = lambda v: ("degree" if round(v) in (1, -1) else "degrees") + (" Celsius" if metric else "")
    out = f"It's {t:.0f} {unit(t)} with {e['rh']:.0f} percent humidity."
    wet, phrase = wet_state()
    if wet_said:                      # the sky sentence already said it's raining
        wet = "said"
    if td is not None:
        out += f" The dew point is {td:.0f} {unit(td)}."
    m = None if td is None else (e["dew_margin_c"] if metric else e["dew_margin_c"] * 9 / 5)
    if wet == "falling":
        out += f" {phrase}, so expect wet optics" + (", and that's why the humidity is high." if e["rh"] >= 85 else ".")
    elif wet == "recent":
        out += f" {phrase}, so things are still wet from the rain."
        if e["dew_risk"]:
            out += f" With the temperature only {m:.1f} degrees above the dew point, they won't dry out soon."
    elif wet != "said" and td is not None and e["dew_risk"]:
        out += f" Dew is likely: the temperature is only {m:.1f} degrees above the dew point."
    if fog_reported() and wet != "said":
        out += " Fog is reported nearby."
    w = WX.view()
    a = w.get("air") or {}
    if a.get("known") and a.get("us_aqi") is not None and a["us_aqi"] > 100:
        out += f" Air quality is {a['aqi_rating']}, with an AQI of {round(a['us_aqi'])}."
    if w.get("known") and w.get("wind_kmh") is not None:
        k = w["wind_kmh"]
        conv = (lambda v: v) if metric else (lambda v: v / 1.609344)
        u = "kilometers per hour" if metric else "miles per hour"
        if round(conv(k)) < 2:
            out += " The air is calm."
        else:
            name = {"N": "north", "E": "east", "S": "south", "W": "west"}
            frm = "".join(name[c] for c in w["wind_from"]) if w.get("wind_from") else None
            frm = frm and frm.replace("northnorth", "north-north").replace("southsouth", "south-south") \
                .replace("easteast", "east-east").replace("westwest", "west-west")
            out += f" Wind is {conv(k):.0f} {u}" + (f" from the {frm}" if frm else "")
            g = w.get("wind_gust_kmh")
            out += f", gusting to {conv(g):.0f}." if g is not None and conv(g) >= conv(k) + 5 else "."
    b = view_baro()
    if b.get("ok") and b.get("station_hpa") is not None:
        if b.get("sea_level_hpa") is not None:
            pv = f"{b['sea_level_hpa']:.0f} hectopascals" if metric else f"{b['sea_level_inhg']:.2f} inches"
            out += f" The barometer reads {pv}"
        else:
            pv = f"{b['station_hpa']:.0f} hectopascals" if metric else f"{b['station_inhg']:.2f} inches"
            out += f" The station pressure is {pv}"
        out += f" and {b['tendency']}." if b.get("tendency") else "."
    return out

def say_dew(metric=False):
    e = view_env()
    if not e.get("available") or not e.get("ok") or e.get("stale") or e.get("dewpoint_c") is None:
        return "The humidity sensor has no recent reading."
    t, td = (e["temp_c"], e["dewpoint_c"]) if metric else (e["temp_f"], e["dewpoint_f"])
    t, td = round(t), round(td)
    gap = t - td                      # from the rounded numbers, so what Siri says adds up
    deg = lambda v: "degree" if v in (1, -1) else "degrees"
    out = (f"Humidity is {e['rh']:.0f} percent. The dew point is {td} {deg(td)}, "
           f"{gap} {deg(gap)} below the air temperature of {t}.")
    wet, phrase = wet_state()
    if wet == "falling":
        out += (f" {phrase}, so the optics will be wet from the {'snow' if 'snow' in phrase else 'rain'}"
                " whatever the dew point says.")
    elif wet == "recent":
        out += f" {phrase}, " + ("and with the dew point that close, wet surfaces won't dry out soon."
                                 if e["dew_risk"] else "so surfaces may still be wet.")
    elif e["dew_risk"]:
        out += " That's close: expect dew on the optics."
    elif e["dew_margin_c"] < 5:
        out += " Keep an eye on it."
    return out

def say_gps(metric=False):
    g = gps.view()
    if g.get("fix") and g.get("latitude") is not None:
        alt = g.get("altitude_m")
        alt_s = "" if alt is None else (f", altitude {alt:.0f} meters" if metric else f", altitude {alt * 3.28084:.0f} feet")
        return (f"GPS has a {g.get('fix_type', '')} fix with {g.get('satellites_used') or 0} satellites, at "
                f"{_deg(g['latitude'], 'north', 'south')}, {_deg(g['longitude'], 'east', 'west')}{alt_s}.")
    out = "GPS has no fix"
    if g.get("satellites_in_view"):
        out += f"; {g['satellites_in_view']} satellites are in view"
    out += "."
    s = current_site()
    if s and s[2] == "zip":
        m = settings["manual"]
        out += f" Using {postcodes.label(m.get('country'))} {m['zip']} for the location."
    elif s and s[2] in ("manual", "last_gps"):
        out += " Using the " + ("entered coordinates" if s[2] == "manual" else "last GPS position") + " for the location."
    return out

def say_clouds(metric=False):
    v = view_cloud()
    if not v.get("available"):
        return "There's no cloud sensor fitted."
    if not v.get("ok"):
        return "The cloud sensor has no recent reading."
    t = v["sky_temp_c"] if metric else v["sky_temp_c"] * 9 / 5 + 32
    unit = "degrees Celsius" if metric else "degrees"
    out = f"The cloud sensor reads the sky at {t:.0f} {unit} after correction, so it's {v['words']}."
    since = v.get("since")
    if since and wallclock() - since >= 600:
        out += f" It has been {v['words']} since {_spoken_time(since)}."
    if v.get("variable"):
        out += " The reading is changing a lot, which usually means patches of cloud passing."
    if v.get("maybe_wet"):
        out += " The air is nearly saturated, so the sensor's lens may be wet, which reads like cloud."
    return out

def say_scope():
    v = view_motion()
    if not v.get("available"):
        return "There's no accelerometer fitted."
    if v.get("stale"):
        return "The accelerometer has no recent reading."
    st = v["state"]
    out = {"still": "The telescope is still", "slewing": "The telescope is moving",
           "vibrating": "The telescope is vibrating, probably from wind",
           "settling": f"The telescope is settling after a {(v.get('settling') or {}).get('cause', 'slew')}"}.get(st, "The telescope")
    if v["aimed_at_zenith"]:
        out += ", pointing straight up."
    else:
        out += f", pointing {v['alt_deg']:.0f} degrees above the horizon"
        if v.get("az_deg") is not None:
            out += f" at azimuth {v['az_deg']:.0f}."
        elif v.get("az_magnetic_deg") is not None:
            out += f" at a magnetic azimuth of about {v['az_magnetic_deg']:.0f}."
        else:
            out += "."
    if v.get("tracking"):
        out += " It's tracking."
    last = next((e for e in v.get("events", []) if e["kind"] == "slew" and e.get("settled")), None)
    if last and last.get("settle_s") is not None:
        out += f" The last slew settled in {last['settle_s']:.0f} seconds."
    n = v.get("bumps_1h") or 0
    if n:
        out += f" It was bumped {n} time{'s' if n != 1 else ''} in the last hour."
    return out

def say_time():
    c = CLOCK.status()
    if c["source"] == "system":
        return "The clock hasn't been checked yet: there's no GPS time and no network time."
    if c["corrected"]:
        return f"The board's clock was off by {abs(c['applied_offset_s']):.0f} seconds, so times are corrected from {c['source']}."
    return f"The clock is correct, checked against {c['source']}."

def say(what, metric=False):
    parts = {"sky": say_sky, "weather": lambda: say_weather(metric), "dew": lambda: say_dew(metric),
             "humidity": lambda: say_dew(metric), "gps": lambda: say_gps(metric), "time": say_time,
             "tonight": say_tonight, "clouds": lambda: say_clouds(metric), "cloud": lambda: say_clouds(metric),
             "scope": say_scope, "telescope": say_scope}
    if what in parts:
        return parts[what]()
    sky = say_sky()
    said = any(w in sky for w in ("Open-Meteo reports", "It rained", "Fog is reported", "Dew may be forming",
                                  "Humidity is near 100"))
    return " ".join((sky, say_weather(metric, wet_said=said), say_gps(metric)))

def view_history(hours):
    since = wallclock() - hours * 3600
    rows = list(chart_hist)
    if acc.get("m") is not None and acc["n"]:
        rows.append((acc["m"] * 60 + 30, acc["rn"] / acc["n"]))   # the minute in progress
    temps = {round(t / 60): tc for t, tc, _ in env_hist}
    pts = [{"t": round(t), "mpsas": r(to_mpsas(rn, temps.get(round(t / 60))), 3)} for t, rn in rows if t >= since]
    erows = list(env_hist)
    if acc.get("m") is not None and acc["ne"]:
        erows.append((acc["m"] * 60 + 30, acc["tc"] / acc["ne"], acc["rh"] / acc["ne"]))
    envp = [{"t": round(t), "temp_c": round(tc, 2), "rh": round(h, 1)} for t, tc, h in erows if t >= since]
    prows = list(baro_hist)
    if acc.get("m") is not None and acc.get("np"):
        prows.append((acc["m"] * 60 + 30, acc["pp"] / acc["np"]))
    alt = settings.get("altitude_m")
    temps.update({round(t / 60): tc for t, tc, _ in erows[-1:]})
    pres = [{"t": round(t), "hpa": round(p, 2),
             "slp": r(sea_level_hpa(p, temps.get(round(t / 60)), alt), 2)} for t, p in prows if t >= since]
    return {"hours": hours, "sqm": pts, "environment": envp, "pressure": pres,
            "cloud": CLOUD.history(since)}


# ---------------------------------------------------------------- trends (from the nightly files)
TREND_CACHE = os.path.join(LOG_DIR, ".trends_cache.json")
TREND_VERSION = 5                    # bump when the summary gains fields, so old cache entries are redone
trend_lock = threading.Lock()        # file reading happens outside the main lock
try:
    with open(TREND_CACHE) as f:
        trend_cache = json.load(f)   # file name -> [key, summary], so a restart doesn't re-read a year of logs
except (OSError, ValueError):
    trend_cache = {}

def trend_inputs():
    with lock:
        model = dark_model()
        mp = model[1]
        c = (cal["zero_point"], round(current_offset(), 4), model[0],
             round(mp.get("a", 0), 6), round(mp.get("b", 0), 6), float(f"{mp['mean']:.6g}"),
             mp.get("t_min"), mp.get("t_max"))
        s = current_site()
        site = (s[0], s[1]) if s else (None, None)
    zp, off = c[0], c[1]
    def conv(rn, temp_c=None):
        v = rn - dark_at(temp_c, model)
        return zp - 2.5 * math.log10(v) + off if v > 0 else None
    return c, conv, site

def view_trends(nights):
    c, conv, site = trend_inputs()
    files = sorted((n for n in os.listdir(LOG_DIR) if NIGHT_RE.match(n)), reverse=True)
    if nights > 0:
        files = files[:nights]
    out, changed = [], False
    with trend_lock:
        for name in files:
            path = os.path.join(LOG_DIR, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            key = json.loads(json.dumps([st.st_size, st.st_mtime, c, site, TREND_VERSION,
                                         "de421" if trends._sky["ok"] else "formulas"]))
            hit = trend_cache.get(name)
            if not hit or hit[0] != key:
                try:
                    hit = [key, trends.summarize(NIGHT_RE.match(name).group(1), path, conv, site)]
                except Exception:                    # one bad file shouldn't hide the rest
                    traceback.print_exc()
                    continue
                trend_cache[name] = hit
                changed = True
            out.append(hit[1])
        for gone in set(trend_cache) - set(os.listdir(LOG_DIR)):
            trend_cache.pop(gone, None)
            changed = True
        if changed:
            try:
                with open(TREND_CACHE + ".tmp", "w") as f:
                    json.dump(trend_cache, f)
                os.replace(TREND_CACHE + ".tmp", TREND_CACHE)
            except OSError:
                pass
    out.sort(key=lambda x: x["night"])
    alt = settings.get("altitude_m")              # sea-level pressure with today's GPS altitude
    out = [dict(n, **{k.replace("p_", "slp_"): r(sea_level_hpa(n[k], n.get("temp_mean_c"), alt), 2)
                      for k in ("p_min_hpa", "p_max_hpa", "p_mean_hpa") if n.get(k) is not None})
           for n in out]
    return {"nights": out, "calibration": {"zero_point": c[0], "offset": c[1], "dark_model": c[2]},
            "dark_sun_alt": trends.DARK_SUN_ALT, "ephemeris": trends.backend()}

def view_night(date):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or ""):
        raise ValueError("date must be YYYY-MM-DD")
    path = os.path.join(LOG_DIR, f"sqm_{date}.csv")
    if not os.path.exists(path):
        raise KeyError(f"no log for the night of {date}")
    _, conv, site = trend_inputs()
    d = trends.series(path, conv, site)
    d["night"] = date
    d["sky"] = night_sky(date, d.get("site"))
    return d

def night_sky(date, site):
    """Sun and Moon altitude every 10 minutes over the whole night (local noon to noon), for the
    Sun and Moon card: the full curves, including hours that weren't logged or are still to come."""
    s = site if site and site[0] is not None else (current_site() or None)
    if not s:
        return None
    lat, lon = s[0], s[1]
    y, m, dd = (int(x) for x in date.split("-"))
    t0 = datetime(y, m, dd, 12, tzinfo=timezone.utc).timestamp() - lon / 15.0 * 3600
    try:
        t, sa, ma = trends._alts_grid(t0, t0 + 86400, lat, lon, step=600.0)
    except Exception as e:                       # never break the night view over an ephemeris error
        print(f"sqm-meter: Sun/Moon curve for {date} failed: {e}", flush=True)
        return None
    return {"start": round(t0), "end": round(t0 + 86400), "step": 600, "t0": round(float(t[0])),
            "sun": [round(float(v), 1) for v in sa], "moon": [round(float(v), 1) for v in ma]}


# ---------------------------------------------------------------- calibration actions (lock held)
def window(minutes):
    since = wallclock() - minutes * 60
    return [x for x in sqm_hist if x[0] >= since]

def act_reference(body):
    ref = float(body["reference"])
    minutes = float(body.get("minutes", 10))
    if not 10.0 <= ref <= 23.0:
        raise ValueError("reference should be a mag/arcsec^2 value between 10 and 23")
    rows = window(minutes)
    uncal = [u for u in (uncal_mpsas(x[1]) for x in rows) if u is not None]
    if len(uncal) < 3:
        raise ValueError(f"need at least 3 SQM readings in the last {minutes:g} min, have {len(uncal)}")
    mean = statistics.fmean(uncal)
    std = statistics.stdev(uncal)
    e = env if env.get("ok") else {}
    sess = {"id": uuid.uuid4().hex[:8], "utc": utc(), "reference": round(ref, 3),
            "measured_uncal": round(mean, 3), "std": round(std, 3), "n": len(uncal),
            "minutes": minutes, "offset": round(ref - mean, 3),
            "temp_c": r(e.get("temp_c"), 1), "note": str(body.get("note", ""))[:80]}
    cal["sessions"].append(sess)
    cal["mode"] = "sessions"
    save_cal()
    return {"session": sess, "calibration": cal_summary(),
            "warning": "readings are noisy (std > 0.1); check for clouds or moon" if std > 0.1 else None}

def act_offset(body):
    cal["manual_offset"] = float(body["offset"])
    cal["mode"] = "manual"
    save_cal()
    return cal_summary()

GAIN_NAME = {0: "low", 1: "medium", 2: "high", 3: "maximum"}
DARK_ENOUGH_N, DARK_ENOUGH_SEM = 5, 10.0     # enough: >= 5 readings (~1 min each) and the mean known to +-10 %

def dark_stats(minutes):
    """What the last few minutes look like for a dark frame (lock held)."""
    rows = window(minutes)
    mx = [x for x in rows if x[4] == 3]
    gains = sorted({x[4] for x in rows})
    last = sqm_hist[-1][0] if sqm_hist else None
    rn = statistics.fmean(x[1] for x in mx) if mx else None
    sem = (statistics.stdev(x[1] for x in mx) / math.sqrt(len(mx)) / rn * 100
           if len(mx) >= 2 and rn and rn > 0 else None)
    return {"minutes": minutes, "readings": len(rows), "max_gain_readings": len(mx),
            "sem_pct": r(sem, 1), "need": DARK_ENOUGH_N,
            "enough": len(mx) >= DARK_ENOUGH_N and sem is not None and sem <= DARK_ENOUGH_SEM
                      and len(mx) == len(rows)
                      and cal["zero_point"] - 2.5 * math.log10(rn) >= 22.0,     # really dark
            "gains": [GAIN_NAME.get(g, str(g)) for g in gains],
            "last_reading_age_s": round(wallclock() - last) if last else None,
            "mean_uncal_mpsas": r(cal["zero_point"] - 2.5 * math.log10(rn), 2) if rn and rn > 0 else None,
            "ok": len(mx) >= 3}

def dark_problem(st):
    if st["readings"] == 0:
        age = st["last_reading_age_s"]
        return (("no readings arrived from the TSL2591 in that time "
                 f"(the last one was {age} s ago)") if age is not None else
                "no readings have arrived from the TSL2591 since the app started") + \
               ": check the TSL2591 card on this page"
    if st["max_gain_readings"] < st["readings"]:
        return (f"the sensor was at {', '.join(st['gains'])} gain, so light is reaching it: "
                "cap the tube completely (foil over the end works) and wait a minute")
    return f"only {st['max_gain_readings']} dark readings so far; keep it capped a little longer"

def act_dark(body):
    minutes = float(body.get("minutes", 5))
    st = dark_stats(minutes)
    rows = [x for x in window(minutes) if x[4] == 3]      # MAX gain only
    if len(rows) < 3:
        raise ValueError(f"need at least 3 dark readings at maximum gain in the last {minutes:g} min: {dark_problem(st)}")
    dark = statistics.fmean(x[1] for x in rows)
    if dark > 0 and cal["zero_point"] - 2.5 * math.log10(dark) < 22.0 and not body.get("force"):
        raise ValueError(f"still too bright for a dark level: it read {cal['zero_point'] - 2.5 * math.log10(dark):.1f} "
                         "mag/arcsec² and a capped sensor reads darker than 22, so light is getting in. "
                         "Cap the tube completely (foil over the end works) and measure again")
    since = wallclock() - minutes * 60
    temps = [tc for t, tc, _ in env_hist if t >= since]
    if acc.get("ne"):
        temps.append(acc["tc"] / acc["ne"])
    temp = statistics.fmean(temps) if temps else env_temp()
    entry = {"id": uuid.uuid4().hex[:8], "utc": utc(), "temp_c": r(temp, 2), "dark_norm": round(dark, 9),
             "n": len(rows), "sem_pct": st.get("sem_pct")}
    darks = [d for d in cal.get("darks", []) if d.get("id") != "legacy" or temp is None]
    if temp is not None:                       # a fresh dark at about the same temperature replaces the old one
        darks = [d for d in darks if d.get("temp_c") is None or abs(d["temp_c"] - temp) > DARK_REPLACE_C]
    darks.append(entry)
    cal["darks"] = darks[-DARK_MAX_KEEP:]
    cal["dark_norm"] = round(dark, 9)          # the latest, for older tools that read it
    cal["dark_utc"] = entry["utc"]
    save_cal()
    return cal_summary()

def act_dark_clear(_):
    cal["dark_norm"], cal["dark_utc"], cal["darks"] = 0.0, None, []
    save_cal()
    return cal_summary()

def act_dark_delete(body):
    did = str(body["id"])
    before = len(cal.get("darks", []))
    cal["darks"] = [d for d in cal.get("darks", []) if d.get("id") != did]
    if len(cal["darks"]) == before:
        raise KeyError("no such dark level")
    last = cal["darks"][-1] if cal["darks"] else None
    cal["dark_norm"], cal["dark_utc"] = (last["dark_norm"], last["utc"]) if last else (0.0, None)
    save_cal()
    return cal_summary()

def act_delete(body):
    sid = str(body["id"])
    before = len(cal["sessions"])
    cal["sessions"] = [s for s in cal["sessions"] if s["id"] != sid]
    if len(cal["sessions"]) == before:
        raise KeyError("no such session")
    save_cal()
    return cal_summary()

def act_reset(_):
    cal.clear()
    cal.update(json.loads(json.dumps(DEFAULT_CAL)))
    save_cal()
    return cal_summary()

def act_units(body):
    u = str(body.get("unit", "")).upper()
    if u not in ("F", "C"):
        raise ValueError("unit must be F or C")
    settings["temp_unit"] = u
    save_settings()
    return {"temp_unit": u}

UI_FADES = (0, 900, 3600, 10800)

def act_ui(body):
    """The page's display choices, kept on the board so every device shows the same: theme,
    which cards are folded, the GPS-position fade, and the 3D view's pier side."""
    u = dict(settings.get("ui") or {})
    if "theme" in body:
        if body["theme"] not in ("dark", "light", "night"):
            raise ValueError("theme must be dark, light or night")
        u["theme"] = body["theme"]
    if "folds" in body:
        if not isinstance(body["folds"], dict):
            raise ValueError("folds must be {card: true/false}")
        f = dict(u.get("folds") or {})
        for k, v in body["folds"].items():
            if re.fullmatch(r"[a-z0-9_-]{1,24}", str(k)) and isinstance(v, bool):
                f[str(k)] = v
        u["folds"] = dict(list(f.items())[:24])
    if "pos_fade" in body:
        try:
            v = int(body["pos_fade"])
        except (TypeError, ValueError):
            v = None
        if v not in UI_FADES:
            raise ValueError("pos_fade must be 0, 900, 3600 or 10800")
        u["pos_fade"] = v
    if "flip" in body:
        u["flip"] = bool(body["flip"])
    settings["ui"] = u
    save_settings()
    return {"ui": u}

def act_mode(body):
    m = str(body.get("mode", "")).lower()
    if m not in ("station", "telescope"):
        raise ValueError("mode must be station or telescope")
    settings["mode"] = m
    save_settings()
    return {"mode": m}

SCOPE3D_LIMITS = {"ota_len_mm": (150, 2500), "ota_d_mm": (40, 500), "rings_mm": (0, 300), "saddle_mm": (40, 600),
                  "head_mm": (60, 400), "cw_mm": (0, 1000), "stand_mm": (300, 2000)}

def act_scope_model(body):
    """The 3D view's mount and telescope (sizes in mm), shared by every device."""
    m = dict(settings.get("scope3d") or {})
    if "mount" in body:
        if body["mount"] not in ("eq", "altaz"):
            raise ValueError("mount must be eq or altaz")
        m["mount"] = body["mount"]
    if "style" in body:
        if body["style"] not in ("classic", "ap", "harmonic"):
            raise ValueError("style must be classic, ap or harmonic")
        m["style"] = body["style"]
    if "stand" in body:
        if body["stand"] not in ("tripod", "pier"):
            raise ValueError("stand must be tripod or pier")
        m["stand"] = body["stand"]
    for k in ("preset", "mount_preset"):
        if k in body:
            m[k] = re.sub(r"[^a-z0-9_-]", "", str(body[k]).lower())[:24]
    for k, (lo, hi) in SCOPE3D_LIMITS.items():
        if k in body:
            try:
                v = float(body[k])
            except (TypeError, ValueError):
                raise ValueError(f"{k} must be a number of millimetres")
            if not (math.isfinite(v) and lo <= v <= hi):
                raise ValueError(f"{k} must be from {lo} to {hi} mm")
            m[k] = round(v)
    settings["scope3d"] = m
    save_settings()
    return {"model": m}

def act_logs_delete(body):
    names = body.get("names")
    if not isinstance(names, list) or not names:
        raise ValueError("give a list of file names")
    deleted, missing = delete_logs(names)
    return {"deleted": deleted, "missing": missing}

def act_logs_older(body):
    date = str(body.get("date", ""))
    try:
        names = older_than(date)
    except ValueError:
        raise ValueError("date must be YYYY-MM-DD")
    if body.get("dry_run", True):
        return {"matched": names, "deleted": []}
    deleted, _ = delete_logs(names)
    return {"matched": names, "deleted": deleted}

def act_logs_retention(body):
    days = int(body.get("days", 0))
    if days < 0:
        raise ValueError("days must be 0 (keep forever) or more")
    settings["retention_days"] = days
    save_settings()
    apply_retention()
    return {"retention_days": days}

def act_weather(body):
    settings["weather_lookup"] = bool(body.get("enabled", True))
    save_settings()
    WX.refresh()
    return {"weather": WX.view()}

def act_zip(body):
    m = postcodes.lookup(body.get("country") or "US", body.get("zip", ""))   # network: outside the main lock
    with lock:
        settings["manual"] = m
        save_settings()
    WX.refresh()
    zip_tz_lookup()
    return site_view()

def act_manual(body):
    lat, lon = float(body["lat"]), float(body["lon"])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("latitude must be -90..90 and longitude -180..180")
    with lock:
        c = str(body.get("country") or "US").upper()
        c = c if c in postcodes.COUNTRIES else None
        z = postcodes.normalize(c, body.get("zip")) if c and body.get("zip") else ""
        settings["manual"] = {"zip": z if re.fullmatch(r"[A-Z0-9][A-Z0-9 -]{1,9}", z) else None,
                              "country": c,
                              "place": str(body.get("place") or "")[:60] or None,
                              "lat": round(lat, 5), "lon": round(lon, 5)}
        save_settings()
    WX.refresh()
    zip_tz_lookup()
    return site_view()

def act_location_clear(_):
    with lock:
        settings["manual"] = None
        save_settings()
    return site_view()

def act_ntp(body):
    if "server" in body:
        srv = str(body["server"]).strip()
        if srv and not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", srv):
            raise ValueError("NTP server should be a host name like pool.ntp.org (blank turns NTP off)")
        with lock:
            settings["ntp_server"] = srv
            save_settings()
    CLOCK.check_ntp()                              # network: outside the main lock
    return CLOCK.status()

def act_cloud(body):
    c = dict(settings.get("cloud") or {})
    try:
        for k in ("clear", "cloudy", "k1", "k2", "k3", "k4", "k5", "k6", "k7"):
            if k in body and body[k] not in (None, ""):
                c[k] = round(float(body[k]), 3)
    except (TypeError, ValueError):
        raise ValueError("the limits and factors must be numbers")
    if body.get("defaults"):
        c = {}
    full = {**cloud.DEFAULTS, **c}
    if not -60 <= full["clear"] < full["cloudy"] <= 40:
        raise ValueError("the clear limit must be below the overcast limit (both between -60 and 40 °C)")
    settings["cloud"] = c
    save_settings()
    CLOUD.reclassify(full, wallclock())
    return view_cloud()

def act_motion_zenith(_):
    v = MOTION.cur
    if not v or wallclock() - v["t"] > 10:
        raise ValueError("no accelerometer reading yet")
    if MOTION.state not in ("still", "vibrating"):
        raise ValueError("wait until the telescope is still, then try again")
    m = motion_keep_undo()
    m["axis"] = [round(x, 5) for x in v["u"]]
    m.pop("az_offset", None)                         # an azimuth alignment was for the old axis
    motion_save(m)
    return {"axis": m["axis"]}

def motion_keep_undo():
    """settings["motion"], copied, with the axis and alignment saved for Undo."""
    m = dict(settings.get("motion") or {})
    m["undo"] = {"axis": m.get("axis"), "az_offset": m.get("az_offset")}
    return m

def motion_save(m):
    settings["motion"] = m
    save_settings()
    MOTION.recalibrated(motion_cfg())

def act_motion_zenith_reset(_):
    m = motion_keep_undo()
    m.pop("axis", None); m.pop("az_offset", None)
    motion_save(m)
    return {"axis": [0, 0, 1]}

def act_motion_correct(body):
    if body.get("undo"):
        m = dict(settings.get("motion") or {})
        u = m.pop("undo", None)
        if not u:
            raise ValueError("nothing to undo")
        for k in ("axis", "az_offset"):
            if u.get(k) is None:
                m.pop(k, None)
            else:
                m[k] = u[k]
        motion_save(m)
        return {"axis": m.get("axis"), "az_offset": m.get("az_offset")}
    vals = {}
    for k, lo, hi in (("alt", -30.0, 90.0), ("az", -360.0, 720.0)):
        if body.get(k) is not None:
            try:
                vals[k] = float(body[k])
            except (TypeError, ValueError):
                raise ValueError(f"{k} must be a number of degrees")
            if not (math.isfinite(vals[k]) and lo <= vals[k] <= hi):
                raise ValueError(f"{k} is out of range")
    if not vals:
        raise ValueError("give the altitude, the azimuth or both, in degrees")
    if MOTION.state not in ("still", "vibrating"):
        raise ValueError("wait until the telescope is still, then correct it")
    ch = MOTION.correct(motion_cfg(), vals.get("alt"), vals.get("az"))
    m = motion_keep_undo()
    m.update(ch)
    motion_save(m)
    return {**ch, "alt_deg": round(MOTION.cur["alt"], 2),
            "az_deg": round(MOTION.cur["az_true"], 1) if MOTION.cur.get("az_true") is not None else None}

def act_motion_align(body):
    m = motion_keep_undo()
    if body.get("clear"):
        m.pop("az_offset", None)
    else:
        try:
            az = float(body["az"]) % 360.0
        except (KeyError, TypeError, ValueError):
            raise ValueError("give the azimuth the telescope points at, in degrees from north through east")
        cur = MOTION.cur
        if MOTION.state not in ("still", "vibrating"):
            raise ValueError("wait until the telescope is still on the target, then align")
        if not cur or cur.get("az") is None:
            raise ValueError("the compass has no azimuth yet: move the telescope between a few targets "
                             "so it can learn, and don't align near the zenith")
        m["az_offset"] = round((az - cur["az"] + 180.0) % 360.0 - 180.0, 2)
    motion_save(m)
    return {"az_offset": m.get("az_offset")}

def act_motion_compass_reset(_):
    m = dict(settings.get("motion") or {})
    m.pop("compass", None); m.pop("az_offset", None); m.pop("undo", None)
    settings["motion"] = m
    save_settings()
    MOTION.reset_compass()
    MOTION.recalibrated(motion_cfg())
    return {"reset": True}

def act_browser_time(body):
    CLOCK.browser_sample(body["t"])
    tz, off = str(body.get("tz") or "")[:64], body.get("offset_min")
    if (tz and tz != settings.get("tz")) or (off is not None and off != settings.get("tz_offset_min")):
        if tz and re.fullmatch(r"[A-Za-z0-9_+\-/]+", tz):
            settings["tz"] = tz
        if isinstance(off, (int, float)) and -900 <= off <= 900:
            settings["tz_offset_min"] = int(off)
        save_settings()                                 # for spoken times (Siri)
    return {"source": CLOCK.source}

# ---------------------------------------------------------------- clear-sky MQTT alert
ALERT_DEFAULTS = {"enabled": False,
                  "mqtt": True, "host": "", "port": 1883, "user": "", "password": "", "tls": False,
                  "topic": "sqm/alerts/clear-sky", "format": "json",
                  "pushover": False, "po_token": "", "po_user": "", "po_priority": 0,
                  "pri_clearing": 0, "pri_clouding": 0, "po_retry": 300, "po_expire": 3600,
                  "max_cloud": 20, "min_hours": 2.0, "after": "15:00",
                  "sensor": False, "sensor_last_t": None,         # cloud-sensor "clearing" / "clouding over" messages
                  "sent_night": None, "sent_t": None, "last_error": None, "last_ok_t": None,
                  "checked_night": None, "checked_t": None, "checked_result": None}
alert_lock = threading.Lock()

def alert_cfg():
    return {**ALERT_DEFAULTS, **(settings.get("alert") or {})}

def site_tz():
    """The time zone for alert times: the ZIP / postcode's, else the browser's, else UTC."""
    m = settings.get("manual") or {}
    if m.get("tz"):
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(m["tz"])
        except Exception:
            pass
    return local_tz() or timezone.utc

def _clock(t):
    return datetime.fromtimestamp(t, site_tz()).strftime("%I:%M %p").lstrip("0")

sky_cache = {}

def sky_estimate(now):
    """Bortle estimate from last night's clear dark hours, Moon-corrected; falls back to the last
    good one saved (a cloudy night, or no log). None when there has never been one."""
    d = night_of(now) - timedelta(days=1)
    path = os.path.join(LOG_DIR, f"sqm_{d.isoformat()}.csv")
    try:
        st = os.stat(path)
    except OSError:
        st = None
    if st:
        clouds = WX.past_clouds()
        key = [path, st.st_size, st.st_mtime, len(clouds), round(current_offset(), 3)]
        if sky_cache.get("key") != key:
            est = None
            try:
                _, conv, site = trend_inputs()
                rows = trends.read_rows(path, conv)
                where = trends._site(rows, site)
                if where:
                    trends.annotate(rows, where)
                    midnight = datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() + 86400 \
                        - where[1] / 15.0 * 3600
                    illum, _ = trends.moon_illum(midnight)
                    est = skyest.estimate(rows, illum, clouds, trends.DARK_SUN_ALT)
            except Exception:
                traceback.print_exc()
            sky_cache.update(key=key)
            if est:
                est["night"] = d.isoformat()
                saved = settings.get("sky_estimate") or {}
                # a cloud-checked estimate always wins; an unchecked one only replaces another unchecked
                if est["clear_checked"] or not saved.get("clear_checked") or saved.get("night") == est["night"]:
                    with lock:
                        settings["sky_estimate"] = est
                        save_settings()
    return settings.get("sky_estimate")

def _night_label(night, now):
    if not night:
        return ""
    if night == (night_of(now) - timedelta(days=1)).isoformat():
        return "last night"
    try:
        return datetime.strptime(night, "%Y-%m-%d").strftime("%b %d").replace(" 0", " ")
    except ValueError:
        return night

def sky_outlook(v, tn, now):
    """Seeing, transparency and expected sky brightness for tonight's best clear window
    (or the dark that's left when nothing is clear): {seeing, sky, seeing_text, sky_text}."""
    a, b = (v["best"][0], v["best"][1]) if v.get("best") else \
        next(((max(x, now), y) for x, y in (tn.get("dark") or []) if y > now), (None, None))
    out = {"seeing": None, "sky": None, "seeing_text": None, "sky_text": None}
    if a is None:
        return out
    # seeing: 7Timer, plus the jet stream from Open-Meteo
    codes = skyest.window_codes(WX.astro_forecast(), a, b)
    jet = [kmh for t, kmh in WX.jet_hours() if a - 1800 <= t <= b + 1800]
    jet_kn = round(max(jet) / weather.KMH_PER_KN) if jet else None
    se, tr = codes["seeing"], codes["transparency"]
    out["seeing"] = {"source": "7Timer" if se else None, "seeing_code": se,
                     "seeing_arcsec": skyest.SEEING.get(se), "seeing": skyest.seeing_word(se),
                     "seeing_best_code": codes["seeing_best"], "seeing_worst_code": codes["seeing_worst"],
                     "transparency_code": tr, "transparency": skyest.transparency_word(tr),
                     "transparency_mag_per_airmass": skyest.TRANSPARENCY.get(tr),
                     "jet_max_kn": jet_kn, "jet_seeing": weather.jet_rating(jet_kn)}
    parts = []
    if se:
        lo, hi = skyest.seeing_word(codes["seeing_best"]), skyest.seeing_word(codes["seeing_worst"])
        rng = f", {lo} to {hi} through the night" if lo != hi else ""
        parts.append(f"Seeing {skyest.seeing_word(se)}, about {skyest.SEEING[se]} (7Timer{rng})")
    if jet_kn is not None:
        parts.append(("jet stream" if parts else "Jet stream") + f" up to {jet_kn} kn ({weather.jet_rating(jet_kn)})")
    if tr:
        parts.append(f"transparency {skyest.transparency_word(tr)}")
    if parts:
        out["seeing_text"] = ", ".join(parts) + "."
    # expected sky: the site's Moon-free sky with tonight's Moon added
    est = sky_estimate(now)
    site = current_site()
    if est and site:
        times = [a + i * 600 for i in range(int((b - a) // 600) + 1)]
        _, moon_alts = trends.sky_alts(times, site[0], site[1])
        illum = tn.get("moon_illum") or 0.0
        down, up = skyest.expected(est["mpsas"], moon_alts, illum)
        src = _night_label(est.get("night"), now)
        how = ("clear hours" if est.get("clear_checked") else "dark hours") + \
            (", Moon-corrected" if est.get("moon_corrected") else "")
        out["sky"] = {"bortle": est["bortle"], "bortle_words": skyest.BORTLE_WORDS.get(est["bortle"]),
                      "site_mpsas": est["mpsas"], "expected_moon_down": down, "expected_moon_up": up,
                      "from_night": est.get("night"), "clear_checked": est.get("clear_checked"),
                      "moon_corrected_minutes": est.get("moon_corrected"), "minutes": est.get("minutes")}
        if down is not None and up is not None:
            exp = f"about {down:.1f} mag/arcsec\u00b2 with the Moon down, {up:.1f} while it's up"
        elif up is not None:
            exp = f"about {up:.1f} mag/arcsec\u00b2 with the Moon up"
        else:
            exp = f"about {down:.1f} mag/arcsec\u00b2"
        out["sky_text"] = (f"Expected sky: {exp}. Bortle {est['bortle']} "
                           f"({skyest.BORTLE_WORDS.get(est['bortle'])}), from {src}'s {how}.")
    return out

def alert_verdict(now=None):
    """Tonight's clear-sky verdict from the Open-Meteo hourly cloud forecast."""
    now = now or wallclock()
    c = alert_cfg()
    if not settings.get("weather_lookup", True):
        return {"ok": False, "error": "turn on 'Check nearby weather online' (Backup location and time card)"}
    tn = view_tonight()
    if not tn.get("ok", True) and tn.get("error"):
        return {"ok": False, "error": tn["error"]}
    fc = WX.cloud_forecast()
    if not fc:
        return {"ok": False, "error": WX.cloud_status() or "no cloud forecast yet"}
    v = alerts.evaluate([(t, cl) for t, cl, *_ in fc], tn.get("dark") or [], now,
                        float(c["max_cloud"]), float(c["min_hours"]))
    v.update(ok=True, night=tn.get("night"), moon_illum=tn.get("moon_illum"),
             moonless_h=round(sum(b - a for a, b in (tn.get("dark_moonless") or []) if b > now) / 3600, 1),
             forecast=[{"t": t, "cloud": cl, "low": lo, "mid": mi, "high": hi} for t, cl, lo, mi, hi in fc
                    if any(a - 3600 <= t < b for a, b in (tn.get("dark") or []))])
    try:
        v.update(sky_outlook(v, tn, now))
    except Exception:                                  # never lose the alert over the extras
        traceback.print_exc()
    return v

def alert_text(v, test=False):
    """(title, message, link) for an alert or a test."""
    site = current_site()
    link = (f"https://www.astrospheric.com/?Latitude={site[0]:.4f}&Longitude={site[1]:.4f}&Loc=Forecast"
            if site else None)
    if test:
        title, text = "SQM meter test", "Test message from the SQM meter's clear-sky alert."
        if v:                                          # preview tonight's extras
            text += " Tonight:" if v.get("seeing_text") or v.get("sky_text") else ""
            for k in ("seeing_text", "sky_text"):
                if v.get(k):
                    text += " " + v[k]
    else:
        a, b, worst = v["best"]
        moon = v.get("moon_illum")
        text = (f"Clear sky forecast tonight: {_clock(a)} to {_clock(b)} ({v['clear_h']:.1f} h of astronomical "
                f"darkness with cloud at or below {worst:.0f}%).")
        if moon is not None:
            text += f" Moon {round(moon * 100)}% lit"
            text += f", {v['moonless_h']:.1f} h dark with the Moon down." if v.get("moonless_h") else ", up all the dark hours."
        for k in ("seeing_text", "sky_text"):
            if v.get(k):
                text += " " + v[k]
        title = "Clear sky tonight"
    return title, text, link

def alert_channels(c=None):
    c = c or alert_cfg()
    out = []
    if c["mqtt"] and c["host"]:
        out.append("mqtt")
    if c["pushover"] and c["po_token"] and c["po_user"]:
        out.append("pushover")
    return out

def alert_send(v, test=False, msg=None):
    """Send on every channel that's switched on and set up. Returns {channel: None or error}.
    msg: (title, text, kind[, priority]) for a message that isn't the forecast alert."""
    c = alert_cfg()
    if msg:
        title, text, kind = msg[:3]
        _, _, link = alert_text(None, True)
    else:
        title, text, link = alert_text(v, test)
        kind = "test" if test else "clear-sky"
    prio = msg[3] if msg and len(msg) > 3 else c["po_priority"]
    res = {}
    for ch in alert_channels(c):
        try:
            if ch == "mqtt":
                payload = (f"{title}: {text}" + (f" {link}" if link else "") if c["format"] == "text" else
                           json.dumps({"title": title, "message": text, "url": link,
                                       "url_title": "Astrospheric forecast", "source": "sqm-meter",
                                       "kind": kind, "priority": prio, "priority_name": PRIORITY_NAMES.get(prio, "normal"),
                                       "night": None if test or msg else v.get("night"),
                                       "seeing": (v or {}).get("seeing"), "sky": (v or {}).get("sky"),
                                       "cloud_sensor": cloud_brief()}))
                alerts.mqtt_publish(c["host"], c["port"], c["topic"], payload, user=c["user"] or None,
                                    password=c["password"] or None, tls=bool(c["tls"]),
                                    client_id="sqm-meter-alert")
            else:
                alerts.pushover_send(c["po_token"], c["po_user"], title, text, url=link,
                                     url_title="Astrospheric forecast", priority=prio,
                                     retry=c["po_retry"], expire=c["po_expire"])
            res[ch] = None
        except Exception as e:
            res[ch] = f"{type(e).__name__}: {e}"
    return res

PRIORITY_NAMES = {-2: "lowest", -1: "quiet", 0: "normal", 1: "high", 2: "emergency"}

def cloud_brief():
    """The cloud sensor in a few fields for MQTT, or None without one (takes the lock)."""
    with lock:
        v = view_cloud()
    if not v.get("ok"):
        return None
    return {k: v.get(k) for k in ("state", "sky_temp_c", "ir_sky_c", "cover_pct", "variable", "since")}

CLOUD_HOLD_S = 20 * 60          # the old state must have lasted this long
CLOUD_GAP_S = 30 * 60           # at most one cloud-sensor message per half hour

def cloud_alert(change):
    """The cloud sensor's state changed: if switched on, tell the alert channels when the sky
    clears after cloud, or clouds over after being clear, during astronomical darkness."""
    try:
        t, old, new, old_since = change
        c = alert_cfg()
        if not c["enabled"] or not c.get("sensor") or not alert_channels(c) or not old:
            return
        clearing = new == "clear"
        if not clearing and old != "clear":           # cloudy <-> overcast: not worth a message
            return
        held = t - old_since if old_since else 0
        now = wallclock()
        if held < CLOUD_HOLD_S or (c.get("sensor_last_t") and now - c["sensor_last_t"] < CLOUD_GAP_S):
            return
        tn = view_tonight()
        if not any(a <= now < b for a, b in (tn.get("dark") or [])):
            return
        with lock:
            v = view_cloud()
            q = view_sqm()
        unit = settings.get("temp_unit", "F")
        tv = v.get("sky_temp_c")
        ts = "" if tv is None else (f" ({tv:.0f} °C corrected sky)" if unit == "C" else f" ({tv * 9 / 5 + 32:.0f} °F corrected sky)")
        dur = f"{held / 3600:.1f} h" if held >= 5400 else f"{held / 60:.0f} min"
        if clearing:
            title = "Sky clearing"
            text = f"The cloud sensor sees a clear sky{ts} after {dur} of cloud."
            if q.get("available") and not q.get("stale") and q.get("mpsas") is not None:
                text += f" Sky brightness {q['mpsas']:.2f} mag/arcsec²."
        else:
            title = "Clouds coming in"
            text = f"The cloud sensor reads {cloud.WORDS.get(new, new)}{ts} after {dur} of clear sky."
        res = alert_send(None, msg=(title, text, "cloud-sensor", c["pri_clearing" if clearing else "pri_clouding"]))
        errs = {k: e for k, e in res.items() if e}
        with lock:
            upd = {"sensor_last_t": round(now)} if len(errs) < len(res) else {}
            upd["last_error"] = "; ".join(f"{k}: {e}" for k, e in errs.items()) or alert_cfg().get("last_error")
            settings["alert"] = {**alert_cfg(), **upd}
            save_settings()
        print(f"sqm-meter: cloud sensor {old} -> {new}: " + ("sent" if len(errs) < len(res) else "sending failed"), flush=True)
    except Exception:
        traceback.print_exc()

def alert_after_reached(now):
    c = alert_cfg()
    try:
        hh, mm = (int(x) for x in str(c["after"]).split(":"))
    except ValueError:
        hh, mm = 15, 0
    loc = datetime.fromtimestamp(now, site_tz())
    d, t0, t1 = night_window(now)
    start = loc.replace(hour=hh, minute=mm, second=0, microsecond=0).timestamp()
    if start < t0:                      # an early-morning time belongs to the evening after noon
        start += 86400
    return now >= start, start

def alert_tick():
    """One check a day: at the set time (or as soon as the app is up after it), look at tonight's
    forecast once and send the alert if it's clear. A cloudy verdict isn't re-checked that night;
    only a missing forecast (no internet yet) is retried."""
    c = alert_cfg()
    if not c["enabled"] or not alert_channels(c):
        return
    now = wallclock()
    night = night_window(now)[0].isoformat()
    if c["checked_night"] == night or c["sent_night"] == night:
        return
    reached, _ = alert_after_reached(now)
    if not reached:
        return
    v = alert_verdict(now)
    if not v.get("ok"):
        return                                         # no forecast yet: try again in a few minutes
    if not v.get("clear"):
        with lock:
            settings["alert"] = {**alert_cfg(), "checked_night": night, "checked_t": round(now),
                                 "checked_result": f"not clear: best {v['clear_h']:.1f} h under {c['max_cloud']:.0f}%"}
            save_settings()
        print(f"sqm-meter: clear-sky check for {night}: not clear ({v['clear_h']:.1f} h)", flush=True)
        return
    with alert_lock:
        res = alert_send(v)
        errs = {k: e for k, e in res.items() if e}
        if len(errs) < len(res):                       # sent on at least one channel: done for tonight
            upd = {"sent_night": night, "sent_t": round(now), "last_ok_t": round(now)}
            print(f"sqm-meter: clear-sky alert sent for {night} via {', '.join(k for k in res if not res[k])}", flush=True)
        else:
            upd = {}
        upd["last_error"] = "; ".join(f"{k}: {e}" for k, e in errs.items()) or None
        upd.update(checked_night=night, checked_t=round(now),
                   checked_result=f"clear: {v['clear_h']:.1f} h" + (", sent" if len(errs) < len(res) else ", sending failed"))
        if errs:
            print(f"sqm-meter: clear-sky alert failed: {upd['last_error']}", flush=True)
        with lock:
            settings["alert"] = {**alert_cfg(), **upd}
            save_settings()

def alert_loop():
    time.sleep(60)
    while True:
        try:
            alert_tick()
        except Exception as e:
            print(f"sqm-meter: clear-sky alert check failed: {e}", flush=True)
        time.sleep(300)

def view_alert():
    c = alert_cfg()
    now = wallclock()
    reached, start = alert_after_reached(now)
    out = {k: c[k] for k in ("enabled", "mqtt", "host", "port", "user", "tls", "topic", "format",
                             "pushover", "po_user", "po_priority", "pri_clearing", "pri_clouding",
                             "po_retry", "po_expire", "max_cloud",
                             "min_hours", "after", "sensor", "sensor_last_t",
                             "sent_night", "sent_t", "last_error", "last_ok_t",
                             "checked_night", "checked_t", "checked_result")}
    if out["po_user"]:                               # show only the end of the user key
        out["po_user"] = "…" + out["po_user"][-4:]
    out.update(has_password=bool(c["password"]), has_po_token=bool(c["po_token"]),
               has_po_user=bool(c["po_user"]), channels=alert_channels(c), night=night_window(now)[0].isoformat(),
               checks_from=round(start), checking=reached, verdict=alert_verdict(now),
               tz=getattr(site_tz(), "key", None) or str(site_tz()))
    return out

def act_alert_settings(body):
    c = alert_cfg()
    for k in ("enabled", "tls", "mqtt", "pushover", "sensor"):
        if k in body:
            c[k] = bool(body[k])
    for k in ("po_token", "po_user"):                  # secrets: only replaced when a new value is sent
        if body.get(k):
            c[k] = re.sub(r"\s", "", str(body[k]))[:60]
        if body.get("clear_" + k):
            c[k] = ""
    for k in ("po_priority", "pri_clearing", "pri_clouding"):
        if k in body:
            try:
                v = int(body[k])
            except (TypeError, ValueError):
                v = None
            if v not in PRIORITY_NAMES:
                raise ValueError("priority must be -2 (lowest) to 2 (emergency)")
            c[k] = v
    for k, lo, hi, what in (("po_retry", 30, 10800, "the time between repeats"), ("po_expire", 30, 10800, "how long it repeats")):
        if k in body:
            try:
                v = int(float(body[k]))
            except (TypeError, ValueError):
                v = None
            if v is None or not lo <= v <= hi:
                raise ValueError(f"Emergency priority: {what} must be 30 seconds to 3 hours")
            c[k] = v
    for k in ("host", "user", "topic"):
        if k in body:
            c[k] = str(body[k] or "").strip()[:200]
    if "format" in body:
        c["format"] = "text" if body["format"] == "text" else "json"
    if body.get("password"):
        c["password"] = str(body["password"])[:200]
    if body.get("clear_password"):
        c["password"] = ""
    try:
        if "port" in body:
            c["port"] = max(1, min(65535, int(body["port"])))
        if "max_cloud" in body:
            c["max_cloud"] = max(0, min(100, float(body["max_cloud"])))
        if "min_hours" in body:
            c["min_hours"] = max(0.5, min(12, float(body["min_hours"])))
    except (TypeError, ValueError):
        raise ValueError("port, cloud limit and hours must be numbers")
    if "after" in body:
        a = str(body["after"]).strip()
        if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", a):
            raise ValueError("the start time must look like 15:00")
        c["after"] = a
    if c["topic"] and any(ch in c["topic"] for ch in "#+"):
        raise ValueError("the topic can't contain # or +")
    old = alert_cfg()
    if body.get("resend") or any(c[k] != old[k] for k in ("max_cloud", "min_hours", "after")):
        c["sent_night"] = c["checked_night"] = None    # changed rules: allow tonight's check again
    settings["alert"] = c
    save_settings()
    return {"saved": True}

def act_alert_test(body):
    if not alert_channels():
        raise ValueError("switch on MQTT or Pushover and fill in its settings first")
    try:
        v = alert_verdict()
    except Exception:
        v = None
    res = alert_send(v if v and v.get("ok") else None, test=True)
    errs = {k: e for k, e in res.items() if e}
    with lock:
        upd = {"last_error": "; ".join(f"{k}: {e}" for k, e in errs.items()) or None}
        if len(errs) < len(res):
            upd["last_ok_t"] = round(wallclock())
        settings["alert"] = {**alert_cfg(), **upd}
        save_settings()
    if errs and len(errs) == len(res):
        raise ValueError("couldn't send: " + upd["last_error"])
    return {"sent": [k for k in res if not res[k]], "failed": errs}

NOLOCK = {"/api/time/browser": act_browser_time, "/api/location/zip": act_zip, "/api/location/manual": act_manual,
          "/api/location/clear": act_location_clear, "/api/time/ntp": act_ntp,
          "/api/alert/test": act_alert_test}

ACTIONS = {"/api/calibration/reference": act_reference,
           "/api/settings/cloud": act_cloud,
           "/api/motion/zenith": act_motion_zenith,
           "/api/motion/zenith/reset": act_motion_zenith_reset,
           "/api/motion/align": act_motion_align,
           "/api/motion/correct": act_motion_correct,
           "/api/motion/compass/reset": act_motion_compass_reset,
           "/api/settings/units": act_units,
           "/api/settings/mode": act_mode,
           "/api/settings/ui": act_ui,
           "/api/settings/scope3d": act_scope_model,
           "/api/settings/weather": act_weather,
           "/api/settings/alert": act_alert_settings,
           "/api/logs/delete": act_logs_delete,
           "/api/logs/delete_older": act_logs_older,
           "/api/logs/retention": act_logs_retention,
           "/api/calibration/offset": act_offset,
           "/api/calibration/dark": act_dark,
           "/api/calibration/dark/clear": act_dark_clear,
           "/api/calibration/dark/delete": act_dark_delete,
           "/api/calibration/session/delete": act_delete,
           "/api/calibration/reset": act_reset}


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def _send(self, code, ctype, body):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass        # the browser closed or reloaded the page before the reply was sent: harmless

    def _json(self, obj, code=200):
        self._send(code, "application/json", json.dumps(obj))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        try:
            return self._get()
        except Exception as e:                      # report instead of dropping the connection
            traceback.print_exc()
            try:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)
            except OSError:
                pass

    def _get(self):
        u = urlparse(self.path)
        p = u.path.rstrip("/") or "/"
        if p == "/":
            with open(INDEX, "rb") as f:
                return self._send(200, "text/html; charset=utf-8", f.read())
        if p == "/api/say":
            qs = parse_qs(u.query)
            what = qs.get("what", ["all"])[0].lower()
            u = qs.get("units", [""])[0].lower()
            metric = u.startswith("m") if u else settings.get("temp_unit") == "C"
            with lock:
                text = say(what, metric)
            return self._send(200, "text/plain; charset=utf-8", text + "\n")
        if p == "/api/time":
            return self._json(CLOCK.status())
        if p == "/api/location":
            return self._json(site_view())
        if p == "/api/weather":
            return self._json(WX.view())
        if p == "/api/alert":
            return self._json(view_alert())
        if p == "/api/trends":
            n = int(parse_qs(u.query).get("nights", ["30"])[0])
            return self._json(view_trends(max(0, n)))
        if p == "/api/tonight":
            try:
                return self._json(view_tonight())
            except Exception as e:                       # never break the page over an ephemeris error
                traceback.print_exc()
                return self._json({"ok": False, "error": f"couldn't work out tonight's times ({e})"})
        if p == "/api/night":
            try:
                return self._json(view_night(parse_qs(u.query).get("date", [""])[0]))
            except (ValueError, KeyError) as e:
                return self._json({"ok": False, "error": str(e).strip("'\"")}, 404)
        if p == "/mcp":
            self.send_response(405)
            self.send_header("Allow", "POST")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        with lock:
            if p == "/api/current":
                return self._json(view_current())
            if p == "/api/gps":
                return self._json(gps.view())
            if p == "/api/sqm":
                return self._json(view_sqm())
            if p == "/api/tsl2591":
                return self._json(view_tsl())
            if p == "/api/environment":
                return self._json(view_env())
            if p == "/api/cloud":
                return self._json(view_cloud())
            if p == "/api/motion":
                return self._json(view_motion(track=True))
            if p == "/api/hardware":
                return self._json(view_hardware())
            if p == "/api/calibration":
                return self._json(cal_summary())
            if p == "/api/calibration/dark/status":
                m = float(parse_qs(u.query).get("minutes", ["5"])[0])
                st = dark_stats(max(0.1, min(60.0, m)))
                st["problem"] = None if st["ok"] else dark_problem(st)
                return self._json(st)
            if p == "/api/history":
                hours = float(parse_qs(u.query).get("hours", ["6"])[0])
                return self._json(view_history(max(0.1, min(hours, 72))))
            if p == "/api/logs":
                files = list_logs()
                return self._json({"files": files, "total_bytes": sum(f["bytes"] for f in files),
                                   "retention_days": settings.get("retention_days", 0),
                                   "tonight": night_of(wallclock()).isoformat(), "now": round(wallclock())})
            if p == "/csv" or p.startswith("/logs/"):
                name = os.path.basename(night_file(wallclock())) if p == "/csv" else p[len("/logs/"):]
                path = log_path(name)
                if not path or not os.path.exists(path):
                    return self._send(404, "text/plain", "no such log\n")
                with open(path, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/csv")
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
        self._send(404, "text/plain", "not found\n")

    def do_POST(self):
        p = urlparse(self.path).path.rstrip("/")
        if p == "/mcp":
            return self._mcp()
        fn = ACTIONS.get(p) or NOLOCK.get(p)
        if not fn:
            return self._send(404, "text/plain", "not found\n")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if p in NOLOCK:
                return self._json({"ok": True, "result": fn(body)})
            with lock:
                return self._json({"ok": True, "result": fn(body)})
        except (KeyError, ValueError, TypeError) as e:
            self._json({"ok": False, "error": str(e).strip("'\"")}, 400)

    def _mcp(self):
        # a web page on another site mustn't drive the endpoint through your browser (DNS rebinding)
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc not in (self.headers.get("Host", ""),):
            return self._send(403, "text/plain", "forbidden origin\n")
        n = int(self.headers.get("Content-Length") or 0)
        code, body = MCP.handle(self.rfile.read(n) if n else b"")
        if body is None:
            self.send_response(code)
            self.send_header("Content-Length", "0")
            try:
                self.end_headers()
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        self._send(code, "application/json", body)

    def log_message(self, *args):
        pass


def view_current():
    """Everything the web page's top cards show (lock held)."""
    return {"sqm": view_sqm(), "tsl2591": view_tsl(),
            "environment": view_env(), "pressure": view_baro(), "weather": WX.view(), "gps": gps.view(),
            "cloud": view_cloud(), "motion": view_motion(), "hardware": view_hardware(),
            "calibration": cal_summary(), "utc": utc(),
            "time": CLOCK.status(), "location": site_view(),
            "temp_unit": settings.get("temp_unit", "F"), "mode": settings.get("mode", "station"),
            "ui": settings.get("ui") or {},
            "sky": (sky_state() or {}).get("now"),
            "services": {"alpaca_port": ALPACA_PORT, "nmea_tcp_port": NMEA_PORT}}


# ---------------------------------------------------------------- MCP tools (read-only)
def _thin(rows, max_n):
    """Every k-th row so a reply stays small, always keeping the last."""
    if len(rows) <= max_n:
        return rows
    k = -(-len(rows) // max_n)
    out = rows[::k]
    if out[-1] is not rows[-1]:
        out.append(rows[-1])
    return out

def mcp_current(_):
    with lock:
        v = view_current()
    c = v["calibration"]
    v["calibration"] = {k: c[k] for k in ("calibrated", "offset", "mode", "session_spread")}
    v["calibration"]["sessions"] = len(c["sessions"])
    v["calibration"]["dark"] = {k: c["dark"].get(k) for k in ("kind", "dark_now", "now_temp_c", "doubling_c", "range_c")}
    v["say"] = say("all", False)
    return v

def mcp_tonight(_):
    v = view_tonight()
    v.pop("phases", None)
    return v

def mcp_history(a):
    hours = max(0.1, min(float(a.get("hours", 6)), 72))
    with lock:
        h = view_history(hours)
    n = int(a.get("max_points", 240))
    h["sqm"] = _thin(h["sqm"], n)
    h["environment"] = _thin(h["environment"], n)
    return h

def mcp_nights(a):
    n = int(a.get("limit", 14))
    v = view_trends(max(1, min(n, 800)))
    v["nights"] = v["nights"][-n:]
    return v

def mcp_night(a):
    d = view_night(str(a.get("date", "")))
    every = max(1, int(a.get("every_minutes", 5)))
    if isinstance(d.get("rows"), list):
        d["rows"] = d["rows"][::every]
    d.pop("sky", None)              # the card's 10-minute curves; the rows carry sun_alt / moon_alt
    return d

def mcp_logs(_):
    with lock:
        files = list_logs()
    return {"files": files[-60:], "count": len(files), "total_bytes": sum(f["bytes"] for f in files)}

def mcp_calibration(_):
    with lock:
        return cal_summary()

def mcp_say(a):
    what = str(a.get("what", "all")).lower()
    with lock:
        return {"text": say(what, bool(a.get("metric", False)))}

MCP = mcp.Server({
    "get_current": ("Live readings: sky brightness (mag/arcsec², Bortle, uncertainty), the TSL2591 light "
                    "sensor, temperature, humidity, dew point, pressure (BMP388 / BMP390 / BMP581, if fitted), nearby rain / snow / fog / cloud cover from Open-Meteo, GPS fix, "
                    "clock status, location in use, a short calibration summary, the MLX90614 cloud sensor (corrected sky "
                    "temperature in C and clear / cloudy / overcast, if fitted), the accelerometer's telescope motion "
                    "(pointing altitude, azimuth once the compass is learned, still / slewing / settling / vibrating, recent "
                    "slews with settle times, bumps, if fitted) and which sensors the sketch found.",
                    mcp.obj(), mcp_current),
    "get_tonight": ("Tonight's sunset, civil/nautical/astronomical twilight, sunrise, moonrise/moonset, the "
                    "astronomical-dark and Moon-down dark windows (Unix times) and the Moon's illumination.",
                    mcp.obj(), mcp_tonight),
    "get_history": ("Per-minute sky brightness and temperature for the last few hours (from memory, up to 72 h), "
                    "thinned to at most max_points points per series.",
                    mcp.obj({"hours": {"type": "number", "minimum": 0.1, "maximum": 72, "default": 6},
                             "max_points": {"type": "integer", "minimum": 10, "maximum": 2000, "default": 240}}),
                    mcp_history),
    "list_nights": ("One summary per logged night, newest last: median sky brightness with the Moon down and "
                    "over all dark time, the darkest value, dark hours, Moon illumination, temperature and GPS "
                    "drift. Use it to compare nights or find the best ones.",
                    mcp.obj({"limit": {"type": "integer", "minimum": 1, "maximum": 800, "default": 14}}),
                    mcp_nights),
    "get_night": ("Minute-by-minute detail for one night (date = the evening it starts, YYYY-MM-DD): sky "
                  "brightness, temperature, humidity, Sun and Moon altitude and GPS, every every_minutes minutes.",
                  mcp.obj({"date": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
                           "every_minutes": {"type": "integer", "minimum": 1, "maximum": 60, "default": 5}},
                          ["date"]), mcp_night),
    "list_logs": ("The nightly CSV log files on the board (most recent 60), with sizes.", mcp.obj(), mcp_logs),
    "get_calibration": ("Full calibration state: reference sessions and their offsets, the applied offset, and "
                        "the dark levels with their temperatures and fitted curve.", mcp.obj(), mcp_calibration),
    "say": ("The same spoken sentence Siri reads: what = all, sky, clouds, scope, weather, dew, gps, time or tonight.",
            mcp.obj({"what": {"type": "string", "enum": ["all", "sky", "clouds", "scope", "weather", "dew", "gps", "time", "tonight"],
                              "default": "all"},
                     "metric": {"type": "boolean", "default": False}}), mcp_say),
})


def alpaca_values():
    """Sensor values for the Alpaca device: name -> (value or None, unix time)."""
    with lock:
        out = {}
        if env.get("ok") and wallclock() - env["t"] < STALE_S:
            t, rh = env["temp_c"], env["rh"]
            out["temperature"] = (round(t, 2), env["t"])
            out["humidity"] = (round(rh, 1), env["t"])
            if rh > 0:
                out["dewpoint"] = (round(dew_point(t, rh), 2), env["t"])
        if sqm and wallclock() - sqm["t"] < SQM_STALE_S:
            m = to_mpsas(sqm["raw_norm"])
            if m is not None:
                out["skyquality"] = (round(m, 2), sqm["t"])
        if tsl and tsl.get("ok") and not tsl["saturated"] and wallclock() - tsl["t"] < 10:
            out["skybrightness"] = (round(lux(tsl["full"], tsl["ir"], tsl["gain_idx"]), 6), tsl["t"])
        if baro.get("ok") and wallclock() - baro["t"] < STALE_S * 2:
            out["pressure"] = (round(baro["hpa"], 2), baro["t"])     # station pressure, as ASCOM wants
        if CLOUD.fresh(wallclock()):
            c = CLOUD.raw
            out["skytemperature"] = (round(c["ir_sky_c"], 2), c["t"])  # what the IR thermometer reads
            out["cloudcover"] = (round(cloud.cover(c["tsky"], cloud_cfg()), 0), c["t"])
        out["sqm_view"] = view_sqm()
    out["gps_view"] = {**gps.view(), "site": site_view()["in_use"], "time_source": CLOCK.source,
                       "time_correction_s": round(CLOCK.applied, 3)}
    return {k: v for k, v in out.items()}

CLOCK.start()
seed_history()
def _ephem_then_warm():
    print("sqm-meter: Sun/Moon from", trends.init_skyfield(DATA), flush=True)   # JPL DE421 if available
    view_trends(0)                       # then warm the per-night cache for Trends / History
threading.Thread(target=_ephem_then_warm, daemon=True).start()
threading.Thread(target=housekeeping, daemon=True).start()
WX.start()
threading.Thread(target=alert_loop, daemon=True).start()
zip_tz_lookup()                      # a ZIP saved before time zones were looked up
Bridge.provide("nmea", gps.feed)
Bridge.provide("tsl_frame", on_tsl_frame)
Bridge.provide("env_update", on_env_update)
Bridge.provide("baro_update", on_baro_update)
Bridge.provide("sqm_update", on_sqm_update)
Bridge.provide("mlx_update", on_mlx_update)
Bridge.provide("imu_update", on_imu_update)
Bridge.provide("hw", on_hw)
server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
gps.serve_tcp(NMEA_PORT)
alpaca.start(alpaca_values, port=ALPACA_PORT, ui_port=PORT, id_file=os.path.join(DATA, "alpaca_id.txt"), clock=wallclock)
print(f"SQM web UI :{PORT}  Alpaca :{ALPACA_PORT} (discovery udp/32227)  NMEA tcp :{NMEA_PORT}  data in {DATA}")

# ---------------------------------------------------------------- graceful shutdown
# App Lab's Stop (and the web page's Stop app) sends SIGTERM. Write out the minute in progress
# and the settings before exiting, so nothing logged is lost.
_shut = threading.Event()

def shutdown_save():
    if _shut.is_set():
        return
    _shut.set()
    try:
        if lock.acquire(timeout=3):
            try:
                flush_minute()
                save_settings()
            finally:
                lock.release()
        print("sqm-meter: saved the current minute and settings, exiting", flush=True)
    except Exception:
        traceback.print_exc()

_prev_term = signal.getsignal(signal.SIGTERM)

def _on_term(sig, frame):
    shutdown_save()
    if callable(_prev_term):
        _prev_term(sig, frame)
    else:
        sys.exit(0)

signal.signal(signal.SIGTERM, _on_term)
atexit.register(shutdown_save)

App.run()
