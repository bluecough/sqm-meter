"""Telescope motion from the accelerometer (LSM9DS1; or a Modulino Movement's LSM6DSOX, or a
Qwiic LIS3DH / LIS2DH12 / ADXL343).

The sketch samples at 50 Hz and sends one summary a second: the mean acceleration (gravity, so
which way is up), its spread (vibration), the biggest jolt, zero crossings of the largest
vibration (its frequency) and, with the LSM9DS1, the turn rate and the magnetic field.

From those this works out:
  * where the meter points: altitude from gravity alone; azimuth from the compass once it has
    learned how the magnetometer sits (below) and, for true north, once you align it
  * what the telescope is doing: still, slewing (with the angle, time and top speed of each
    slew), settling (how long the vibration takes to die away after a slew or a knock),
    vibrating (wind) or bumped
  * slow drift of the altitude while still, which shows tracking
  * whether the sky meter is looking at the zenith, so readings taken while it's aimed lower
    or moving are flagged and kept out of the night statistics

Pointing axis: on the daughter board the LSM9DS1 lies flat, so its +Z is the meter's view
direction. For a Qwiic board mounted any other way, or to measure the telescope's own pointing
when the meter rides on it at an angle, press "Set zenith" with the telescope pointing straight
up: the measured up direction becomes the pointing axis.

Compass: the LSM9DS1's magnetometer axes aren't the accelerometer's, and a steel mount bends
the field. While the telescope moves between targets the app keeps up to 40 still readings at
different orientations, fits the hard-iron offset when they cover enough of the sky, and picks
the axis mapping (one of eight rotations) that keeps the field's dip angle the same at every
orientation, as it must be. Until then, and within 5 degrees of the zenith, there's no azimuth.
Magnetic azimuth is a few degrees off true north (declination) and steel nearby moves it more;
"Align azimuth" with a known target sets the offset. Treat it as a rough guide.
"""
import math
import statistics
from collections import deque

DEG = math.pi / 180
SLEW_GYRO_DPS = 0.4        # mean turn rate that counts as moving
SLEW_PEAK_DPS = 1.5        # or a peak above this within the second
SLEW_TILT_DPS = 0.25       # accelerometer-only: altitude changing faster than this
END_QUIET_S = 2            # still for this long ends a slew
SETTLE_QUIET_S = 3         # vibration below the still level this long = settled
SETTLE_GIVE_UP_S = 120
ZENITH_MIN_ALT = 75.0      # the meter counts as looking at the zenith above this
MAG_SAMPLES = 40
MAG_MIN_SEP = 8.0          # degrees between kept compass samples
SIDEREAL_ARCSEC_S = 15.04
TRACK_STEP_S = 15          # pointing kept for the 3D view: one point every 15 s ...
TRACK_KEEP = 120           # ... for the last 30 minutes

# magnetometer -> accelerometer axis mappings: (swap x/y, sign x, sign y, sign z); rotations only
MAPS = [(sw, sx, sy, sz) for sw in (False, True) for sx in (1, -1) for sy in (1, -1) for sz in (1, -1)
        if (-1 if sw else 1) * sx * sy * sz == 1]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _norm(a):
    n = math.sqrt(_dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n) if n > 0 else None


def _angle(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, _dot(a, b)))))


def _f(x):
    try:
        return float(x) if x not in ("", None) else None
    except ValueError:
        return None


def parse(line):
    """The sketch's CSV line -> dict, or None when it doesn't parse."""
    p = str(line).split(",")
    if len(p) < 17:
        return None
    v = [_f(x) for x in p[1:17]]
    if None in v[:9]:
        return None
    g = v[9:12] if None not in v[9:13] else None
    m = v[13:16] if None not in v[13:16] and not any(math.isnan(x) for x in v[13:16]) else None
    return {"kind": p[0], "n": int(v[0]), "a": tuple(v[1:4]), "sd": tuple(v[4:7]), "peak": v[7],
            "cross": v[8], "g": tuple(g) if g else None, "gmax": v[12] if g else None,
            "m": tuple(m) if m else None}


def map_mag(m, idx):
    sw, sx, sy, sz = MAPS[idx]
    x, y = (m[1], m[0]) if sw else (m[0], m[1])
    return (sx * x, sy * y, sz * m[2])


def _solve4(A, b):
    """Gaussian elimination for a 4x4 system; None when singular."""
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(4):
        piv = max(range(c, 4), key=lambda r: abs(M[r][c]))
        if abs(M[piv][c]) < 1e-9:
            return None
        M[c], M[piv] = M[piv], M[c]
        for r in range(4):
            if r != c:
                f = M[r][c] / M[c][c]
                for k in range(c, 5):
                    M[r][k] -= f * M[c][k]
    return [M[i][4] / M[i][i] for i in range(4)]


def sphere_center(pts):
    """Least-squares centre of points on a sphere (the hard-iron offset)."""
    A = [[0.0] * 4 for _ in range(4)]
    b = [0.0] * 4
    for x, y, z in pts:
        row = (2 * x, 2 * y, 2 * z, 1.0)
        rhs = x * x + y * y + z * z
        for i in range(4):
            b[i] += row[i] * rhs
            for j in range(4):
                A[i][j] += row[i] * row[j]
    s = _solve4(A, b)
    return tuple(s[:3]) if s else None


def learn_compass(samples, north=True):
    """samples: [(up, m_raw)]. north: the site is in the northern hemisphere, where the field
    dips downward (that settles the one mapping the dip test alone can't). Returns
    {"map", "center", "dip_sd", "dip", ...} or None while it can't tell yet."""
    if len(samples) < 6:
        return None
    ups = [u for u, _ in samples]
    spread = max(_angle(a, b) for i, a in enumerate(ups) for b in ups[i + 1:])
    if spread < 25:
        return None
    dirs = [_norm(m) for _, m in samples]
    mspread = max(_angle(a, b) for i, a in enumerate(dirs) for b in dirs[i + 1:] if a and b)
    centers = [(0.0, 0.0, 0.0)]
    if len(samples) >= 8 and mspread >= 60:           # enough of the sphere to fit the hard-iron offset
        c = sphere_center([m for _, m in samples])
        r = [math.dist(m, c) for _, m in samples] if c else []
        if c and r and statistics.pstdev(r) < 0.1 * statistics.fmean(r) and 15 < statistics.fmean(r) < 120 \
                and math.dist(c, (0, 0, 0)) < 300:
            centers.append(c)
    best_all = None
    for center in centers:
        scores = []
        for idx in range(len(MAPS)):
            dips = []
            for u, m in samples:
                bv = _norm(map_mag((m[0] - center[0], m[1] - center[1], m[2] - center[2]), idx))
                if bv:
                    dips.append(math.degrees(math.asin(max(-1.0, min(1.0, -_dot(bv, u))))))
            if len(dips) >= 6:
                scores.append((statistics.pstdev(dips), statistics.fmean(dips), idx))
        if len(scores) < 2:
            continue
        side = [x for x in scores if (x[1] > 0) == bool(north)]
        if len(side) >= 2:
            scores = side
        scores.sort()
        if best_all is None or scores[0][0] < best_all[0][0][0]:
            best_all = (scores, center)
    if not best_all:
        return None
    scores, center = best_all
    best, second = scores[0], scores[1]
    if best[0] > 4.0 or best[0] > 0.6 * second[0]:
        return None
    return {"map": best[2], "center": [round(c, 2) for c in center], "dip_sd": round(best[0], 2),
            "dip": round(best[1], 1), "samples": len(samples), "spread_deg": round(spread),
            "hard_iron": center != (0.0, 0.0, 0.0)}


def altaz_to_radec(alt, az, lat, lst_deg):
    """Apparent RA / Dec (degrees) of a point at altitude / azimuth (north = 0, east = 90)."""
    a, A, phi = alt * DEG, az * DEG, lat * DEG
    sd = math.sin(a) * math.sin(phi) + math.cos(a) * math.cos(phi) * math.cos(A)
    dec = math.asin(max(-1.0, min(1.0, sd)))
    y = -math.sin(A) * math.cos(a)
    x = math.cos(phi) * math.sin(a) - math.sin(phi) * math.cos(a) * math.cos(A)
    ha = math.atan2(y, x)
    return ((lst_deg - math.degrees(ha)) % 360.0, math.degrees(dec))


class Motion:
    """Call feed() and the views with the app's lock held. cfg is settings["motion"]."""

    def __init__(self):
        self.last = None
        self.kind = None
        self.t = None
        self.state = None
        self.state_since = None
        self.quiet = 0                     # seconds in a row without motion / vibration
        self.slew = None                   # slew in progress
        self.settle = None                 # {"since", "event"} after a slew or bump
        self.events = deque(maxlen=40)
        self.floor = None                  # vibration noise floor, mg
        self.gbias = None
        self.alt_hist = deque(maxlen=900)  # (t, alt) while still, for drift
        self.prev_u = None
        self.prev_alt = None
        self.prev_az = None
        self.mag_samples = deque(maxlen=MAG_SAMPLES)
        self.mag_try = 0
        self.accs = {}                     # unix minute -> sums for the log row
        self.cur = {}
        self.track = deque(maxlen=TRACK_KEEP)  # (t, alt, az or None) for the 3D view

    # ------------------------------------------------------------ geometry
    @staticmethod
    def axis(cfg):
        p = cfg.get("axis") if cfg else None
        return tuple(p) if isinstance(p, (list, tuple)) and len(p) == 3 else (0.0, 0.0, 1.0)

    def azimuth(self, u, m, cfg):
        """(magnetic azimuth, field strength uT, dip) of the pointing axis, or (None, ...) ."""
        comp = (cfg or {}).get("compass")
        if not m or not comp:
            return None, None, None
        c = comp.get("center") or (0, 0, 0)
        bv = map_mag((m[0] - c[0], m[1] - c[1], m[2] - c[2]), comp["map"])
        strength = math.sqrt(_dot(bv, bv))
        b = _norm(bv)
        if not b:
            return None, None, None
        dip = math.degrees(math.asin(max(-1.0, min(1.0, -_dot(b, u)))))
        east = _norm(_cross(b, u))
        if not east:
            return None, strength, dip
        north = _cross(u, east)
        p = self.axis(cfg)
        if _dot(p, u) > math.sin(85 * DEG):           # straight up: no azimuth
            return None, strength, dip
        return math.degrees(math.atan2(_dot(p, east), _dot(p, north))) % 360.0, strength, dip

    # ------------------------------------------------------------ feed
    def feed(self, d, now, cfg):
        """One summary from the sketch. Returns (finished events, cfg changes or None)."""
        done, changes = [], None
        dt = min(5.0, now - self.t) if self.t else 1.0
        self.t, self.kind = now, d["kind"]
        a = d["a"]
        mag = math.sqrt(_dot(a, a))
        u = _norm(a)
        if not u or not 300 < mag < 3000:            # free fall or garbage: skip
            return done, None
        p = self.axis(cfg)
        alt = math.degrees(math.asin(max(-1.0, min(1.0, _dot(u, p)))))
        vib = math.sqrt(sum(s * s for s in d["sd"]))
        if self.floor is None:
            self.floor = max(0.3, vib)
        tilt_rate = _angle(u, self.prev_u) / dt if self.prev_u else 0.0
        pu, palt = self.prev_u or u, self.prev_alt if self.prev_alt is not None else alt
        self.prev_u, self.prev_alt = u, alt
        gyro = d["g"] is not None
        rate = 0.0
        if gyro:
            if self.gbias is None:
                self.gbias = list(d["g"])
            g = [d["g"][i] - self.gbias[i] for i in range(3)]
            rate = math.sqrt(sum(x * x for x in g))
            peak_rate = max(0.0, (d["gmax"] or 0) - math.sqrt(sum(x * x for x in self.gbias)))
            moving = rate > SLEW_GYRO_DPS or peak_rate > SLEW_PEAK_DPS or tilt_rate > 2 * SLEW_TILT_DPS
        else:
            moving = tilt_rate > SLEW_TILT_DPS
            rate = tilt_rate
        still_thr = max(2.5, 3.0 * self.floor)
        bump_thr = max(20.0, 8.0 * self.floor)
        quiet = not moving and vib < still_thr
        # learn the noise floor and the gyro's zero while nothing happens
        if quiet:
            self.floor += (min(vib, self.floor * 1.5) - self.floor) * 0.02
            if gyro and rate < 0.3:
                self.gbias = [self.gbias[i] + (d["g"][i] - self.gbias[i]) * 0.05 for i in range(3)]
        az, strength, dip = self.azimuth(u, d["m"], cfg)
        if az is not None and cfg.get("az_offset") is not None:
            az_true = (az + cfg["az_offset"]) % 360.0
        else:
            az_true = None

        # state machine
        bumped = False
        if moving:
            if not self.slew:
                self.slew = {"kind": "slew", "t": now - dt, "u0": pu, "alt0": palt,
                             "az0": self.prev_az,
                             "angle": 0.0, "peak_dps": 0.0, "end_quiet": 0, "gs": [0.0, 0.0, 0.0], "gss": 0.0, "gn": 0}
                if self.settle:                      # a new slew before the last one settled
                    self.settle["event"]["settle_s"] = None
                    self.settle = None
            s = self.slew
            s["angle"] += rate * dt
            s["peak_dps"] = max(s["peak_dps"], rate, (d["gmax"] or 0) if gyro else 0)
            s["end_quiet"] = 0
            s["u1"], s["alt1"], s["az1"], s["t1"] = u, alt, (az_true if az_true is not None else az), now
            if gyro:
                for i in range(3):
                    s["gs"][i] += d["g"][i]
                s["gss"] += sum(x * x for x in d["g"]); s["gn"] += 1
                # a steady "turn" for 90 s with no tilt, no vibration and no compass change is the
                # gyro's zero drifting (it moves with temperature), not a slew: re-zero and forget it
                if now - s["t"] > 90 and s["gn"] >= 60 and _angle(s["u0"], u) < 0.5 and vib < still_thr:
                    mean = [x / s["gn"] for x in s["gs"]]
                    var = s["gss"] / s["gn"] - sum(x * x for x in mean)
                    if var < 0.05:
                        self.gbias = mean
                        self.slew = None
            self._set("slewing" if self.slew else "still", now)
        elif self.slew:
            s = self.slew
            s["end_quiet"] += 1
            if s["end_quiet"] >= END_QUIET_S:
                ev = {"kind": "slew", "t": round(s["t"]), "duration_s": round(s.get("t1", now) - s["t"], 1),
                      "angle_deg": round(s["angle"] if gyro else _angle(s["u0"], s.get("u1", u)), 1),
                      "peak_dps": round(s["peak_dps"], 2), "alt_from": round(s["alt0"], 1),
                      "alt_to": round(s.get("alt1", alt), 1),
                      "az_from": None if s["az0"] is None else round(s["az0"], 1),
                      "az_to": None if s.get("az1") is None else round(s["az1"], 1),
                      "settle_s": None, "settled": False, "measured_by": "gyro" if gyro else "tilt"}
                self.events.append(ev)
                self.slew = None
                self.settle = {"since": s.get("t1", now), "event": ev}
                self.quiet = 0
                self._set("settling", now)
        elif d["peak"] > bump_thr and not self.settle:     # ringing after a slew isn't a bump
            ev = {"kind": "bump", "t": round(now), "peak_mg": round(d["peak"], 1), "settle_s": None, "settled": False}
            self.events.append(ev)
            bumped = True
            self.settle = {"since": now - dt, "event": ev}
            self.quiet = 0
            self._set("settling", now)
        if self.settle and not self.slew:
            ev = self.settle["event"]
            if vib < still_thr and d["peak"] < bump_thr:
                self.quiet += 1
                if self.quiet >= SETTLE_QUIET_S:
                    ev["settle_s"] = round(max(0.0, now - (self.quiet - 1) * dt - self.settle["since"]), 1)
                    ev["settled"] = True
                    done.append(ev)
                    self.settle = None
            else:
                self.quiet = 0
                if now - self.settle["since"] > SETTLE_GIVE_UP_S:
                    ev["settle_s"] = None
                    done.append(ev)
                    self.settle = None
        if not self.slew and not self.settle:
            self._set("still" if vib < still_thr else "vibrating", now)
        if self.state == "still":
            self.alt_hist.append((now, alt))
        else:
            self.alt_hist.clear()

        # compass learning
        if d["m"] and self.state == "still" and now - self.state_since > 5:
            md = _norm(d["m"])
            if md and all(_angle(u, s[0]) >= MAG_MIN_SEP or _angle(md, _norm(s[1]) or md) >= 2 * MAG_MIN_SEP
                          for s in self.mag_samples):
                self.mag_samples.append((u, d["m"]))
                comp = learn_compass(list(self.mag_samples), north=(cfg or {}).get("_north", True))
                if comp:
                    old = (cfg or {}).get("compass") or {}
                    if old.get("map") != comp["map"] or old.get("center") != comp["center"] \
                            or old.get("samples") != comp["samples"]:
                        changes = {"compass": comp}

        freq = None
        if vib > max(3.0, 4 * self.floor) and d["cross"]:
            freq = d["cross"] / 2.0 / max(0.5, d["n"] * 0.02)
        self.cur = {"t": now, "alt": alt, "az": az, "az_true": az_true, "vib": vib, "peak": d["peak"],
                    "rate": rate if gyro else None, "tilt_rate": tilt_rate, "freq": freq,
                    "strength": strength, "dip": dip, "still_thr": still_thr, "bump_thr": bump_thr,
                    "gyro": gyro, "has_mag": d["m"] is not None, "u": u, "m": d["m"]}
        self.prev_az = az_true if az_true is not None else az
        azv = az_true if az_true is not None else az
        if not self.track or now - self.track[-1][0] >= TRACK_STEP_S or \
                (moving and now - self.track[-1][0] >= 3):     # denser while slewing
            self.track.append((now, round(alt, 2), round(azv, 1) if azv is not None else None))
        # per-minute log sums
        m = int(now // 60)
        acc = self.accs.setdefault(m, {"alt": 0.0, "n": 0, "ae": 0.0, "an": 0.0, "na": 0, "vib": 0.0,
                                       "moving": 0, "bumps": 0})
        acc["alt"] += alt; acc["n"] += 1; acc["vib"] += vib
        azv = az_true if az_true is not None else az
        if azv is not None:
            acc["ae"] += math.sin(azv * DEG); acc["an"] += math.cos(azv * DEG); acc["na"] += 1
        if moving:
            acc["moving"] += 1
        if bumped:
            acc["bumps"] += 1
        return done, changes

    def _set(self, st, now):
        if st != self.state:
            self.state, self.state_since = st, now
            if st != "settling":
                self.quiet = 0

    # ------------------------------------------------------------ outputs
    def drift(self):
        """Altitude drift while still, arcsec/s, from a straight-line fit over up to 15 min."""
        pts = list(self.alt_hist)
        if len(pts) < 60 or pts[-1][0] - pts[0][0] < 60:
            return None
        t0 = pts[0][0]
        xs = [t - t0 for t, _ in pts]
        ys = [a for _, a in pts]
        mx, my = statistics.fmean(xs), statistics.fmean(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0
        return slope * 3600.0

    def take_minute(self, minute):
        a = self.accs.pop(minute, None)
        for old in [m for m in self.accs if m < minute]:
            del self.accs[old]
        if not a or not a["n"]:
            return {}
        out = {"imu_alt_deg": round(a["alt"] / a["n"], 2), "imu_vib_mg": round(a["vib"] / a["n"], 2),
               "imu_moving_s": a["moving"], "imu_bumps": a["bumps"]}
        if a["na"]:
            out["imu_az_deg"] = round(math.degrees(math.atan2(a["ae"], a["an"])) % 360.0, 1)
        return out

    def has_minute(self, minute):
        return bool(self.accs.get(minute, {}).get("n"))

    def pointing(self, now):
        """{alt, zenith, moving} for flagging sky readings, or None without a fresh reading."""
        c = self.cur
        if not c or now - c["t"] > 10:
            return None
        return {"alt_deg": round(c["alt"], 1), "zenith": c["alt"] >= ZENITH_MIN_ALT,
                "moving": self.state in ("slewing",)}

    def view(self, now, cfg, site=None, lst_deg=None, track=False):
        c = self.cur
        if not c:
            return {"available": False}
        age = now - c["t"]
        out = {"available": True, "stale": age > 10, "age_s": round(age, 1), "sensor": self.kind,
               "gyro": c["gyro"], "compass": c["has_mag"], "state": self.state,
               "state_since": round(self.state_since) if self.state_since else None,
               "alt_deg": round(c["alt"], 2), "zenith_distance_deg": round(90 - c["alt"], 2),
               "aimed_at_zenith": c["alt"] >= ZENITH_MIN_ALT,
               "axis": list(self.axis(cfg)), "axis_set": bool(cfg.get("axis")),
               "vibration_mg": round(c["vib"], 2), "peak_mg": round(c["peak"], 1),
               "still_level_mg": round(c["still_thr"], 2), "bump_level_mg": round(c["bump_thr"], 1),
               "noise_floor_mg": round(self.floor, 2) if self.floor else None,
               "vibration_hz": round(c["freq"], 1) if c["freq"] else None,
               "turn_rate_dps": round(c["rate"], 3) if c["rate"] is not None else None,
               "tilt_rate_dps": round(c["tilt_rate"], 3)}
        comp = cfg.get("compass")
        out["compass_state"] = ("no magnetometer" if not c["has_mag"] else
                                "learning" if not comp else "aligned" if cfg.get("az_offset") is not None else "magnetic")
        out["compass_samples"] = len(self.mag_samples)
        out["compass_fit"] = comp
        out["az_magnetic_deg"] = round(c["az"], 1) if c["az"] is not None else None
        out["az_deg"] = round(c["az_true"], 1) if c["az_true"] is not None else None
        out["az_offset_deg"] = cfg.get("az_offset")
        out["field_ut"] = round(c["strength"], 1) if c["strength"] is not None else None
        out["dip_deg"] = round(c["dip"], 1) if c["dip"] is not None else None
        dr = self.drift()
        out["alt_drift_arcsec_s"] = round(dr, 2) if dr is not None else None
        out["tracking"] = None if dr is None else (0.7 <= abs(dr) <= 1.3 * SIDEREAL_ARCSEC_S)
        out["radec"] = None
        if c["az_true"] is not None and site and lst_deg is not None and c["alt"] < 85:
            ra, dec = altaz_to_radec(c["alt"], c["az_true"], site[0], lst_deg)
            out["radec"] = {"ra_deg": round(ra, 2), "ra_h": round(ra / 15, 4), "dec_deg": round(dec, 2)}
        if self.slew:
            s = self.slew
            out["slew"] = {"since": round(s["t"]), "angle_deg": round(s["angle"], 1), "peak_dps": round(s["peak_dps"], 2)}
        if self.settle:
            out["settling"] = {"since": round(self.settle["since"]), "cause": self.settle["event"]["kind"],
                               "for_s": round(now - self.settle["since"], 1)}
        evs = list(self.events)
        out["events"] = evs[-10:][::-1]
        settles = [e["settle_s"] for e in evs if e.get("settled") and e.get("settle_s") is not None]
        out["settle_median_s"] = round(statistics.median(settles), 1) if settles else None
        out["bumps_1h"] = sum(1 for e in evs if e["kind"] == "bump" and now - e["t"] < 3600)
        out["can_undo"] = bool(cfg.get("undo"))
        out["can_correct_az"] = c["az"] is not None
        if track:
            out["track"] = [[round(t), a, z] for t, a, z in self.track]
        return out

    # ------------------------------------------------------------ corrections
    def correct(self, cfg, alt=None, az=None):
        """The telescope really points at alt / az (either may be None) now: return the settings
        changes ({"axis": [...], "az_offset": ...}) that make the readings say so.

        Altitude: tilt the pointing axis towards (or away from) straight up, in the plane that holds
        the axis and the up direction, by the error. That keeps the axis a real direction on the
        meter, so the fix holds at other altitudes too (an offset added to the altitude wouldn't:
        it would go past 90 at the zenith). Azimuth: the alignment offset, as Align does."""
        c = self.cur
        if not c or c.get("u") is None:
            raise ValueError("no accelerometer reading yet")
        u, p, out = c["u"], self.axis(cfg), {}
        cfg = dict(cfg or {})
        if alt is not None:
            if not -30.0 <= alt <= 90.0:
                raise ValueError("altitude goes from -30 to 90 degrees")
            if alt >= 89.95:
                p2 = tuple(u)
            else:
                k = _cross(p, u)
                sk = math.sqrt(_dot(k, k))
                if sk < math.sin(2 * DEG):
                    raise ValueError("the meter reads straight up, so there's no telling which way it is off: "
                                     "point the telescope lower and correct there, or use Set zenith")
                k = tuple(x / sk for x in k)
                th = (alt - math.degrees(math.asin(max(-1.0, min(1.0, _dot(u, p)))))) * DEG
                kp = _cross(k, p)                      # Rodrigues; k is at right angles to p
                p2 = _norm(tuple(p[i] * math.cos(th) + kp[i] * math.sin(th) for i in range(3)))
            out["axis"] = [round(x, 5) for x in p2]
            cfg["axis"] = out["axis"]
        if az is not None:
            azm, _, _ = self.azimuth(u, c.get("m"), cfg)
            if azm is None:
                raise ValueError("no compass azimuth to correct: it needs the LSM9DS1's compass, done learning, "
                                 "and the telescope pointing lower than 85 degrees")
            out["az_offset"] = round(((az % 360.0) - azm + 180.0) % 360.0 - 180.0, 2)
        elif "axis" in out and cfg.get("az_offset") is not None and c.get("az_true") is not None:
            azm, _, _ = self.azimuth(u, c.get("m"), cfg)   # a new axis moves the azimuth a little: keep it
            if azm is not None:
                out["az_offset"] = round((c["az_true"] - azm + 180.0) % 360.0 - 180.0, 2)
        return out

    def recalibrated(self, cfg):
        """After the axis or the alignment changed: redo the current reading, forget the drift fit
        and the track (they were measured the old way)."""
        c = self.cur
        self.alt_hist.clear()
        self.track.clear()
        if not c or c.get("u") is None:
            return
        u, p = c["u"], self.axis(cfg)
        c["alt"] = math.degrees(math.asin(max(-1.0, min(1.0, _dot(u, p)))))
        az, strength, dip = self.azimuth(u, c.get("m"), cfg)
        c["az"] = az
        c["az_true"] = (az + cfg["az_offset"]) % 360.0 if az is not None and cfg.get("az_offset") is not None else None
        self.prev_alt = c["alt"]
        self.prev_az = c["az_true"] if c["az_true"] is not None else az
        azv = self.prev_az
        self.track.append((c["t"], round(c["alt"], 2), round(azv, 1) if azv is not None else None))

    def reset_compass(self):
        self.mag_samples.clear()
