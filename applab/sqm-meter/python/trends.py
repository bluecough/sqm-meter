"""Night-by-night trends from the nightly CSV logs.

Sun and Moon positions come from NASA JPL's DE421 ephemeris through Skyfield when it is
installed (python/requirements.txt), accurate to milliarcseconds. Until then, or if it can't be
loaded, low-precision Astronomical Almanac formulas are used: about 0.3 degree for the Moon,
0.01 degree for the Sun and 0.2 percentage points of illumination.
"""
import csv, math, os, statistics, threading, time
from datetime import datetime, timezone

RAD = math.pi / 180
DARK_SUN_ALT = -18.0          # astronomical twilight ends
M_PER_DEG = 111_320.0         # metres per degree of latitude (and of longitude at the equator)


def _days(ts):
    return ts / 86400.0 - 10957.5          # days since J2000.0 (2000-01-01 12:00 UTC)

def _alt(ra, dec, lat, lon, d):
    gmst = (280.46061837 + 360.98564736629 * d) % 360
    ha = (gmst + lon - ra) * RAD
    s = math.sin(lat * RAD) * math.sin(dec) + math.cos(lat * RAD) * math.cos(dec) * math.cos(ha)
    return math.asin(max(-1.0, min(1.0, s))) / RAD

def _sun_ecl(d):
    g = (357.529 + 0.98560028 * d) * RAD
    q = 280.459 + 0.98564736 * d
    return (q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360

def _eq(lam, beta, d):
    e = (23.439 - 0.00000036 * d) * RAD
    lam, beta = lam * RAD, beta * RAD
    x = math.cos(beta) * math.cos(lam)
    y = math.cos(e) * math.cos(beta) * math.sin(lam) - math.sin(e) * math.sin(beta)
    z = math.sin(e) * math.cos(beta) * math.sin(lam) + math.cos(e) * math.sin(beta)
    return math.atan2(y, x) / RAD % 360, math.asin(z)

def sun_alt(ts, lat, lon):
    d = _days(ts)
    ra, dec = _eq(_sun_ecl(d), 0.0, d)
    return _alt(ra, dec, lat, lon, d)

def _moon_ecl(d):
    T = d / 36525.0
    s = lambda a, b: math.sin((a + b * T) * RAD)
    c = lambda a, b: math.cos((a + b * T) * RAD)
    lam = (218.32 + 481267.881 * T + 6.29 * s(135.0, 477198.87) - 1.27 * s(259.3, -413335.36)
           + 0.66 * s(235.7, 890534.22) + 0.21 * s(269.9, 954397.74)
           - 0.19 * s(357.5, 35999.05) - 0.11 * s(186.5, 966404.03)) % 360
    beta = (5.13 * s(93.3, 483202.02) + 0.28 * s(228.2, 960400.89)
            - 0.28 * s(318.3, 6003.15) - 0.17 * s(217.6, -407332.21))
    par = (0.9508 + 0.0518 * c(135.0, 477198.87) + 0.0095 * c(259.3, -413335.36)
           + 0.0078 * c(235.7, 890534.22) + 0.0028 * c(269.9, 954397.74))
    return lam, beta, par

def moon_alt(ts, lat, lon):
    d = _days(ts)
    lam, beta, par = _moon_ecl(d)
    ra, dec = _eq(lam, beta, d)
    a = _alt(ra, dec, lat, lon, d)
    return a - par * math.cos(a * RAD)              # topocentric (parallax)

def moon_phase(ts):
    """(illuminated fraction 0..1, waxing?)"""
    d = _days(ts)
    lam, beta, _ = _moon_ecl(d)
    el = (lam - _sun_ecl(d)) % 360
    psi = math.acos(math.cos(beta * RAD) * math.cos(el * RAD))
    return (1 - math.cos(psi)) / 2, el < 180


# ---------------------------------------------------------------- reading the logs
# ---------------------------------------------------------------- Skyfield (JPL DE421)
EPHEM = "de421.bsp"
_sky = {"ok": False, "why": "not loaded yet"}
_sky_lock = threading.Lock()

def init_skyfield(data_dir, download=True):
    """Load DE421: a de421.bsp in data_dir first, then the copy in the skyfield-data package,
    then (if allowed) download it from JPL into data_dir. Returns a short status string."""
    try:
        from skyfield.api import Loader, wgs84
        from skyfield import almanac
    except ImportError:
        _sky.update(ok=False, why="Skyfield isn't installed")
        return backend()
    path = os.path.join(data_dir, EPHEM)
    if not os.path.exists(path):
        try:
            from skyfield_data import get_skyfield_data_path
            p = os.path.join(get_skyfield_data_path(), EPHEM)
            if os.path.exists(p):
                path = p
        except ImportError:
            pass
    try:
        if os.path.exists(path):
            load = Loader(os.path.dirname(path), verbose=False)
        elif download:
            load = Loader(data_dir, verbose=False)
            load.download(EPHEM)
        else:
            raise OSError("no de421.bsp")
        eph = load(EPHEM)
        ts = load.timescale(builtin=True)
    except Exception as e:                 # missing file, failed download, corrupt file
        _sky.update(ok=False, why=f"DE421 not available ({e})")
        return backend()
    with _sky_lock:
        _sky.update(ok=True, why="", eph=eph, ts=ts, wgs84=wgs84, almanac=almanac,
                    earth=eph["earth"], sun=eph["sun"], moon=eph["moon"], path=path)
    return backend()

def backend():
    return "JPL DE421 (Skyfield)" if _sky["ok"] else f"built-in formulas ({_sky['why']})"

def _sky_time(times):
    """Unix times -> Skyfield Time. Unix time skips leap seconds, so split it into whole days
    plus seconds of the day (passing raw seconds would add the 27 leap seconds since 1972)."""
    import numpy as np
    t = np.asarray(times, dtype=float)
    days = np.floor(t / 86400.0)
    return _sky["ts"].utc(1970, 1, 1 + days, 0, 0, t - days * 86400.0)

def _sky_alts(times, lat, lon):
    """Sun and Moon true altitudes (degrees, no refraction) for an array of Unix times."""
    import numpy as np
    k = _sky
    t = _sky_time(times)
    obs = (k["earth"] + k["wgs84"].latlon(lat, lon)).at(t)
    sa = obs.observe(k["sun"]).apparent().altaz()[0].degrees
    ma = obs.observe(k["moon"]).apparent().altaz()[0].degrees
    return np.atleast_1d(sa), np.atleast_1d(ma)

def sky_alts(times, lat, lon):
    """Altitudes for many times. With Skyfield it samples every 5 minutes and interpolates
    (error about 0.01 degree), which keeps a year of nights quick on the board."""
    if not times:
        return [], []
    if not _sky["ok"]:
        return [sun_alt(t, lat, lon) for t in times], [moon_alt(t, lat, lon) for t in times]
    import numpy as np
    t = np.asarray(times, dtype=float)
    grid = np.arange(t.min() - 300, t.max() + 600, 300.0)
    sa, ma = _sky_alts(grid, lat, lon)
    return np.interp(t, grid, sa).tolist(), np.interp(t, grid, ma).tolist()

def moon_illum(ts):
    """(illuminated fraction 0..1, waxing?) from DE421 when loaded, else the formulas."""
    if not _sky["ok"]:
        return moon_phase(ts)
    k = _sky
    t = _sky_time(float(ts))
    frac = float(k["almanac"].fraction_illuminated(k["eph"], "moon", t))
    waxing = float(k["almanac"].moon_phase(k["eph"], t).degrees) < 180.0
    return frac, waxing


def _f(x):
    try:
        return float(x) if x not in (None, "") else None
    except ValueError:
        return None

def read_rows(path, to_mpsas):
    """Rows of one nightly file; mpsas recomputed from raw_norm with today's calibration so
    nights logged before a calibration change stay comparable."""
    out, late = {}, time.time() + 120     # a row stamped in the future was misdated
    with open(path, newline="", errors="replace") as f:
        # drop NUL bytes: a power cut can leave zeros before the next appended row
        for row in csv.DictReader(line.replace("\0", "") for line in f):
            try:
                t = datetime.fromisoformat(row["utc"].replace("Z", "+00:00")).timestamp() + 30
            except (KeyError, ValueError, AttributeError):
                continue
            if t > late:
                continue
            rn = _f(row.get("raw_norm"))
            m = to_mpsas(rn) if rn is not None else _f(row.get("mpsas"))
            out[round(t)] = {"t": t, "mpsas": m, "logged_mpsas": _f(row.get("mpsas")),
                        "temp_c": _f(row.get("temp_c")), "rh": _f(row.get("rh")),
                        "lat": _f(row.get("gps_lat")), "lon": _f(row.get("gps_lon")),
                        "alt": _f(row.get("gps_alt_m")), "sats": _f(row.get("gps_sats")),
                        "hdop": _f(row.get("gps_hdop"))}
    # one row per minute, in time order: if the clock was ever misread the same minute can
    # appear twice or out of order; the row written last is the one kept
    return [out[k] for k in sorted(out)]

def _site(rows, fallback):
    lat = [r["lat"] for r in rows if r["lat"] is not None]
    lon = [r["lon"] for r in rows if r["lon"] is not None]
    if lat and lon:
        return statistics.fmean(lat), statistics.fmean(lon)
    return fallback if fallback and None not in fallback else None

def _pct(v, p):
    v = sorted(v)
    if not v:
        return None
    k = (len(v) - 1) * p
    i = int(k)
    return v[i] + (v[min(i + 1, len(v) - 1)] - v[i]) * (k - i)

def _r(x, n):
    return None if x is None else round(x, n)

def annotate(rows, site):
    if not site:
        for r in rows:
            r["sun_alt"] = r["moon_alt"] = None
        return rows
    sa, ma = sky_alts([r["t"] for r in rows], *site)
    for r, s, m in zip(rows, sa, ma):
        r["sun_alt"], r["moon_alt"] = round(s, 1), round(m, 1)
    return rows

def gps_stats(rows):
    g = [r for r in rows if r["lat"] is not None and r["lon"] is not None]
    if not g:
        return {"fix_rows": 0}
    lat0 = statistics.fmean(r["lat"] for r in g)
    lon0 = statistics.fmean(r["lon"] for r in g)
    k = math.cos(lat0 * RAD)
    e = [(r["lon"] - lon0) * M_PER_DEG * k for r in g]
    n = [(r["lat"] - lat0) * M_PER_DEG for r in g]
    alts = [r["alt"] for r in g if r["alt"] is not None]
    sats = [r["sats"] for r in g if r["sats"] is not None]
    hd = [r["hdop"] for r in g if r["hdop"] is not None]
    sd = lambda v: statistics.pstdev(v) if len(v) > 1 else 0.0
    return {"fix_rows": len(g), "lat": round(lat0, 7), "lon": round(lon0, 7),
            "alt_m": _r(statistics.fmean(alts), 2) if alts else None,
            "h_spread_m": round(math.sqrt(sd(e) ** 2 + sd(n) ** 2), 2),
            "alt_spread_m": round(sd(alts), 2) if alts else None,
            "sats": _r(statistics.fmean(sats), 1) if sats else None,
            "hdop": _r(statistics.fmean(hd), 2) if hd else None}

def summarize(night, path, to_mpsas, fallback_site):
    rows = read_rows(path, to_mpsas)
    site = _site(rows, fallback_site)
    annotate(rows, site)
    if site:
        dark = [r for r in rows if r["sun_alt"] is not None and r["sun_alt"] < DARK_SUN_ALT]
        moonless = [r for r in dark if r["moon_alt"] < 0]
    else:
        dark, moonless = rows, []
    dm = [r["mpsas"] for r in dark if r["mpsas"] is not None]
    mm = [r["mpsas"] for r in moonless if r["mpsas"] is not None]
    tc = [r["temp_c"] for r in (dark or rows) if r["temp_c"] is not None]
    ta = [r["temp_c"] for r in rows if r["temp_c"] is not None]       # the whole noon-to-noon day
    rh = [r["rh"] for r in (dark or rows) if r["rh"] is not None]
    # Moon at local midnight of this night (solar time when we know the longitude)
    y, mo, da = map(int, night.split("-"))
    midnight = datetime(y, mo, da, tzinfo=timezone.utc).timestamp() + 86400
    midnight -= (site[1] / 15.0 * 3600) if site else 0
    illum, waxing = moon_illum(midnight)
    return {"night": night, "rows": len(rows), "site_known": bool(site),
            "dark_hours": round(len(dark) / 60, 2) if site else None,
            "moonless_hours": round(len(moonless) / 60, 2) if site else None,
            "sqm_dark_median": _r(statistics.median(dm), 3) if dm else None,
            "sqm_moonless_median": _r(statistics.median(mm), 3) if mm else None,
            "sqm_best": _r(_pct(dm, 0.95), 3) if dm else None,
            "moon_illum": round(illum, 3), "moon_waxing": waxing,
            "temp_c": _r(statistics.fmean(tc), 2) if tc else None,
            "temp_min_c": _r(min(ta), 2) if ta else None, "temp_max_c": _r(max(ta), 2) if ta else None,
            "temp_mean_c": _r(statistics.fmean(ta), 2) if ta else None,
            "rh": _r(statistics.fmean(rh), 1) if rh else None,
            "gps": gps_stats(rows)}

def series(path, to_mpsas, fallback_site):
    rows = read_rows(path, to_mpsas)
    site = _site(rows, fallback_site)
    annotate(rows, site)
    for r in rows:
        r["t"] = round(r["t"])
        for k in ("mpsas", "logged_mpsas"):
            r[k] = _r(r[k], 3)
    return {"site": list(site) if site else None, "rows": rows, "gps": gps_stats(rows)}
