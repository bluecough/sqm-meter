"""NEO-7M NMEA handling: parse position/fix data and re-serve the raw stream
over TCP (NMEA-over-TCP, port 10110 by convention) so PC software can use it
as a GPS, e.g. through a virtual COM port."""
import socket, statistics, threading, time
from collections import deque
from datetime import datetime, timezone


def _checksum_ok(s):
    if not s.startswith("$") or "*" not in s:
        return False
    body, _, cs = s[1:].partition("*")
    try:
        want = int(cs[:2], 16)
    except ValueError:
        return False
    got = 0
    for ch in body:
        got ^= ord(ch)
    return got == want


def _coord(v, hemi):
    if not v:
        return None
    dot = v.find(".")
    deg_len = dot - 2 if dot > 0 else len(v) - 2
    d = float(v[:deg_len]) + float(v[deg_len:]) / 60.0
    return -d if hemi in ("S", "W") else d


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _i(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def dms(deg, pos, neg):
    if deg is None:
        return None
    h = pos if deg >= 0 else neg
    a = abs(deg)
    d = int(a)
    m = int((a - d) * 60)
    s = ((a - d) * 60 - m) * 60
    return f"{d}°{m:02d}'{s:04.1f}\"{h}"


class GPS:
    def __init__(self):
        self.lock = threading.Lock()
        self.s = {}
        self.t_any = None            # last valid sentence of any kind
        self.t_fix = None            # last sentence carrying a valid fix
        self.sentences = 0
        self.bad = 0
        self.clients = []
        self.clients_lock = threading.Lock()
        self.time_samples = deque(maxlen=120)   # (system time, GPS time - system time)

    # ------------------------------------------------------------ bridge handler
    def feed(self, line):
        line = str(line).strip()
        if not _checksum_ok(line):
            self.bad += 1
            return
        self._broadcast(line)
        f = line[1:line.index("*")].split(",")
        kind = f[0][2:]
        now = time.time()
        with self.lock:
            self.sentences += 1
            self.t_any = now
            try:
                if kind == "RMC" and len(f) >= 10:
                    self.s["rmc_valid"] = f[2] == "A"
                    if f[2] == "A":
                        self.s.update(lat=_coord(f[3], f[4]), lon=_coord(f[5], f[6]),
                                      speed_kn=_f(f[7]), course_deg=_f(f[8]))
                        self.t_fix = now
                    if f[1] and f[9] and len(f[9]) == 6:
                        hh, mm, ss = int(f[1][0:2]), int(f[1][2:4]), float(f[1][4:])
                        dd, mo, yy = int(f[9][0:2]), int(f[9][2:4]), 2000 + int(f[9][4:6])
                        self.s["utc"] = datetime(yy, mo, dd, hh, mm, int(ss), tzinfo=timezone.utc)
                        self.s["utc_rx"] = now
                        if f[2] == "A":       # time is only trustworthy with a valid fix
                            t = self.s["utc"].timestamp() + (ss - int(ss))
                            self.time_samples.append((now, t - now))
                elif kind == "GGA" and len(f) >= 12:
                    q = _i(f[6]) or 0
                    self.s.update(quality=q, sats_used=_i(f[7]), hdop=_f(f[8]))
                    if q > 0:
                        self.s.update(lat=_coord(f[2], f[3]), lon=_coord(f[4], f[5]),
                                      alt_m=_f(f[9]), geoid_sep_m=_f(f[11]))
                        self.t_fix = now
                elif kind == "GSA" and len(f) >= 18:
                    self.s.update(fix_type=_i(f[2]), pdop=_f(f[15]), vdop=_f(f[17]))
                elif kind == "GSV" and len(f) >= 4:
                    self.s[f"in_view_{f[0][:2]}"] = _i(f[3])
            except (ValueError, IndexError):
                self.bad += 1

    # ------------------------------------------------------------ views
    def time_offset(self, window_s=120):
        """GPS time minus system time (median of recent fixes), or None without valid GPS time.
        NMEA arrives a little after the second it describes, so this reads ~0.1-0.3 s low."""
        now = time.time()
        with self.lock:
            v = [o for t, o in self.time_samples if now - t < window_s]
        return statistics.median(v) if len(v) >= 3 else None

    def time_offsets(self, window_s=60):
        """The recent GPS-minus-system offsets, one per valid RMC sentence."""
        now = time.time()
        with self.lock:
            return [o for t, o in self.time_samples if now - t < window_s]

    def view(self):
        with self.lock:
            s = dict(self.s)
            t_any, t_fix = self.t_any, self.t_fix
            n, bad = self.sentences, self.bad
        now = time.time()
        if t_any is None:
            return {"available": False}
        has_fix = bool(s.get("quality")) and t_fix is not None and now - t_fix < 10
        ft = s.get("fix_type")
        fix_label = ("3D" if ft == 3 else "2D" if ft == 2 else "fix") if has_fix else "no fix"
        utc = s.get("utc")
        if utc is not None:
            utc = datetime.fromtimestamp(utc.timestamp() + (now - s["utc_rx"]), timezone.utc)
        in_view = sum(v for k, v in s.items() if k.startswith("in_view_") and v)
        return {
            "available": True, "stale": now - t_any > 5, "age_s": round(now - t_any, 1),
            "fix": has_fix, "fix_type": fix_label,
            "latitude": round(s["lat"], 7) if s.get("lat") is not None else None,
            "longitude": round(s["lon"], 7) if s.get("lon") is not None else None,
            "latitude_dms": dms(s.get("lat"), "N", "S"),
            "longitude_dms": dms(s.get("lon"), "E", "W"),
            "altitude_m": s.get("alt_m"), "geoid_separation_m": s.get("geoid_sep_m"),
            "satellites_used": s.get("sats_used"), "satellites_in_view": in_view or None,
            "hdop": s.get("hdop"), "pdop": s.get("pdop"), "vdop": s.get("vdop"),
            "speed_kn": s.get("speed_kn"), "course_deg": s.get("course_deg"),
            "gps_utc": utc.isoformat(timespec="seconds") if utc else None,
            "position_age_s": round(now - t_fix, 1) if t_fix else None,
            "sentences": n, "bad_sentences": bad, "nmea_clients": len(self.clients),
        }

    # ------------------------------------------------------------ NMEA over TCP
    def _broadcast(self, line):
        data = (line + "\r\n").encode("ascii", "replace")
        with self.clients_lock:
            for c in list(self.clients):
                try:
                    c.sendall(data)
                except OSError:
                    self.clients.remove(c)
                    try:
                        c.close()
                    except OSError:
                        pass

    def serve_tcp(self, port=10110):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", port))
        srv.listen(8)

        def loop():
            while True:
                c, _ = srv.accept()
                c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                c.settimeout(0.5)
                with self.clients_lock:
                    self.clients.append(c)
        threading.Thread(target=loop, daemon=True).start()
