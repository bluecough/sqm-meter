#!/usr/bin/env python3
"""Restart helper for the SQM meter, on the UNO Q's Linux host (port 5002).

The web page's Restart menu calls this, because the app can't restart itself from inside its
App Lab container. It only runs these fixed actions, never anything passed in a request:

  POST /restart/app       arduino-app-cli app stop + start user:sqm-meter (as user arduino)
  POST /stop/app          stop the app gracefully (it saves the minute in progress first)
  POST /start/app         start it again
  POST /restart/services  systemctl restart alpaca-discovery sqm-homekit (those installed)
  POST /reboot            reboot the board
  GET  /status            app and service state, last action and its output
  GET  /wifi              Wi-Fi network, signal (dBm and %), band and link rate

Browsers can only call it from the meter's own page (port 5001 on this board): POSTs need an
X-SQM-Action header, which forces a CORS preflight that only that origin passes.
"""
import json, os, re, socket, subprocess, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

PORT = int(os.environ.get("SQM_CONTROL_PORT", "5002"))
APP_ID = os.environ.get("SQM_APP_ID", "user:sqm-meter")
APP_USER = os.environ.get("SQM_APP_USER", "arduino")
UI_PORT = 5001
SERVICES = ["alpaca-discovery", "sqm-homekit"]

job = {"action": None, "state": "idle", "started": None, "finished": None, "output": ""}
job_lock = threading.Lock()


def sh(cmd, timeout=120):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()

def installed(unit):
    rc, out = sh(["systemctl", "list-unit-files", unit + ".service", "--no-legend"], 10)
    return rc == 0 and out.strip() != ""

def unit_state(unit):
    if not installed(unit):
        return "not installed"
    return sh(["systemctl", "is-active", unit], 10)[1] or "unknown"

def app_state():
    """Running if the app's own web server answers."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{UI_PORT}/api/time", timeout=2) as r:
            return "running" if r.status == 200 else f"HTTP {r.status}"
    except OSError:
        return "not responding"

PROC_WIRELESS = os.environ.get("SQM_PROC_WIRELESS", "/proc/net/wireless")
_wifi = {"t": 0.0, "v": None}

def _wifi_iface():
    """The connected Wi-Fi interface, from NetworkManager (e.g. wlan0)."""
    try:
        rc, out = sh(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "dev"], 10)
        for line in out.splitlines():
            f = line.split(":")
            if len(f) >= 3 and f[1] == "wifi" and f[2].startswith("connected"):
                return f[0]
    except (OSError, subprocess.SubprocessError):
        pass
    return None

def _signal_dbm(iface):
    """Signal level in dBm. Some Wi-Fi drivers leave /proc/net/wireless empty, so try the kernel's
    nl80211 view (iw) and then the supplicant (wpa_cli) too. Returns (dbm, source) or (None, None)."""
    try:
        for line in open(PROC_WIRELESS).read().splitlines()[2:]:
            name, rest = line.split(":", 1)
            f = rest.split()
            dbm = float(f[2].rstrip("."))
            if (not iface or name.strip() == iface) and -120 < dbm < 0:
                return dbm, "proc"
    except (OSError, ValueError, IndexError):
        pass
    if iface:
        for cmd, pat in ((["iw", "dev", iface, "link"], r"signal:\s*(-?\d+(?:\.\d+)?)\s*dBm"),
                         (["iw", "dev", iface, "station", "dump"], r"signal(?: avg)?:\s*(-?\d+)"),
                         (["wpa_cli", "-i", iface, "signal_poll"], r"RSSI=(-?\d+)")):
            try:
                rc, out = sh(cmd, 5)
                m = re.search(pat, out)
                if rc == 0 and m and -120 < float(m.group(1)) < 0:
                    return float(m.group(1)), cmd[0]
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
    return None, None

def wifi():
    """Network, percent, band and rate from NetworkManager; dBm from the kernel (cached 5 s)."""
    if time.time() - _wifi["t"] < 5 and _wifi["v"] is not None:
        return _wifi["v"]
    v = {"connected": False}
    try:
        rc, out = sh(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,FREQ,RATE", "dev", "wifi", "list", "--rescan", "no"], 10)
        for line in out.splitlines():
            parts = [p.replace("\\:", ":") for p in re.split(r"(?<!\\):", line)]
            if parts and parts[0] == "yes" and len(parts) >= 5:
                v.update(connected=True, ssid=parts[1], percent=int(parts[2] or 0),
                         freq=parts[3], rate=parts[4])
                break
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    iface = _wifi_iface()
    dbm, src = _signal_dbm(iface)
    if iface:
        v["iface"] = iface
    if dbm is not None:
        v.update(connected=True, dbm=dbm, dbm_source=src)
        v.setdefault("percent", max(0, min(100, int(2 * (dbm + 100)))))
    _wifi.update(t=time.time(), v=v)
    return v

def as_app_user(*args):
    return ["runuser", "-l", APP_USER, "-c", " ".join(["arduino-app-cli", *args])]

def do_restart_app():
    out = []
    rc, o = sh(as_app_user("app", "stop", APP_ID)); out.append(f"$ app stop ({rc})\n{o}")
    time.sleep(2)
    rc, o = sh(as_app_user("app", "start", APP_ID), 300); out.append(f"$ app start ({rc})\n{o}")
    for _ in range(60):                       # wait for the web server to come back
        if app_state() == "running":
            return 0, "\n".join(out)
        time.sleep(2)
    return 1, "\n".join(out) + "\nThe app didn't answer within 2 minutes after starting."

def do_stop_app():
    rc, o = sh(as_app_user("app", "stop", APP_ID))
    for _ in range(30):                       # wait for the web server to go away
        if app_state() != "running":
            return rc, f"$ app stop ({rc})\n{o}"
        time.sleep(1)
    return 1, f"$ app stop ({rc})\n{o}\nThe app was still answering 30 s after stopping."

def do_start_app():
    rc, o = sh(as_app_user("app", "start", APP_ID), 300)
    for _ in range(60):
        if app_state() == "running":
            return 0, f"$ app start ({rc})\n{o}"
        time.sleep(2)
    return 1, f"$ app start ({rc})\n{o}\nThe app didn't answer within 2 minutes after starting."

def do_restart_services():
    units = [u for u in SERVICES if installed(u)]
    if not units:
        return 1, "No helper services are installed."
    rc, o = sh(["systemctl", "restart", *units], 60)
    return rc, f"$ systemctl restart {' '.join(units)} ({rc})\n{o}"

def do_reboot():
    threading.Timer(1.5, lambda: sh(["systemctl", "reboot"], 30)).start()
    return 0, "Rebooting."

ACTIONS = {"/restart/app": do_restart_app, "/stop/app": do_stop_app, "/start/app": do_start_app,
           "/restart/services": do_restart_services, "/reboot": do_reboot}

def run_job(path):
    with job_lock:
        job.update(action=path, state="running", started=time.time(), finished=None, output="")
    try:
        rc, out = ACTIONS[path]()
        state = "done" if rc == 0 else "failed"
    except Exception as e:                    # report it instead of dying
        state, out = "failed", f"{type(e).__name__}: {e}"
    with job_lock:
        job.update(state=state, finished=time.time(), output=out[-4000:])


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _origin_ok(self):
        o = self.headers.get("Origin")
        if not o:
            return True                       # curl / scripts on the LAN
        u = urlparse(o)
        local = {socket.gethostname(), socket.gethostname() + ".local", "localhost", "127.0.0.1"}
        try:
            local |= {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None)}
        except OSError:
            pass
        host_hdr = (self.headers.get("Host") or "").split(":")[0]
        return u.port == UI_PORT and (u.hostname in local or u.hostname == host_hdr)

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        o = self.headers.get("Origin")
        if o and self._origin_ok():
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        if not self._origin_ok():
            return self._send(403, {"ok": False, "error": "origin not allowed"})
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", "*"))
        self.send_header("Access-Control-Allow-Methods", "GET, POST")
        self.send_header("Access-Control-Allow-Headers", "X-SQM-Action, Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        if urlparse(self.path).path == "/wifi":
            return self._send(200, {"ok": True, **wifi()})
        if urlparse(self.path).path != "/status":
            return self._send(404, {"ok": False, "error": "not found"})
        with job_lock:
            j = dict(job)
        self._send(200, {"ok": True, "app": app_state(), "app_id": APP_ID,
                         "services": {u: unit_state(u) for u in SERVICES},
                         "uptime_s": round(time.monotonic()), "job": j})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ACTIONS:
            return self._send(404, {"ok": False, "error": "not found"})
        if not self._origin_ok() or self.headers.get("X-SQM-Action") != "1":
            return self._send(403, {"ok": False, "error": "not allowed"})
        with job_lock:
            busy = job["state"] == "running"
        if busy:
            return self._send(409, {"ok": False, "error": f"busy: {job['action']}"})
        threading.Thread(target=run_job, args=(path,), daemon=True).start()
        self._send(202, {"ok": True, "started": path})


if __name__ == "__main__":
    print(f"sqm-control on :{PORT} (app {APP_ID} as {APP_USER})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
