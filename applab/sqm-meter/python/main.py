"""UNO Q Linux side: SQM web server with calibration.

The MCU sketch sends raw data over the Bridge; this process applies the
calibration (zero point, offset, dark), keeps history, logs CSV, and serves:

  GET  /                          web UI
  GET  /api/current               everything below in one object
  GET  /api/sqm                   sky brightness (calibrated mag/arcsec^2)
  GET  /api/tsl2591               latest raw TSL2591 frame + lux
  GET  /api/environment           Modulino Thermo temperature / humidity / dew point
  GET  /api/history?hours=6       SQM + environment history
  GET  /api/calibration           calibration state
  POST /api/calibration/reference {"reference": 20.85, "minutes": 10}
  POST /api/calibration/offset    {"offset": 0.12}
  POST /api/calibration/dark      {"minutes": 5}     (sensor capped)
  POST /api/calibration/dark/clear
  POST /api/calibration/session/delete {"id": "..."}
  POST /api/calibration/reset
  GET  /api/gps                   NEO-7M position / fix / satellites / UTC
  GET  /csv                       full log

Also started:
  TCP 10110   raw NMEA stream from the GPS (NMEA-over-TCP) for PC software
  TCP 11111   ASCOM Alpaca ObservingConditions device (see alpaca.py)
  UDP 32227   Alpaca discovery
"""
import csv, json, math, os, statistics, threading, time, uuid
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from arduino.app_utils import App, Bridge

import alpaca
from gps import GPS

PORT = int(os.environ.get("SQM_PORT", "5001"))
ALPACA_PORT = int(os.environ.get("SQM_ALPACA_PORT", "11111"))
NMEA_PORT = int(os.environ.get("SQM_NMEA_PORT", "10110"))
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("SQM_DATA_DIR", HERE)
CAL_FILE = os.path.join(DATA, "calibration.json")
LOG_FILE = os.path.join(DATA, "sqm_log.csv")
INDEX = os.path.join(HERE, "index.html")

GAIN_MULT = [1.0, 25.0, 428.0, 9876.0]
GAIN_NAME = ["low (1x)", "medium (25x)", "high (428x)", "max (9876x)"]
INT_MS = 600.0
LUX_DF = 408.0                       # TSL2591 lux coefficient (Adafruit/ams)
STALE_S = 60

LOG_FIELDS = ["utc", "mpsas", "mpsas_uncal", "err", "raw_norm", "counts", "samples",
              "gain_idx", "temp_c", "rh", "dewpoint_c", "zero_point", "offset", "dark_norm",
              "gps_lat", "gps_lon", "gps_alt_m", "gps_sats"]

def rotate_old_log():
    """Older logs have fewer columns; move them aside instead of mixing formats."""
    try:
        with open(LOG_FILE) as f:
            header = f.readline().strip().split(",")
    except OSError:
        return
    if header != LOG_FIELDS:
        os.replace(LOG_FILE, LOG_FILE.replace(".csv", time.strftime("_%Y%m%d-%H%M%S.csv")))

lock = threading.Lock()
gps = GPS()
tsl = {}                             # latest frame
env = {}                             # latest environment
sqm = {}                             # latest completed SQM reading
sqm_hist = deque(maxlen=50000)       # (t, raw_norm, counts, samples, gain)
env_hist = deque(maxlen=30000)       # (t, temp_c, rh)


# ---------------------------------------------------------------- calibration
DEFAULT_CAL = {"zero_point": 12.6, "mode": "sessions", "manual_offset": 0.0,
               "sessions": [], "dark_norm": 0.0, "dark_utc": None}

def load_cal():
    try:
        with open(CAL_FILE) as f:
            c = json.load(f)
        return {**DEFAULT_CAL, **c}
    except (OSError, ValueError):
        return json.loads(json.dumps(DEFAULT_CAL))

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

def cal_summary():
    s = cal["sessions"]
    spread = statistics.stdev(x["offset"] for x in s) if len(s) > 1 else None
    return {"zero_point": cal["zero_point"], "offset": round(current_offset(), 3),
            "mode": cal["mode"], "manual_offset": cal["manual_offset"],
            "session_spread": round(spread, 3) if spread is not None else None,
            "sessions": s, "dark_norm": cal["dark_norm"], "dark_utc": cal["dark_utc"],
            "calibrated": cal["mode"] == "manual" or bool(s)}


# ---------------------------------------------------------------- photometry
def raw_norm(counts, samples, gain_idx):
    return counts / (GAIN_MULT[gain_idx] * (INT_MS / 200.0) * samples)

def uncal_mpsas(rn):
    n = rn - cal["dark_norm"]
    return cal["zero_point"] - 2.5 * math.log10(n) if n > 0 else None

def to_mpsas(rn):
    u = uncal_mpsas(rn)
    return u + current_offset() if u is not None else None

def bortle(m):
    for lim, cls in ((21.99, 1), (21.89, 2), (21.69, 3), (20.49, 4), (19.50, 5),
                     (18.94, 6), (18.38, 7), (17.00, 8)):
        if m > lim:
            return cls
    return 9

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
    return datetime.fromtimestamp(ts or time.time(), timezone.utc).isoformat(timespec="seconds")

def r(x, n):
    return round(x, n) if x is not None else None


# ---------------------------------------------------------------- bridge handlers
def on_tsl_frame(full, ir, gain_idx, saturated, ok):
    with lock:
        tsl.update(full=full, ir=ir, gain_idx=gain_idx, saturated=bool(saturated),
                   ok=bool(ok), t=time.time())

def on_env_update(temp_c, rh, ok):
    now = time.time()
    with lock:
        env.update(temp_c=temp_c, rh=rh, ok=bool(ok), t=now)
        if ok:
            env_hist.append((now, temp_c, rh))

def on_sqm_update(counts, samples, gain_idx):
    if samples <= 0:
        return
    now = time.time()
    rn = raw_norm(counts, samples, gain_idx)
    with lock:
        sqm.update(counts=counts, samples=samples, gain_idx=gain_idx, raw_norm=rn, t=now)
        sqm_hist.append((now, rn, counts, samples, gain_idx))
        m, u = to_mpsas(rn), uncal_mpsas(rn)
        e = env if env.get("ok") and now - env.get("t", 0) < STALE_S else {}
        td = dew_point(e["temp_c"], e["rh"]) if e and e["rh"] > 0 else None
        row = {"utc": utc(now), "mpsas": r(m, 3), "mpsas_uncal": r(u, 3),
               "err": r(1.0857 / math.sqrt(counts), 4) if counts > 0 else None,
               "raw_norm": f"{rn:.6g}", "counts": counts, "samples": samples,
               "gain_idx": gain_idx, "temp_c": r(e.get("temp_c"), 2),
               "rh": r(e.get("rh"), 1), "dewpoint_c": r(td, 2),
               "zero_point": cal["zero_point"], "offset": r(current_offset(), 3),
               "dark_norm": cal["dark_norm"]}
        g = gps.view()
        if g.get("fix"):
            row.update(gps_lat=g["latitude"], gps_lon=g["longitude"],
                       gps_alt_m=g["altitude_m"], gps_sats=g["satellites_used"])
        new = not os.path.exists(LOG_FILE)
        with open(LOG_FILE, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
            if new:
                w.writeheader()
            w.writerow(row)


# ---------------------------------------------------------------- API views (call with lock held)
def view_sqm():
    if not sqm:
        return {"available": False}
    age = time.time() - sqm["t"]
    m = to_mpsas(sqm["raw_norm"])
    return {"available": True, "stale": age > STALE_S, "age_s": round(age, 1),
            "utc": utc(sqm["t"]), "mpsas": r(m, 2), "mpsas_uncal": r(uncal_mpsas(sqm["raw_norm"]), 2),
            "err": r(1.0857 / math.sqrt(sqm["counts"]), 3) if sqm["counts"] > 0 else None,
            "bortle": bortle(m) if m is not None else None,
            "nelm": r(nelm(m), 1) if m is not None else None,
            "counts": sqm["counts"], "samples": sqm["samples"], "gain_idx": sqm["gain_idx"],
            "calibrated": cal_summary()["calibrated"],
            "below_dark_floor": m is None}

def view_tsl():
    if not tsl:
        return {"available": False}
    age = time.time() - tsl["t"]
    g = tsl["gain_idx"]
    return {"available": True, "ok": tsl["ok"], "stale": age > 5, "age_s": round(age, 1),
            "full": tsl["full"], "ir": tsl["ir"], "visible": max(tsl["full"] - tsl["ir"], 0),
            "lux": r(lux(tsl["full"], tsl["ir"], g), 5) if tsl["ok"] and not tsl["saturated"] else None,
            "gain_idx": g, "gain": GAIN_NAME[g], "integration_ms": INT_MS,
            "saturated": tsl["saturated"]}

def view_env():
    if not env:
        return {"available": False}
    age = time.time() - env["t"]
    ok = env["ok"]
    t, rh = env["temp_c"], env["rh"]
    td = dew_point(t, rh) if ok and rh > 0 else None
    return {"available": True, "ok": ok, "stale": age > STALE_S, "age_s": round(age, 1),
            "temp_c": r(t, 2) if ok else None, "temp_f": r(t * 9 / 5 + 32, 1) if ok else None,
            "rh": r(rh, 1) if ok else None, "dewpoint_c": r(td, 2),
            "dewpoint_f": r(td * 9 / 5 + 32, 1) if td is not None else None,
            "dew_margin_c": r(t - td, 2) if td is not None else None,
            "dew_risk": (t - td) < 2.5 if td is not None else None}

def view_history(hours):
    since = time.time() - hours * 3600
    pts = [{"t": round(t), "mpsas": r(to_mpsas(rn), 3)} for t, rn, *_ in sqm_hist if t >= since]
    envp = [{"t": round(t), "temp_c": round(tc, 2), "rh": round(h, 1)}
            for t, tc, h in env_hist if t >= since]
    return {"hours": hours, "sqm": pts, "environment": envp}


# ---------------------------------------------------------------- calibration actions (lock held)
def window(minutes):
    since = time.time() - minutes * 60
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

def act_dark(body):
    minutes = float(body.get("minutes", 5))
    rows = [x for x in window(minutes) if x[4] == 3]      # MAX gain only
    if len(rows) < 3:
        raise ValueError(f"need at least 3 MAX-gain readings in the last {minutes:g} min with the sensor capped")
    dark = statistics.fmean(x[1] for x in rows)
    if dark > 0 and cal["zero_point"] - 2.5 * math.log10(dark) < 22.0 and not body.get("force"):
        raise ValueError("that window is too bright for a dark frame (brighter than ~22 mag/arcsec^2) - "
                         "is the tube fully capped? Send \"force\": true to store it anyway")
    cal["dark_norm"] = round(dark, 9)
    cal["dark_utc"] = utc()
    save_cal()
    return cal_summary()

def act_dark_clear(_):
    cal["dark_norm"], cal["dark_utc"] = 0.0, None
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

ACTIONS = {"/api/calibration/reference": act_reference,
           "/api/calibration/offset": act_offset,
           "/api/calibration/dark": act_dark,
           "/api/calibration/dark/clear": act_dark_clear,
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
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, "application/json", json.dumps(obj))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path.rstrip("/") or "/"
        if p == "/":
            with open(INDEX, "rb") as f:
                return self._send(200, "text/html; charset=utf-8", f.read())
        with lock:
            if p == "/api/current":
                return self._json({"sqm": view_sqm(), "tsl2591": view_tsl(),
                                   "environment": view_env(), "gps": gps.view(),
                                   "calibration": cal_summary(), "utc": utc(),
                                   "services": {"alpaca_port": ALPACA_PORT, "nmea_tcp_port": NMEA_PORT}})
            if p == "/api/gps":
                return self._json(gps.view())
            if p == "/api/sqm":
                return self._json(view_sqm())
            if p == "/api/tsl2591":
                return self._json(view_tsl())
            if p == "/api/environment":
                return self._json(view_env())
            if p == "/api/calibration":
                return self._json(cal_summary())
            if p == "/api/history":
                hours = float(parse_qs(u.query).get("hours", ["6"])[0])
                return self._json(view_history(max(0.1, min(hours, 72))))
            if p == "/csv":
                if not os.path.exists(LOG_FILE):
                    return self._send(404, "text/plain", "no data yet\n")
                with open(LOG_FILE, "rb") as f:
                    return self._send(200, "text/csv", f.read())
        self._send(404, "text/plain", "not found\n")

    def do_POST(self):
        p = urlparse(self.path).path.rstrip("/")
        fn = ACTIONS.get(p)
        if not fn:
            return self._send(404, "text/plain", "not found\n")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            with lock:
                return self._json({"ok": True, "result": fn(body)})
        except (KeyError, ValueError, TypeError) as e:
            self._json({"ok": False, "error": str(e).strip("'\"")}, 400)

    def log_message(self, *args):
        pass


def alpaca_values():
    """Sensor values for the Alpaca device: name -> (value or None, unix time)."""
    with lock:
        out = {}
        if env.get("ok") and time.time() - env["t"] < STALE_S:
            t, rh = env["temp_c"], env["rh"]
            out["temperature"] = (round(t, 2), env["t"])
            out["humidity"] = (round(rh, 1), env["t"])
            if rh > 0:
                out["dewpoint"] = (round(dew_point(t, rh), 2), env["t"])
        if sqm and time.time() - sqm["t"] < STALE_S:
            m = to_mpsas(sqm["raw_norm"])
            if m is not None:
                out["skyquality"] = (round(m, 2), sqm["t"])
        if tsl and tsl.get("ok") and not tsl["saturated"] and time.time() - tsl["t"] < 10:
            out["skybrightness"] = (round(lux(tsl["full"], tsl["ir"], tsl["gain_idx"]), 6), tsl["t"])
        out["sqm_view"] = view_sqm()
    out["gps_view"] = gps.view()
    return {k: v for k, v in out.items()}

rotate_old_log()
Bridge.provide("nmea", gps.feed)
Bridge.provide("tsl_frame", on_tsl_frame)
Bridge.provide("env_update", on_env_update)
Bridge.provide("sqm_update", on_sqm_update)
server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
gps.serve_tcp(NMEA_PORT)
alpaca.start(alpaca_values, port=ALPACA_PORT, ui_port=PORT, id_file=os.path.join(DATA, "alpaca_id.txt"))
print(f"SQM web UI :{PORT}  Alpaca :{ALPACA_PORT} (discovery udp/32227)  NMEA tcp :{NMEA_PORT}  data in {DATA}")
App.run()
