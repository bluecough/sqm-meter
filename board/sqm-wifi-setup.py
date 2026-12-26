#!/usr/bin/env python3
"""Wi-Fi setup hotspot for the SQM meter.

If the board isn't on a network (no Wi-Fi saved, or the saved one can't be reached), it starts
its own Wi-Fi network, SQM-Setup-XXXX. Join it from a phone and a setup page opens: pick your
network, type its password, and the board joins it. The hotspot then turns off.

Runs as root on the board's Linux side (it drives NetworkManager), started by
sqm-wifi-setup.service.

  sqm-wifi-setup.py              run the service
  sqm-wifi-setup.py --show       print the setup network's name and password (for the label)
  sqm-wifi-setup.py --test 180   start the hotspot now for 180 s, then rejoin the saved network

The setup network's password is made on first run and kept in /etc/sqm-wifi-setup.json
(root only). Wi-Fi passwords typed into the page go straight into a NetworkManager profile
(root only) and are never logged.
"""
import html
import json
import os
import queue
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONF = os.environ.get("SQM_WIFI_CONF", "/etc/sqm-wifi-setup.json")
NM_DIR = "/etc/NetworkManager/system-connections"
DNS_CONF = "/etc/NetworkManager/dnsmasq-shared.d/sqm-wifi-setup.conf"
AP_NAME = "sqm-setup"
AP_IP = "10.42.0.1"
BOOT_WAIT = 120        # s offline after boot before the hotspot starts
LATER_WAIT = 300       # s offline later on (a router restart shouldn't trigger it)
HOTSPOT_MAX = 600      # s the hotspot stays up, if a saved network exists, before trying it again
IDLE_AFTER_USE = 300   # s to keep the hotspot after someone last used the page
RETRY_TIME = 90        # s given to the saved network on each retry
JOIN_TIMEOUT = 45      # s to join the network typed into the page
APP_PORT = 5001

stop = threading.Event()


def log(*a):
    print(*a, flush=True)


def sh(args, timeout=30):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def terse(line):
    """Split one line of `nmcli -t` output (':' separated, '\\:' and '\\\\' escaped)."""
    out, cur, i = [], "", 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if c == ":":
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    out.append(cur)
    return out


def nm_rows(args, timeout=30):
    rc, out = sh(["nmcli", "-t"] + args, timeout)
    return [terse(l) for l in out.splitlines() if l] if rc == 0 else []


# ---------------------------------------------------------------- settings

def mac_suffix(dev):
    try:
        with open(f"/sys/class/net/{dev}/address") as f:
            return f.read().strip().replace(":", "")[-4:].upper()
    except OSError:
        return "0000"


def load_conf(dev):
    try:
        with open(CONF) as f:
            c = json.load(f)
        if len(c.get("password", "")) >= 8 and c.get("ssid"):
            return c
    except (OSError, ValueError):
        pass
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"   # no 0/o, 1/l/i: easy to read off a label
    c = {"ssid": f"SQM-Setup-{mac_suffix(dev)}",
         "password": "".join(secrets.choice(alphabet) for _ in range(10))}
    old = os.umask(0o077)
    try:
        with open(CONF, "w") as f:
            json.dump(c, f)
    finally:
        os.umask(old)
    return c


# ---------------------------------------------------------------- NetworkManager

def wifi_dev():
    for r in nm_rows(["-f", "DEVICE,TYPE", "dev"]):
        if len(r) >= 2 and r[1] == "wifi":
            return r[0]
    return None


def online():
    """True if Wi-Fi or Ethernet is connected to a network other than our own hotspot."""
    for r in nm_rows(["-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"]):
        if len(r) >= 4 and r[1] in ("wifi", "ethernet") and r[2] == "connected" and r[3] != AP_NAME:
            return True
    return False


def saved_wifi():
    return [r[1] for r in nm_rows(["-f", "UUID,NAME,TYPE", "con", "show"])
            if len(r) >= 3 and r[2] == "802-11-wireless" and r[1] != AP_NAME]


def scan(dev):
    """Nearby networks as [{ssid, signal, security}], strongest first, one row per name."""
    best = {}
    for r in nm_rows(["-f", "SSID,SIGNAL,SECURITY", "dev", "wifi", "list", "--rescan", "yes",
                      "ifname", dev], 40):
        if len(r) < 3 or not r[0]:
            continue
        try:
            s = int(r[1])
        except ValueError:
            s = 0
        sec = "" if r[2] in ("", "--") else r[2]
        if r[0] not in best or s > best[r[0]]["signal"]:
            best[r[0]] = {"ssid": r[0], "signal": s, "security": sec}
    return sorted(best.values(), key=lambda n: -n["signal"])


def kf(v):
    """Escape a value for a NetworkManager keyfile (GKeyFile)."""
    v = v.replace("\\", "\\\\")
    if v.startswith(" "):
        v = "\\s" + v[1:]
    if v.endswith(" ") and len(v) > 1:
        v = v[:-1] + "\\s"
    return v


def write_profile(path, text):
    old = os.umask(0o077)
    try:
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o600)
    finally:
        os.umask(old)


AP_UUID = "5b0c6f1e-7d3a-4f0e-9c1b-53514d2d4150"


def hotspot_up(dev, conf):
    os.makedirs(os.path.dirname(DNS_CONF), exist_ok=True)
    with open(DNS_CONF, "w") as f:   # answer every DNS name with the setup page, so phones pop it up
        f.write(f"address=/#/{AP_IP}\n")
    path = f"{NM_DIR}/{AP_NAME}.nmconnection"
    write_profile(path, f"""[connection]
id={AP_NAME}
uuid={AP_UUID}
type=wifi
interface-name={dev}
autoconnect=false

[wifi]
mode=ap
ssid={kf(conf['ssid'])}
band=bg
channel=6

[wifi-security]
key-mgmt=wpa-psk
proto=rsn
pairwise=ccmp
group=ccmp
pmf=1
psk={kf(conf['password'])}

[ipv4]
method=shared
address1={AP_IP}/24

[ipv6]
method=ignore
""")
    sh(["nmcli", "con", "load", path])
    rc, out = sh(["nmcli", "-w", "30", "con", "up", "uuid", AP_UUID], 40)
    if rc != 0:
        log("hotspot didn't start:", out)
        hotspot_down()
        return False
    log(f"hotspot {conf['ssid']} is up")
    return True


def hotspot_down():
    sh(["nmcli", "-w", "15", "con", "down", "uuid", AP_UUID], 20)
    try:
        os.remove(DNS_CONF)
    except OSError:
        pass


def rejoin(dev, wait):
    """Let NetworkManager bring up the best saved network; True once online."""
    sh(["nmcli", "dev", "set", dev, "autoconnect", "yes"])
    sh(["nmcli", "-w", str(wait), "dev", "connect", dev], wait + 10)
    t = time.time() + 15
    while time.time() < t:
        if online():
            return True
        time.sleep(3)
    return online()


def join(dev, ssid, password, security):
    """Save ssid/password as a profile and connect. Returns None, or a reason it failed."""
    if "802.1X" in security:
        return f"{ssid} needs a company-style login (802.1X), which this page can't set up."
    if "WEP" in security:
        return f"{ssid} uses WEP, which isn't supported."
    sec = ""
    if security or password:
        mgmt = "sae" if ("WPA3" in security and "WPA2" not in security and "WPA1" not in security) \
            else "wpa-psk"
        sec = f"\n[wifi-security]\nkey-mgmt={mgmt}\npsk={kf(password)}\n"
    # replace any older profile for the same network
    for r in nm_rows(["-f", "UUID,TYPE,NAME", "con", "show"]):
        if len(r) >= 3 and r[1] == "802-11-wireless" and r[2] == ssid:
            sh(["nmcli", "con", "delete", "uuid", r[0]])
    u = str(uuid.uuid4())
    path = f"{NM_DIR}/sqm-wifi-{u[:8]}.nmconnection"
    write_profile(path, f"""[connection]
id={kf(ssid)}
uuid={u}
type=wifi
interface-name={dev}
autoconnect=true

[wifi]
mode=infrastructure
ssid={kf(ssid)}
{sec}
[ipv4]
method=auto

[ipv6]
method=auto
""")
    sh(["nmcli", "con", "load", path])
    sh(["nmcli", "dev", "wifi", "rescan", "ifname", dev], 15)
    time.sleep(4)
    rc, out = sh(["nmcli", "-w", str(JOIN_TIMEOUT), "con", "up", "uuid", u], JOIN_TIMEOUT + 15)
    if rc == 0 and online():
        log(f"joined {ssid}")
        return None
    log(f"couldn't join {ssid}")
    sh(["nmcli", "con", "delete", "uuid", u])
    try:
        os.remove(path)
    except OSError:
        pass
    low = out.lower()
    if "secrets" in low or "password" in low or "802-1x" in low or "psk" in low:
        return f"Couldn't join {ssid}: the password looks wrong."
    if "no network with ssid" in low or "not found" in low:
        return f"Couldn't find {ssid}. Is the board in range of it?"
    return f"Couldn't join {ssid}. Check the password and that the board is in range."


# ---------------------------------------------------------------- setup page

CSS = """body{font:16px -apple-system,system-ui,sans-serif;background:#0d1117;color:#e6edf3;margin:0;padding:16px}
main{max-width:440px;margin:auto}h1{font-size:22px;margin:4px 0 2px}p{color:#9da7b3;margin:6px 0 14px}
.err{background:#3d1d20;color:#ffb3b8;border-radius:8px;padding:10px 12px;margin:10px 0}
label.net{display:flex;align-items:center;gap:10px;padding:12px;border:1px solid #30363d;border-radius:8px;margin:6px 0}
label.net span{flex:1;overflow-wrap:anywhere}small{color:#9da7b3}
input[type=text],input[type=password]{width:100%;box-sizing:border-box;font-size:17px;padding:11px;border-radius:8px;
border:1px solid #30363d;background:#161b22;color:#e6edf3;margin:4px 0 10px}
button{width:100%;font-size:17px;padding:13px;border:0;border-radius:8px;background:#2f81f7;color:#fff;margin-top:6px}
.show{display:flex;gap:8px;align-items:center;color:#9da7b3;margin:-4px 0 10px}"""


def bars(s):
    return "▂▄▆█"[: max(1, min(4, (s + 24) // 25))]


def page_setup(nets, error, host):
    rows = []
    for i, n in enumerate(nets[:20]):
        lock = " 🔒" if n["security"] else ""
        rows.append(
            f'<label class="net"><input type="radio" name="pick" value="{i}" '
            f'{" checked" if i == 0 else ""}>'
            f'<span>{html.escape(n["ssid"])}{lock}</span><small>{bars(n["signal"])}</small></label>')
    rows.append('<label class="net"><input type="radio" name="pick" value="other"'
                f'{" checked" if not nets else ""}><span>Other network (type its name)</span></label>')
    err = f'<div class="err">{html.escape(error)}</div>' if error else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SQM meter Wi-Fi setup</title>
<style>{CSS}</style></head><body><main>
<h1>SQM meter Wi-Fi setup</h1><p>Pick the network the meter should join.</p>{err}
<form method="post" action="/join" autocomplete="off">
{''.join(rows)}
<div id="other" style="display:none"><input type="text" name="ssid" placeholder="Network name"
 autocapitalize="none" autocorrect="off" spellcheck="false" maxlength="32"></div>
<input type="password" name="password" id="pw" placeholder="Wi-Fi password (blank if none)" maxlength="63">
<label class="show"><input type="checkbox" onclick="pw.type=this.checked?'text':'password'"> Show password</label>
<button type="submit">Join</button></form>
<p>After it joins, put your phone back on that network and open<br><b>http://{html.escape(host)}.local:{APP_PORT}</b></p>
</main><script>
const o=document.getElementById('other');
function upd(){{o.style.display=document.querySelector('input[name=pick]:checked')?.value==='other'?'':'none'}}
document.querySelectorAll('input[name=pick]').forEach(r=>r.addEventListener('change',upd));upd();
</script></body></html>"""


def page_joining(ssid, host):
    s = html.escape(ssid)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Joining {s}</title>
<style>{CSS}</style></head><body><main><h1>Joining {s}…</h1>
<p>The setup network is closing now, so your phone will drop off it.</p>
<p>Put your phone back on <b>{s}</b> and open<br><b>http://{html.escape(host)}.local:{APP_PORT}</b></p>
<p>If the meter can't join, the setup network comes back in about a minute and this page says why.</p>
</main></body></html>"""


class Portal:
    def __init__(self, dev):
        self.dev = dev
        self.nets = []
        self.error = ""
        self.last_use = 0.0
        self.requests = queue.Queue()
        self.server = None
        self.host = socket.gethostname()

    def start(self):
        portal = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, body, code=200):
                b = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):   # every path: phones probe /generate_204, /hotspot-detect.html, etc.
                portal.last_use = time.time()
                self.send(page_setup(portal.nets, portal.error, portal.host))

            def do_POST(self):
                portal.last_use = time.time()
                n = min(int(self.headers.get("Content-Length") or 0), 4096)
                form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
                get = lambda k: (form.get(k) or [""])[0]
                pick, ssid, pw = get("pick"), get("ssid").strip(), get("password")
                security = ""
                if pick.isdigit() and int(pick) < len(portal.nets):
                    net = portal.nets[int(pick)]
                    ssid, security = net["ssid"], net["security"]
                problem = None
                if not ssid or len(ssid.encode()) > 32:
                    problem = "Type the network's name (up to 32 characters)."
                elif any(ord(c) < 32 for c in ssid + pw):
                    problem = "The name or password has a character the meter can't use."
                elif pw and not 8 <= len(pw) <= 63:
                    problem = "Wi-Fi passwords are 8 to 63 characters."
                elif security and not pw and "802.1X" not in security:
                    problem = f"{ssid} needs a password."
                if problem:
                    portal.error = problem
                    self.send(page_setup(portal.nets, problem, portal.host))
                    return
                self.send(page_joining(ssid, portal.host))
                portal.requests.put((ssid, pw, security))

        for _ in range(20):   # the hotspot's address can take a moment to appear
            try:
                self.server = ThreadingHTTPServer((AP_IP, 80), H)
                break
            except OSError:
                time.sleep(1)
        if not self.server:
            log("setup page couldn't start on", AP_IP)
            return False
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return True

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def run_hotspot(dev, conf, max_time):
    """Hotspot plus setup page. Returns True once the board joined a network typed in, False on
    timeout (only when a saved network exists or max_time was given)."""
    portal = Portal(dev)
    portal.nets = scan(dev)   # scan first: the radio can't scan well while it's the hotspot
    started = time.time()
    while not stop.is_set():
        if not hotspot_up(dev, conf):
            stop.wait(60)
            return False
        if not portal.start():
            hotspot_down()
            return False
        deadline = time.time() + max_time
        req = None
        while not stop.is_set():
            try:
                req = portal.requests.get(timeout=2)
                break
            except queue.Empty:
                pass
            if time.time() > deadline and time.time() - portal.last_use > IDLE_AFTER_USE \
                    and (saved_wifi() or max_time != HOTSPOT_MAX):
                break
        time.sleep(1.5)       # let the "Joining…" page reach the phone
        portal.stop()
        hotspot_down()
        if req is None:
            return False
        error = join(dev, *req)
        if error is None:
            return True
        portal.error = error
        portal.requests = queue.Queue()
    return False


def main():
    if os.geteuid() != 0:
        sys.exit("run as root (it changes the board's network settings)")
    dev = None
    while not dev:
        dev = wifi_dev()
        if not dev:
            time.sleep(10)
    conf = load_conf(dev)
    if "--show" not in sys.argv:
        hotspot_down()   # a hotspot left over from a crash or a stopped test
    if "--show" in sys.argv:
        print(f"Setup network: {conf['ssid']}\nPassword:      {conf['password']}")
        return
    if "--test" in sys.argv:
        i = sys.argv.index("--test")
        secs = int(sys.argv[i + 1]) if len(sys.argv) > i + 1 else 180
        log(f"test: hotspot for {secs} s")
        if not run_hotspot(dev, conf, secs):
            log("test over, rejoining the saved network:", "ok" if rejoin(dev, 60) else "not yet")
        return

    log(f"watching {dev}; setup network {conf['ssid']}")
    boot = time.time()
    offline_since = None
    while not stop.is_set():
        if online():
            offline_since = None
            stop.wait(15)
            continue
        offline_since = offline_since or time.time()
        wait = BOOT_WAIT if offline_since - boot < 60 else LATER_WAIT
        if time.time() - offline_since < wait:
            stop.wait(5)
            continue
        log("offline; starting the setup network")
        while not stop.is_set():
            if run_hotspot(dev, conf, HOTSPOT_MAX):
                break
            if stop.is_set():
                break
            log("trying the saved network")
            if rejoin(dev, RETRY_TIME):
                log("back online")
                break
        offline_since = None


def on_term(*_):
    stop.set()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    try:
        main()
    finally:
        if "--show" not in sys.argv:
            hotspot_down()
