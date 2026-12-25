"""Nearby weather from Open-Meteo (free, no API key), so the meter can tell rain from dew.

The humidity sensor can't tell whether the air is near saturation because dew is forming or
because it's raining. This asks Open-Meteo once an hour for the current weather and the last
six hours of precipitation at the meter's location, plus the wind at 250 hPa (the jet stream,
a rough guide to seeing) and, from Open-Meteo's air-quality service, the US AQI, fine particles
and aerosol optical depth (haze, smoke and dust: sky transparency). Open-Meteo blends weather
models with recent observations (radar-based nowcasts in North America), so it can miss a light local shower, but
it reliably knows rain that has fallen over the area.

For the clear-sky alert it also keeps the last 30 hours of cloud cover (to pick last night's
clear hours for the Bortle estimate) and asks 7Timer! (free, no key, 3-hourly) for its
astronomical seeing and transparency forecast.

The location is rounded to 0.01 degrees (about 1 km) before it is sent. Turn the lookup off
with POST /api/settings/weather {"enabled": false}.
"""
import json, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

URL = "https://api.open-meteo.com/v1/forecast"
AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
ASTRO_URL = "https://www.7timer.info/bin/api.pl"
ASTRO_POLL_S = 3 * 3600   # 7Timer updates its run every 6 h; 3-hourly steps
PAST_CLOUD_H = 30         # hours of past cloud cover kept: covers last night from an afternoon check
JET_AHEAD_H = 12          # hours of the upper-air forecast to look ahead (tonight)
FORECAST_H = 30           # hourly forecast fetched: covers tonight from an afternoon check
POLL_S = 3600             # once an hour
RETRY_S = 120             # after a failure
MAX_AGE_S = 2.5 * 3600    # older than this (two missed lookups) and the answer isn't trusted
RAIN_NOW_MM = 0.1         # precipitation in the last 15 minutes that counts as "raining"
RAIN_HOUR_MM = 0.2        # an hour with at least this much counts as "it rained"
PAST_H = 6

# WMO weather codes as Open-Meteo reports them
_CODES = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
          51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
          61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
          71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
          80: "light showers", 81: "showers", 82: "heavy showers", 85: "snow showers", 86: "heavy snow showers",
          95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with hail"}
WET = set(range(51, 68)) | {80, 81, 82, 95, 96, 99}
SNOW = {71, 73, 75, 77, 85, 86}
FOG = {45, 48}

KMH_PER_KN = 1.852

def jet_rating(kn):
    """Rough seeing guide from the 250 hPa (jet stream, ~10 km) wind: strong winds aloft
    mean turbulent air and a blurry, boiling image. A rule of thumb, not a seeing forecast."""
    if kn is None:
        return None
    return "good" if kn < 40 else "fair" if kn < 80 else "poor"

def aqi_rating(a):
    """US EPA AQI categories."""
    if a is None:
        return None
    return ("good" if a <= 50 else "moderate" if a <= 100 else "unhealthy for sensitive groups" if a <= 150
            else "unhealthy" if a <= 200 else "very unhealthy" if a <= 300 else "hazardous")

def aod_rating(v):
    """Aerosol optical depth at 550 nm: how much haze, smoke and dust dim the sky (transparency)."""
    if v is None:
        return None
    return "excellent" if v < 0.1 else "good" if v < 0.2 else "hazy" if v < 0.4 else "very hazy"


def time_zone(lat, lon):
    """IANA time zone name (e.g. "America/New_York") for a place, from Open-Meteo's time zone lookup."""
    q = urllib.parse.urlencode({"latitude": round(lat, 2), "longitude": round(lon, 2), "timezone": "auto",
                                "current": "weather_code", "forecast_days": 1})
    req = urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": "sqm-meter"})
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.load(r)
    tz = d.get("timezone")
    if not tz or tz in ("GMT", "UTC"):
        raise ValueError("no time zone for that place")
    return tz


_POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]

def compass(deg):
    """Wind direction (degrees the wind blows FROM) as a 16-point compass name."""
    return None if deg is None else _POINTS[int((deg % 360) / 22.5 + 0.5) % 16]


class Weather:
    def __init__(self, site, enabled, now=time.time):
        """site() -> (lat, lon, source) or None; enabled() -> bool; now() -> wall-clock seconds."""
        self.site, self.enabled, self.now = site, enabled, now
        self.lock = threading.Lock()
        self.data, self.error, self.fetched, self.key = None, None, 0.0, None
        self.aq, self.aq_error, self.aq_fetched = None, None, 0.0
        self.astro, self.astro_error, self.astro_fetched = None, None, 0.0
        self.wake = threading.Event()

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def refresh(self):
        self.wake.set()

    def _loop(self):
        time.sleep(20)                      # let GPS / settings settle after start-up
        while True:
            wait = POLL_S
            if self.enabled():
                try:
                    self._fetch()
                except Exception as e:      # never let the network take the app down
                    with self.lock:
                        self.error = f"{type(e).__name__}: {e}"
                    wait = RETRY_S
                try:
                    self._fetch_aq()
                except Exception as e:      # air quality is a separate service: its own error
                    with self.lock:
                        self.aq_error = f"{type(e).__name__}: {e}"
                    wait = RETRY_S
                if self.now() - self.astro_fetched > ASTRO_POLL_S:
                    try:
                        self._fetch_astro()
                    except Exception as e:  # 7Timer is slow or down now and then: keep the rest
                        with self.lock:
                            self.astro_error = f"{type(e).__name__}: {e}"
            self.wake.wait(wait)
            self.wake.clear()

    def _fetch(self):
        s = self.site()
        if not s:
            with self.lock:
                self.error = "no location yet"
            return
        lat, lon = round(s[0], 2), round(s[1], 2)
        def get(hourly):
            q = urllib.parse.urlencode({
                "latitude": lat, "longitude": lon,
                "current": "precipitation,rain,showers,snowfall,weather_code,cloud_cover,"
                           "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
                "wind_speed_unit": "kmh", "hourly": hourly,
                "past_hours": PAST_CLOUD_H, "forecast_hours": FORECAST_H,
                "timezone": "GMT", "timeformat": "unixtime"})
            req = urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": "sqm-meter"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.load(r)
        try:
            d = get("precipitation,cloud_cover,cloud_cover_low,cloud_cover_mid,cloud_cover_high,"
                    "wind_speed_250hPa,wind_direction_250hPa")
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
            d = get("precipitation,cloud_cover")   # upper-air wind refused here: keep the rest working
        cur, hr = d["current"], d.get("hourly", {})
        now = self.now()
        # hourly values are the total for the hour *ending* at that time; keep the finished hours
        hours = [(t, p or 0.0) for t, p in zip(hr.get("time", []), hr.get("precipitation", []))
                 if t <= now + 300 and t > now - PAST_H * 3600 - 300]
        wet_hours = [t for t, p in hours if p >= RAIN_HOUR_MM]
        jet = [(t, v, dr) for t, v, dr in zip(hr.get("time", []), hr.get("wind_speed_250hPa", []),
                                              hr.get("wind_direction_250hPa", [])) if v is not None]
        jet_now = min(jet, key=lambda x: abs(x[0] - now), default=None)
        ahead = [v for t, v, _ in jet if now - 1800 <= t <= now + JET_AHEAD_H * 3600]
        with self.lock:
            self.data = {"t_obs": cur.get("time"), "code": cur.get("weather_code"),
                         "precip_mm": cur.get("precipitation"), "snow_cm": cur.get("snowfall"),
                         "cloud_cover": cur.get("cloud_cover"),
                         "wind_kmh": cur.get("wind_speed_10m"), "gust_kmh": cur.get("wind_gusts_10m"),
                         "wind_dir": cur.get("wind_direction_10m"),
                         "past_mm": round(sum(p for _, p in hours), 2),
                         "last_wet_t": max(wet_hours) if wet_hours else None,
                         "jet_kmh": jet_now[1] if jet_now else None, "jet_dir": jet_now[2] if jet_now else None,
                         "jet_max_kmh": max(ahead) if ahead else None,
                         "jet_hours": [(t, v) for t, v, _ in jet if t > now - 3600],
                         "past_clouds": [(t, c) for t, c in zip(hr.get("time", []), hr.get("cloud_cover", []))
                                         if c is not None and now - PAST_CLOUD_H * 3600 < t <= now + 300],
                         "clouds": [(t, c, lo, mi, hi) for t, c, lo, mi, hi in zip(
                             hr.get("time", []), hr.get("cloud_cover", []), hr.get("cloud_cover_low") or [None] * 99,
                             hr.get("cloud_cover_mid") or [None] * 99, hr.get("cloud_cover_high") or [None] * 99)
                             if t > now - 3600],
                         "lat": lat, "lon": lon}
            self.fetched, self.error = now, None

    def _fetch_aq(self):
        s = self.site()
        if not s:
            return
        q = urllib.parse.urlencode({
            "latitude": round(s[0], 2), "longitude": round(s[1], 2),
            "current": "us_aqi,pm2_5,pm10,aerosol_optical_depth,dust",
            "timezone": "GMT", "timeformat": "unixtime"})
        req = urllib.request.Request(f"{AQ_URL}?{q}", headers={"User-Agent": "sqm-meter"})
        with urllib.request.urlopen(req, timeout=10) as r:
            cur = json.load(r)["current"]
        with self.lock:
            self.aq = {"aqi": cur.get("us_aqi"), "pm2_5": cur.get("pm2_5"), "pm10": cur.get("pm10"),
                       "aod": cur.get("aerosol_optical_depth"), "dust": cur.get("dust")}
            self.aq_fetched, self.aq_error = self.now(), None

    def _fetch_astro(self):
        s = self.site()
        if not s:
            return
        q = urllib.parse.urlencode({"lon": round(s[1], 2), "lat": round(s[0], 2),
                                    "product": "astro", "output": "json"})
        req = urllib.request.Request(f"{ASTRO_URL}?{q}", headers={"User-Agent": "sqm-meter"})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.load(r)
        init = datetime.strptime(str(d["init"]), "%Y%m%d%H").replace(tzinfo=timezone.utc).timestamp()
        ok = lambda v: isinstance(v, int) and 1 <= v <= 8
        rows = [(init + p["timepoint"] * 3600, p.get("seeing"), p.get("transparency"))
                for p in d.get("dataseries", []) if isinstance(p.get("timepoint"), int)]
        rows = [(t, se if ok(se) else None, tr if ok(tr) else None) for t, se, tr in rows]
        with self.lock:
            self.astro = rows
            self.astro_fetched, self.astro_error = self.now(), None

    def astro_forecast(self):
        """[(t, seeing 1-8, transparency 1-8)] from 7Timer, or [] when unknown or old."""
        if not self.enabled():
            return []
        with self.lock:
            a, t = self.astro, self.astro_fetched
        return list(a or []) if a and self.now() - t <= ASTRO_POLL_S * 2 + 3600 else []

    def astro_status(self):
        with self.lock:
            return None if self.astro else (self.astro_error or "waiting for the first 7Timer lookup")

    def past_clouds(self):
        """[(t, cloud %)] for the last 30 hours, or [] when unknown or old."""
        if not self.enabled():
            return []
        with self.lock:
            d, fetched = self.data, self.fetched
        if not d or self.now() - fetched > MAX_AGE_S:
            return []
        return list(d.get("past_clouds") or [])

    def jet_hours(self):
        """[(t, 250 hPa wind km/h)] hourly ahead, or []."""
        if not self.enabled():
            return []
        with self.lock:
            d, fetched = self.data, self.fetched
        if not d or self.now() - fetched > MAX_AGE_S:
            return []
        return list(d.get("jet_hours") or [])

    def cloud_status(self):
        """Why there's no cloud forecast, in words (None when there is one)."""
        if not self.enabled():
            return "turn on 'Check nearby weather online' (Backup location and time card)"
        with self.lock:
            d, err, fetched = self.data, self.error, self.fetched
        if err:
            return f"Open-Meteo lookup failed: {err} (retrying every {RETRY_S // 60} min)"
        if not d:
            return "waiting for the first Open-Meteo lookup (about 20 s after the app starts)"
        if self.now() - fetched > MAX_AGE_S:
            return f"last Open-Meteo lookup was {(self.now() - fetched) / 3600:.1f} h ago"
        if not d.get("clouds"):
            return "Open-Meteo's reply had no hourly cloud cover"
        return None

    def cloud_forecast(self):
        """[(t, total %, low, mid, high)] hourly from the last lookup, or [] when unknown/old."""
        if not self.enabled():
            return []
        with self.lock:
            d, fetched = self.data, self.fetched
        if not d or self.now() - fetched > MAX_AGE_S:
            return []
        return list(d.get("clouds") or [])

    def view(self):
        """What the rest of the app uses. 'known' is False when the answer is missing or too old."""
        if not self.enabled():
            return {"enabled": False, "known": False}
        with self.lock:
            d, err, fetched = self.data, self.error, self.fetched
            aq, aq_err, aq_t = self.aq, self.aq_error, self.aq_fetched
        now = self.now()
        kn = lambda v: None if v is None else round(v / KMH_PER_KN)
        air = ({"known": now - aq_t <= MAX_AGE_S, "age_s": round(now - aq_t), "error": aq_err,
                "us_aqi": aq["aqi"], "aqi_rating": aqi_rating(aq["aqi"]),
                "pm2_5": aq["pm2_5"], "pm10": aq["pm10"], "dust": aq["dust"],
                "aod": aq["aod"], "aod_rating": aod_rating(aq["aod"])}
               if aq else {"known": False, "error": aq_err or "waiting for the first lookup"})
        if not d:
            return {"enabled": True, "known": False, "error": err or "waiting for the first lookup", "air": air}
        age = now - fetched
        code = d["code"]
        p = d["precip_mm"] or 0.0
        snowing = code in SNOW or (d["snow_cm"] or 0) > 0
        raining = not snowing and (code in WET or p >= RAIN_NOW_MM)
        since = None if d["last_wet_t"] is None else max(0.0, (now - d["last_wet_t"]) / 3600)
        return {"enabled": True, "known": age <= MAX_AGE_S, "source": "Open-Meteo",
                "age_s": round(age), "error": err,
                "code": code, "description": _CODES.get(code, "unknown"),
                "raining": raining, "snowing": snowing, "fog": code in FOG,
                "precip_15min_mm": p, "precip_6h_mm": d["past_mm"],
                "rained_recently": raining or since is not None,
                "hours_since_rain": None if raining else (round(since, 1) if since is not None else None),
                "cloud_cover": d["cloud_cover"],
                "wind_kmh": d.get("wind_kmh"), "wind_gust_kmh": d.get("gust_kmh"),
                "wind_dir_deg": d.get("wind_dir"), "wind_from": compass(d.get("wind_dir")),
                "jet_kn": kn(d.get("jet_kmh")), "jet_from": compass(d.get("jet_dir")),
                "jet_max_12h_kn": kn(d.get("jet_max_kmh")),
                "jet_seeing": jet_rating(kn(d.get("jet_kmh"))),
                "air": air}
