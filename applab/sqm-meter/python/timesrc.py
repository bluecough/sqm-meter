"""Which time to trust: GPS first, NTP over the network as the backup.

The board's own clock is used as long as it agrees with the reference (GPS, or NTP when the
GPS has no valid time) to within TOLERANCE_S. If it is further off, e.g. after booting without
network, where the board has no battery-backed clock, the app adds the measured offset to every
timestamp it writes until the clock catches up.
"""
import socket, statistics, struct, threading, time

TOLERANCE_S = 2.0          # leave the system clock alone when it is this close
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


class Clock:
    def __init__(self, gps, server_fn):
        self.gps = gps
        self.server_fn = server_fn            # returns the NTP server name ('' = NTP off)
        self.applied = 0.0
        self.source = "system"
        self.ntp = {}                         # last result or error
        self.lock = threading.Lock()
        self.wake = threading.Event()

    def now(self):
        return time.time() + self.applied

    # --- reference offsets (reference time minus system time)
    def gps_offset(self):
        return self.gps.time_offset()

    def ntp_offset(self):
        n = self.ntp
        if n.get("offset_s") is not None and n.get("ok_at") and time.time() - n["ok_at"] < 2 * 3600:
            return n["offset_s"]
        return None

    def choose(self):
        g, n = self.gps_offset(), self.ntp_offset()
        src, off = ("GPS", g) if g is not None else ("NTP", n) if n is not None else ("system", None)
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
        try:
            off, rtt, stratum = sntp(server)
            self.ntp = {"server": server, "offset_s": off, "delay_s": rtt, "stratum": stratum,
                        "checked": time.time(), "error": None}
        except (OSError, socket.timeout, IndexError) as e:
            self.ntp = {**{k: v for k, v in self.ntp.items() if k in ("offset_s", "delay_s", "stratum", "ok_at")},
                        "server": server, "checked": time.time(), "error": str(e) or type(e).__name__}
        else:
            self.ntp["ok_at"] = self.ntp["checked"]
        self.choose()
        return self.ntp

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
                "gps_offset_s": r(g), "ntp_server": n.get("server", self.server_fn()),
                "ntp_offset_s": r(n.get("offset_s")) if ok_at else None,
                "ntp_delay_s": r(n.get("delay_s")) if ok_at else None,
                "ntp_stratum": n.get("stratum") if ok_at else None,
                "ntp_age_s": round(time.time() - ok_at) if ok_at else None,
                "ntp_error": n.get("error"), "system_time": time.time(), "time": self.now()}
