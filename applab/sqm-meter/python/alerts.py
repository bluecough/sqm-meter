"""Clear-sky alert: an MQTT message and/or a Pushover notification when tonight's forecast is clear.

The forecast is Open-Meteo's hourly cloud cover (fetched with the rest of the nearby weather in
weather.py). An alert goes out at most once per night, from a set local time onwards, when there
is a run of at least N forecast hours inside astronomical darkness with cloud cover at or below a
threshold.

mqtt_publish() is a tiny MQTT 3.1.1 client (CONNECT, PUBLISH QoS 0/1, DISCONNECT) so the app needs
no extra package; optional TLS for brokers on port 8883.
"""
import json, socket, ssl, struct, time

# ---------------------------------------------------------------- minimal MQTT publish
_CONNACK = {1: "unacceptable protocol version", 2: "client id rejected", 3: "broker unavailable",
            4: "bad user name or password", 5: "not authorised"}


def _varlen(n):
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _s(x):
    b = x.encode() if isinstance(x, str) else x
    return struct.pack(">H", len(b)) + b


def _packet(kind, body):
    return bytes([kind]) + _varlen(len(body)) + body


def _read_packet(sock):
    head = sock.recv(1)
    if not head:
        raise ConnectionError("broker closed the connection")
    mult, n = 1, 0
    while True:
        b = sock.recv(1)
        if not b:
            raise ConnectionError("broker closed the connection")
        n += (b[0] & 0x7F) * mult
        if not b[0] & 0x80:
            break
        mult *= 128
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("broker closed the connection")
        data += chunk
    return head[0], data


def _mdns_name(buf, i):
    """Read a (possibly compressed) DNS name at buf[i]. Returns (name, index after it)."""
    labels, end, hops = [], None, 0
    while True:
        n = buf[i]
        if n & 0xC0 == 0xC0:                      # pointer
            if end is None:
                end = i + 2
            i = ((n & 0x3F) << 8) | buf[i + 1]
            hops += 1
            if hops > 20:
                raise ValueError("DNS name loop")
            continue
        if n == 0:
            return ".".join(labels), (end if end is not None else i + 1)
        labels.append(buf[i + 1:i + 1 + n].decode("utf-8", "replace"))
        i += 1 + n

def mdns_lookup(name, timeout=2.0):
    """IPv4 address for a .local name by asking on the LAN (multicast DNS), or None.
    For when the system resolver can't (the App Lab container has no mDNS support)."""
    name = name.rstrip(".")
    q = struct.pack("!6H", 0, 0, 1, 0, 0, 0)
    q += b"".join(bytes([len(l)]) + l.encode() for l in name.split(".")) + b"\0"
    q += struct.pack("!2H", 1, 0x8001)            # type A, class IN with "unicast reply please"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
        s.settimeout(0.5)
        deadline = time.time() + timeout
        tries = 0
        while time.time() < deadline:
            if tries < 3:
                s.sendto(q, ("224.0.0.251", 5353))
                tries += 1
            try:
                buf, _ = s.recvfrom(9000)
            except socket.timeout:
                continue
            try:
                _, flags, qd, an, ns, ar = struct.unpack("!6H", buf[:12])
                i = 12
                for _ in range(qd):
                    _, i = _mdns_name(buf, i)
                    i += 4
                for _ in range(an + ns + ar):
                    rname, i = _mdns_name(buf, i)
                    rtype, _, _, rlen = struct.unpack("!2HIH", buf[i:i + 10])
                    i += 10
                    if rtype == 1 and rlen == 4 and rname.lower().rstrip(".") == name.lower():
                        return socket.inet_ntoa(buf[i:i + 4])
                    i += rlen
            except (ValueError, IndexError, struct.error):
                continue
        return None
    except OSError:
        return None
    finally:
        s.close()

def resolve_host(host):
    """Host name or IP to connect to. .local names fall back to our own mDNS lookup."""
    try:
        socket.getaddrinfo(host, None, socket.AF_INET)
        return host
    except socket.gaierror:
        if not host.lower().rstrip(".").endswith(".local"):
            raise OSError(f"can't find {host}: check the spelling")
    ip = mdns_lookup(host)
    if ip:
        return ip
    raise OSError(f"can't find {host}: no device answered for that name on the LAN (check the spelling), "
                  "or the app's container can't reach mDNS. Enter the broker's IP address instead")

def mqtt_publish(host, port, topic, payload, user=None, password=None, client_id="sqm-meter",
                 qos=1, retain=False, tls=False, timeout=8.0):
    """Publish one message and disconnect. Raises with a readable message on failure."""
    if not host:
        raise ValueError("no MQTT broker set")
    if not topic or any(c in topic for c in "#+"):
        raise ValueError("the topic must be set and can't contain # or +")
    payload = payload.encode() if isinstance(payload, str) else payload
    addr = resolve_host(host)
    sock = socket.create_connection((addr, int(port)), timeout=timeout)
    try:
        if tls:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        flags = 0x02 | (0x80 if user else 0) | (0x40 if user and password else 0)
        body = _s("MQTT") + bytes([4, flags]) + struct.pack(">H", 30) + _s(client_id)
        if user:
            body += _s(user)
            if password:
                body += _s(password)
        sock.sendall(_packet(0x10, body))
        kind, data = _read_packet(sock)
        if kind >> 4 != 2 or len(data) < 2:
            raise ConnectionError("unexpected reply from the broker")
        if data[1]:
            raise PermissionError(f"broker refused the connection: {_CONNACK.get(data[1], data[1])}")
        pid = 1
        var = _s(topic) + (struct.pack(">H", pid) if qos else b"")
        sock.sendall(_packet(0x30 | (qos << 1) | (1 if retain else 0), var + payload))
        if qos:
            kind, data = _read_packet(sock)
            if kind >> 4 != 4 or data[:2] != struct.pack(">H", pid):
                raise ConnectionError("the broker didn't acknowledge the message")
        sock.sendall(b"\xe0\x00")
    finally:
        try:
            sock.close()
        except OSError:
            pass


# ---------------------------------------------------------------- Pushover
PUSHOVER_URL = "https://api.pushover.net/1/messages.json"

def pushover_send(token, user, title, message, url=None, url_title=None, priority=0, retry=300, expire=3600,
                  timeout=10.0):
    """Send one Pushover notification (https://pushover.net/api). Raises with Pushover's own error.
    Priority 2 (emergency) repeats every `retry` s (at least 30) until acknowledged, for up to
    `expire` s (at most 3 h)."""
    import urllib.error, urllib.parse, urllib.request
    if not token or not user:
        raise ValueError("Pushover needs both the application API token and your user key")
    form = {"token": token, "user": user, "title": title[:250], "message": message[:1024],
            "priority": str(int(priority))}
    if url:
        form.update(url=url[:512], url_title=(url_title or "")[:100])
    if int(priority) >= 2:
        form.update(retry=str(max(30, min(10800, int(retry)))), expire=str(max(30, min(10800, int(expire)))))
    req = urllib.request.Request(PUSHOVER_URL, data=urllib.parse.urlencode(form).encode(),
                                 headers={"User-Agent": "sqm-meter"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            reply = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            reply = json.load(e)
        except Exception:
            raise ConnectionError(f"Pushover answered HTTP {e.code}")
    if reply.get("status") != 1:
        raise PermissionError("Pushover: " + "; ".join(reply.get("errors") or ["rejected"]))


# ---------------------------------------------------------------- clear-sky test
def clear_runs(hours, dark, max_cloud):
    """Stretches of astronomical darkness whose forecast hours all have cloud <= max_cloud.
    hours: [(t, cloud %)], each value standing for t .. t+1 h; dark: [[a, b], ...].
    Returns [(start, end, worst_cloud)]."""
    segs = []                                   # (start, end, cloud) pieces of dark time
    for t, c in sorted(hours):
        for a, b in dark:
            lo, hi = max(t, a), min(t + 3600, b)
            if hi > lo:
                segs.append((lo, hi, c))
    runs, cur = [], None
    for lo, hi, c in segs:
        ok = c is not None and c <= max_cloud
        if ok and cur and lo <= cur[1] + 60:
            cur = [cur[0], hi, max(cur[2], c)]
            continue
        if cur:
            runs.append(tuple(cur)); cur = None
        if ok:
            cur = [lo, hi, c]
    if cur:
        runs.append(tuple(cur))
    return runs


def evaluate(hours, dark, now, max_cloud, min_hours):
    """{"clear": bool, "best": (start, end, worst) or None, "hours": float} for the rest of tonight."""
    future = [(t, c) for t, c in hours if t + 3600 > now]
    left = [[max(a, now), b] for a, b in dark if b > now]
    runs = clear_runs(future, left, max_cloud)
    best = max(runs, key=lambda r: r[1] - r[0], default=None)
    h = (best[1] - best[0]) / 3600 if best else 0.0
    return {"clear": bool(best) and h >= min_hours - 1e-6, "best": best, "clear_h": round(h, 1),
            "dark_left_h": round(sum(b - a for a, b in left) / 3600, 1)}
