"""Which time to trust: GPS first, NTP over the network as the backup.

The board's own clock is used as long as it agrees with the reference (GPS, or NTP when the
GPS has no valid time) to within TOLERANCE_S. If it is further off, e.g. after booting without
network, where the board has no battery-backed clock, the app adds the measured offset to every
timestamp it writes until the clock catches up.
"""
import email.utils, socket, statistics, struct, threading, time, urllib.request

TOLERANCE_S = 2.0          # leave the system clock alone when it is this close
GPS_MIN_N = 20             # GPS time is used after this many valid fixes in a minute...
GPS_MAX_SPREAD_S = 1.0     # ...that agree with each other to this...
GPS_NTP_AGREE_S = 5.0      # ...and with a fresh NTP check (when there is one) to this
NTP_EPOCH = 2208988800     # 1900-01-01 to 1970-01-01
NTP_EVERY_S = 15 * 60
NTP_RETRY_S = 60


def sntp(host, timeout=3.0):
    """One SNTP query. Returns (offset_s, round_trip_s, stratum)."""
    pkt = b"\x23" + 47 * b"\0"                     # LI 0, version 4, mode 3 (client)
    addr = socket.getaddrinfo(host, 123, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        t1 = time.time()
        s.sendto(pkt, addr)
        data, _ = s.recvfrom(512)
        t4 = time.time()
    if len(data) < 48:
        raise OSError("short NTP reply")
    li, stratum = data[0] >> 6, data[1]
    if li == 3 or stratum == 0:
        raise OSError("NTP server is not synchronised")
    ts = lambda o: struct.unpack("!I", data[o:o + 4])[0] + struct.unpack("!I", data[o + 4:o + 8])[0] / 2 ** 32 - NTP_EPOCH
    t2, t3 = ts(32), ts(40)
    return ((t2 - t1) + (t3 - t4)) / 2, (t4 - t1) - (t3 - t2), stratum


HTTP_TIME_URLS = ("https://www.google.com/generate_204", "http://www.google.com/generate_204")


def http_time(url, timeout=4.0):
    """Clock offset from a web server's Date header (1 s resolution, so +-0.5 s).
    Used when UDP port 123 is blocked but the web is reachable."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "sqm-meter"})
    t1 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        date = r.headers.get("Date")
    t4 = time.time()
    if not date:
        raise OSError("no Date header")
    ts = email.utils.parsedate_to_datetime(date).timestamp() + 0.5
    return ts - (t1 + t4) / 2, t4 - t1


class Clock:
    def __init__(self, gps, server_fn):
        self.gps = gps
        self.server_fn = server_fn            # returns the NTP server name ('' = NTP off)
        self.applied = 0.0
        self.source = "system"
        self.ntp = {}                         # last result or error
        self.browser = []                     # (system time, offset) from open web pages
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.gps_note = None                  # why GPS time is being ignored, if it is

    def now(self):
        return time.time() + self.applied

    # --- reference offsets (reference time minus system time)
    def gps_offset(self):
        """GPS time minus system time, only once it is steady: a receiver that has just found
        its first fix can briefly report a wrong time, and one bad jump would misdate the logs."""
        v = self.gps.time_offsets(60)
        if len(v) < GPS_MIN_N:
            self.gps_note = "waiting for a steady GPS time" if v else None
            return None
        med = statistics.median(v)
        if max(v) - min(v) > GPS_MAX_SPREAD_S:
            self.gps_note = f"GPS time is jumping around ({max(v) - min(v):.0f} s spread); not used"
            return None
        n = self.ntp_offset()
        if n is not None and abs(med - n) > GPS_NTP_AGREE_S:
            self.gps_note = f"GPS time is {med - n:+.0f} s off network time; not used"
            return None
        self.gps_note = None
        return med

    def ntp_offset(self):
        n = self.ntp
        if n.get("offset_s") is not None and n.get("ok_at") and time.time() - n["ok_at"] < 2 * 3600:
            return n["offset_s"]
        return None

    def choose(self):
        g, n, b = self.gps_offset(), self.ntp_offset(), self.browser_offset()
        src, off = (("GPS", g) if g is not None else (self.ntp.get("method", "NTP"), n) if n is not None
                    else ("browser", b) if b is not None else ("system", None))
        want = 0.0 if off is None or abs(off) < TOLERANCE_S else off
        with self.lock:
            self.source = src
            if abs(want - self.applied) > 1.0:          # jump only on a real change
                self.applied = want

    def check_ntp(self):
        server = (self.server_fn() or "").strip()
        if not server:
            self.ntp = {"server": "", "error": "NTP is off", "checked": time.time()}
            return self.ntp
        errors = []
        try:
            off, rtt, stratum = sntp(server)
            self.ntp = {"server": server, "method": "NTP", "offset_s": off, "delay_s": rtt,
                        "stratum": stratum, "checked": time.time(), "error": None}
        except (OSError, socket.timeout, IndexError) as e:
            errors.append(f"NTP: {e or type(e).__name__}")
            for url in HTTP_TIME_URLS:                   # UDP 123 blocked? try a web server's clock
                try:
                    off, rtt = http_time(url)
                    self.ntp = {"server": url.split("/")[2], "method": "web", "offset_s": off,
                                "delay_s": rtt, "stratum": None, "checked": time.time(),
                                "error": None, "ntp_error": errors[0]}
                    break
                except (OSError, ValueError, TypeError) as e2:
                    errors.append(f"web: {e2 or type(e2).__name__}")
            else:
                self.ntp = {**{k: v for k, v in self.ntp.items()
                               if k in ("offset_s", "delay_s", "stratum", "ok_at", "method")},
                            "server": server, "checked": time.time(), "error": "; ".join(errors)}
        if not self.ntp.get("error"):
            self.ntp["ok_at"] = self.ntp["checked"]
        self.choose()
        return self.ntp

    def browser_sample(self, client_ms):
        """A web page open on another computer reports its clock (those are usually NTP-synced);
        used only when there is neither GPS time nor network time."""
        off = float(client_ms) / 1000.0 - time.time()
        with self.lock:
            self.browser = [x for x in self.browser if time.time() - x[0] < 600][-29:] + [(time.time(), off)]
        self.choose()

    def browser_offset(self):
        with self.lock:
            v = [o for t, o in self.browser if time.time() - t < 600]
        return statistics.median(v) if v else None

    def run(self):
        """Background loop: NTP every 15 min (every minute until it works), re-choose every 10 s."""
        next_ntp = 0.0
        while True:
            if time.time() >= next_ntp:
                r = self.check_ntp()
                next_ntp = time.time() + (NTP_EVERY_S if not r.get("error") else NTP_RETRY_S)
            self.choose()
            self.wake.wait(10)
            self.wake.clear()

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()

    def status(self):
        g, n = self.gps_offset(), self.ntp
        r = lambda v, k=3: None if v is None else round(v, k)
        ok_at = n.get("ok_at")
        return {"source": self.source, "applied_offset_s": r(self.applied),
                "corrected": abs(self.applied) > 0, "tolerance_s": TOLERANCE_S,
                "gps_offset_s": r(g), "gps_note": self.gps_note, "ntp_server": n.get("server", self.server_fn()),
                "ntp_offset_s": r(n.get("offset_s")) if ok_at else None,
                "ntp_delay_s": r(n.get("delay_s")) if ok_at else None,
                "ntp_stratum": n.get("stratum") if ok_at else None,
                "ntp_age_s": round(time.time() - ok_at) if ok_at else None,
                "ntp_method": n.get("method") if ok_at else None,
                "ntp_error": n.get("error") or n.get("ntp_error"),
                "browser_offset_s": r(self.browser_offset()),
                "system_time": time.time(), "time": self.now()}
