"""Cloud detection from an MLX90614 IR thermometer looking at the sky.

A clear sky is cold in the thermal infrared (8-14 um): the thermometer sees deep space through
a thin, dry atmosphere and reads far below the air temperature, often -20 to -40 C. Cloud is
warm: its base radiates at about its own temperature, so the reading climbs towards the air
temperature as cloud thickens and lowers.

The raw sky reading also depends on the air temperature (warmer, moister air radiates more),
so it is corrected the way the AAG CloudWatcher does it (Lunatico's "sky temperature
correction model"):

    Td   = K1/100 (Ta - K2/10) + K3/100 exp(K4/1000 Ta)^(K5/100) + T67
    Tsky = Ts - Td

with Ts the IR reading and Ta the air temperature (C). The CloudWatcher manual's defaults,
K1 = 33 and the rest 0, and its limits, clear below -5 C and overcast above 0 C (cloudy in
between), are used until changed on the web page. They're a starting point: watch a few clear
and cloudy nights and move the limits to suit the site.

The sensor needs a clear view: glass and acrylic are opaque at these wavelengths, so it can't
look through the meter's window, and dew or rain on its lens reads as cloud.
"""
import math
import statistics
from collections import deque

DEFAULTS = {"k1": 33.0, "k2": 0.0, "k3": 0.0, "k4": 0.0, "k5": 0.0, "k6": 0.0, "k7": 0.0,
            "clear": -5.0, "cloudy": 0.0}
HOLD_S = 120            # a change of state must last this long before it counts
VARIABLE_C = 1.5        # spread of the corrected sky over 15 min that means passing cloud
STALE_S = 60
STATES = ("clear", "cloudy", "overcast")
WORDS = {"clear": "clear", "cloudy": "partly cloudy", "overcast": "overcast"}


def _sgn(x):
    return (x > 0) - (x < 0)


def correction(ta, k):
    """The CloudWatcher's Td: what the sky would read from the warm air alone (C)."""
    k1, k2, k3, k4, k5, k6, k7 = (float(k.get(n, DEFAULTS[n])) for n in ("k1", "k2", "k3", "k4", "k5", "k6", "k7"))
    d = abs(k2 / 10 - ta)
    if d < 1:
        t67 = _sgn(k6) * _sgn(ta - k2 / 10) * d
    else:
        t67 = k6 / 10 * _sgn(ta - k2 / 10) * (math.log10(d) + k7 / 100)
    td = k1 / 100 * (ta - k2 / 10) + t67
    if k3:
        td += k3 / 100 * math.exp(k4 / 1000 * ta) ** (k5 / 100)
    return td


def corrected(ts, ta, k):
    return ts - correction(ta, k)


def classify(tsky, k):
    if tsky < float(k.get("clear", DEFAULTS["clear"])):
        return "clear"
    if tsky < float(k.get("cloudy", DEFAULTS["cloudy"])):
        return "cloudy"
    return "overcast"


def cover(tsky, k):
    """A rough cloud cover in %, for ASCOM's CloudCover: 0 % 10 C below the clear limit,
    100 % 5 C above the overcast limit, straight line between. An estimate, not a measurement."""
    lo = float(k.get("clear", DEFAULTS["clear"])) - 10.0
    hi = float(k.get("cloudy", DEFAULTS["cloudy"])) + 5.0
    if hi <= lo:
        hi = lo + 1.0
    return max(0.0, min(100.0, (tsky - lo) / (hi - lo) * 100.0))


class Cloud:
    """Latest reading, state with a 2-minute hold, per-minute history. Call with the app's lock held."""

    def __init__(self):
        self.raw = {}
        self.state = None                 # committed state
        self.since = None
        self.cand = None
        self.cand_since = None
        self.changes = deque(maxlen=60)   # (t, old, new) committed changes
        self.recent = deque(maxlen=120)   # (t, tsky) of the last readings, for the spread
        self.hist = deque(maxlen=72 * 60 + 60)   # (t, tsky) one point per minute
        self.accs = {}                    # unix minute -> sums, until the log row takes them

    # ------------------------------------------------------------ feed
    def feed(self, ts, ta, ok, air_c, k, now):
        """One reading. Returns (t, old state, new state, old state's start) when the state
        changes, else None."""
        self.raw = {"t": now, "ok": bool(ok), "ir_sky_c": ts, "ir_amb_c": ta, "air_c": air_c}
        if not ok:
            return None
        base = air_c if air_c is not None else ta      # the model wants the air, not the sensor body
        tsky = corrected(ts, base, k)
        self.raw.update(tsky=tsky, base_c=base, base_src="air" if air_c is not None else "sensor")
        self.recent.append((now, tsky))
        st = classify(tsky, k)
        changed = None
        if self.state is None:
            self.state, self.since = st, now
        elif st == self.state:
            self.cand = self.cand_since = None
        else:
            if st != self.cand:
                self.cand, self.cand_since = st, now
            elif now - self.cand_since >= HOLD_S:
                changed = (self.cand_since, self.state, st, self.since)
                self.changes.append(changed[:3])
                self.state, self.since = st, self.cand_since
                self.cand = self.cand_since = None
        m = int(now // 60)
        a = self.accs.setdefault(m, {"m": m, "ts": 0.0, "ta": 0.0, "sky": 0.0, "n": 0})
        a["ts"] += ts; a["ta"] += ta; a["sky"] += tsky; a["n"] += 1
        return changed

    def reclassify(self, k, now):
        """After the limits change: take the new state at once."""
        if self.raw.get("tsky") is not None:
            st = classify(self.raw["tsky"], k)
            if st != self.state:
                self.changes.append((now, self.state, st))
                self.state, self.since = st, now
            self.cand = self.cand_since = None

    def has_minute(self, minute):
        return bool(self.accs.get(minute, {}).get("n"))

    def take_minute(self, minute):
        """Averages for the log row of `minute` (unix minute), or {} without readings."""
        a = self.accs.pop(minute, None)
        for old in [m for m in self.accs if m < minute]:      # minutes no row was written for
            del self.accs[old]
        if not a or not a["n"]:
            return {}
        n = a["n"]
        self.hist.append((minute * 60 + 30, a["sky"] / n))
        return {"sky_temp_c": round(a["sky"] / n, 2), "ir_sky_c": round(a["ts"] / n, 2),
                "ir_amb_c": round(a["ta"] / n, 2), "cloud": self.state}

    # ------------------------------------------------------------ views
    def spread(self, now, window=900):
        v = [s for t, s in self.recent if now - t <= window]
        return statistics.pstdev(v) if len(v) >= 6 else None

    def fresh(self, now):
        return bool(self.raw.get("ok")) and now - self.raw.get("t", 0) < STALE_S

    def view(self, k, now, rh=None):
        if not self.raw:
            return {"available": False}
        age = now - self.raw["t"]
        ok = self.fresh(now)
        out = {"available": True, "ok": ok, "stale": age > STALE_S, "age_s": round(age, 1),
               "limits": {"clear": float(k.get("clear", DEFAULTS["clear"])),
                          "cloudy": float(k.get("cloudy", DEFAULTS["cloudy"]))},
               "k": {n: float(k.get(n, DEFAULTS[n])) for n in ("k1", "k2", "k3", "k4", "k5", "k6", "k7")}}
        if not ok:
            return out
        r = self.raw
        sp = self.spread(now)
        tsky = r["tsky"]
        # a lens wet with dew reads about the air temperature
        wet = rh is not None and rh >= 95 and r["ir_sky_c"] > r["ir_amb_c"] - 3
        out.update(sky_temp_c=round(tsky, 2), ir_sky_c=round(r["ir_sky_c"], 2), ir_amb_c=round(r["ir_amb_c"], 2),
                   sky_minus_air_c=round(r["ir_sky_c"] - r["base_c"], 2), base_c=round(r["base_c"], 2),
                   base_source=r["base_src"], correction_c=round(r["ir_sky_c"] - tsky, 2),
                   state=self.state, words=WORDS.get(self.state), since=round(self.since) if self.since else None,
                   pending=self.cand, cover_pct=round(cover(tsky, k)),
                   spread_15min_c=round(sp, 2) if sp is not None else None,
                   variable=bool(sp is not None and sp >= VARIABLE_C),
                   maybe_wet=wet,
                   changes=[{"t": round(t), "from": a, "to": b} for t, a, b in list(self.changes)[-8:]])
        return out

    def history(self, since):
        pts = list(self.hist)
        for m in sorted(self.accs):
            a = self.accs[m]
            if a["n"]:
                pts.append((m * 60 + 30, a["sky"] / a["n"]))
        return [{"t": round(t), "sky_temp_c": round(v, 2)} for t, v in pts if t >= since]

    def seed(self, pts):
        """Refill the per-minute history from the logs after a restart: [(t, tsky)]."""
        have = {round(t) for t, _ in self.hist}
        merged = sorted([p for p in pts if round(p[0]) not in have] + list(self.hist))
        self.hist.clear()
        self.hist.extend(merged[-self.hist.maxlen:])
