"""Expected sky brightness, the Bortle class, and seeing in words, for the clear-sky alert.

Bortle class: from the meter's own readings last night in astronomical darkness, on the hours
Open-Meteo says were clear (with an MLX90614, the minutes the cloud sensor saw clear instead).
With an accelerometer, minutes when the meter was aimed off the zenith or moving are left out.
Readings with the Moon up are corrected by taking the Moon's light out with the Krisciunas &
Schaefer (1991) moonlight model, from the Moon's altitude and how much of it is lit; minutes when
the Moon supplies most of the light are skipped, since the model is only good to about 20 %. The app keeps the last good estimate, so a cloudy night doesn't lose it.

Tonight's expected brightness puts the Moon's light back on top, for tonight's Moon.

Seeing and transparency come from 7Timer!'s ASTRO forecast (codes 1-8).
"""
import math
import statistics

K_EXT = 0.20            # V-band extinction per airmass, typical for a low site
MOON_SHARE_MAX = 0.75   # skip a minute when the Moon gives more than this share of the light
MIN_MINUTES = 30        # clear dark minutes needed for an estimate
CLEAR_MAX = 30          # % cloud an hour may have to count as clear
ZENITH_MIN_ALT = 75.0   # with an accelerometer: skip minutes aimed lower than this (see trends.zenith_ok)
MOVING_MAX_S = 10

# Bortle class: lowest zenith brightness (mag/arcsec^2) for each class
BORTLE = [(21.99, "1"), (21.89, "2"), (21.69, "3"), (20.49, "4"), (19.50, "5"),
          (18.94, "6"), (18.38, "7")]
BORTLE_WORDS = {"1": "excellent dark site", "2": "truly dark site", "3": "rural sky",
                "4": "rural/suburban transition", "5": "suburban sky", "6": "bright suburban sky",
                "7": "suburban/urban transition", "8-9": "city sky"}

SEEING = {1: "<0.5\u2033", 2: "0.5\u20130.75\u2033", 3: "0.75\u20131\u2033", 4: "1\u20131.25\u2033",
          5: "1.25\u20131.5\u2033", 6: "1.5\u20132\u2033", 7: "2\u20132.5\u2033", 8: ">2.5\u2033"}
TRANSPARENCY = {1: "<0.3", 2: "0.3\u20130.4", 3: "0.4\u20130.5", 4: "0.5\u20130.6", 5: "0.6\u20130.7",
                6: "0.7\u20130.85", 7: "0.85\u20131", 8: ">1"}   # mag per airmass


def seeing_word(c):
    return None if c is None else "excellent" if c <= 2 else "good" if c <= 4 else "average" if c <= 6 \
        else "poor" if c == 7 else "bad"


def transparency_word(c):
    return None if c is None else "excellent" if c <= 2 else "good" if c <= 3 else "average" if c <= 5 \
        else "poor"


def mag_to_nl(m):
    """mag/arcsec^2 -> nanolamberts (Garstang's conversion)."""
    return 34.08 * math.exp(20.7233 - 0.92104 * m)


def nl_to_mag(b):
    return (20.7233 - math.log(b / 34.08)) / 0.92104


def moon_nl(moon_alt, illum, k=K_EXT):
    """Moonlight at the zenith in nanolamberts, for the Moon at moon_alt degrees and illum
    (0..1) of it lit (Krisciunas & Schaefer 1991, looking straight up)."""
    if moon_alt is None or illum is None or moon_alt <= 0 or illum <= 0:
        return 0.0
    alpha = math.degrees(math.acos(max(-1.0, min(1.0, 2 * illum - 1))))   # phase angle, 0 = full
    istar = 10 ** (-0.4 * (3.84 + 0.026 * alpha + 4e-9 * alpha ** 4))
    rho = 90.0 - moon_alt                                                  # Moon to zenith
    f = 10 ** 5.36 * (1.06 + math.cos(math.radians(rho)) ** 2) + 10 ** (6.15 - rho / 40)
    xm = (1 - 0.96 * math.sin(math.radians(rho)) ** 2) ** -0.5             # airmass toward the Moon
    return f * istar * 10 ** (-0.4 * k * xm) * (1 - 10 ** (-0.4 * k))


def bortle(mpsas):
    if mpsas is None:
        return None
    for lo, cls in BORTLE:
        if mpsas >= lo:
            return cls
    return "8-9"


def _cloud_at(t, clouds):
    """Cloud % of the hourly sample nearest t (within 45 min), or None."""
    best = min(clouds, key=lambda h: abs(h[0] - t), default=None)
    return best[1] if best and abs(best[0] - t) <= 2700 else None


def estimate(rows, illum, clouds, dark_sun_alt=-18.0):
    """Natural + artificial zenith brightness from one night's annotated rows (t, mpsas,
    sun_alt, moon_alt). clouds: [(t, %)] or [] when unknown. Returns a dict or None."""
    vals, corrected, cloudy, sensed = [], 0, 0, 0
    for r in rows:
        m, sa, ma = r.get("mpsas"), r.get("sun_alt"), r.get("moon_alt")
        if m is None or sa is None or sa >= dark_sun_alt:
            continue
        a, mv = r.get("point_alt"), r.get("moving_s")
        if (a is not None and a < ZENITH_MIN_ALT) or (mv is not None and mv > MOVING_MAX_S):
            continue                           # the meter was aimed off the zenith, or moving
        if r.get("cloud"):                     # the cloud sensor saw this minute: it beats the forecast
            sensed += 1
            if r["cloud"] != "clear":
                cloudy += 1
                continue
        elif clouds:
            c = _cloud_at(r["t"], clouds)
            if c is None or c > CLEAR_MAX:
                cloudy += 1
                continue
        total = mag_to_nl(m)
        moon = moon_nl(ma, illum)
        if moon:
            if moon / total > MOON_SHARE_MAX:
                continue
            m = nl_to_mag(total - moon)
            corrected += 1
        vals.append(m)
    if len(vals) < MIN_MINUTES:
        return None
    sky = statistics.median(vals)
    return {"mpsas": round(sky, 2), "bortle": bortle(sky), "minutes": len(vals),
            "moon_corrected": corrected, "clear_checked": bool(clouds) or sensed > 0,
            "cloud_sensor_minutes": sensed, "moon_illum": round(illum, 3)}


def expected(base_mpsas, moon_alts, illum):
    """(moon-down, moon-up median) expected zenith brightness over the given Moon altitudes."""
    up = [nl_to_mag(mag_to_nl(base_mpsas) + moon_nl(a, illum)) for a in moon_alts if a > 0]
    down = base_mpsas if any(a <= 0 for a in moon_alts) else None
    return down, (round(statistics.median(up), 2) if up else None)


def window_codes(series, a, b):
    """Median 7Timer seeing and transparency codes over [a, b] (3-hourly samples)."""
    near = [(se, tr) for t, se, tr in series if a - 5400 <= t <= b + 5400]
    se = [x for x, _ in near if x]
    tr = [x for _, x in near if x]
    med = lambda v: int(round(statistics.median(v))) if v else None
    return {"seeing": med(se), "seeing_best": min(se) if se else None, "seeing_worst": max(se) if se else None,
            "transparency": med(tr)}
