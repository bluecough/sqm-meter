"""ASCOM Alpaca ObservingConditions device for the SQM meter.

ASCOM Platform 6.6+/7 on Windows discovers this on the LAN (UDP 32227) and
creates a normal ASCOM driver for it, so N.I.N.A., SGP, Voyager, etc. see
"SQM Meter" as an ObservingConditions device:

  SkyQuality      mag/arcsec^2 (calibrated)      TSL2591
  SkyBrightness   lux                            TSL2591
  Temperature     deg C                          Modulino Thermo
  Humidity        %                              Modulino Thermo
  DewPoint        deg C                          Modulino Thermo
  Pressure        hPa (station, not sea level)   BMP388, only when one is fitted

ASCOM has no GPS device type, so GPS data is offered through Action():
  Action("GPS.Position", "")  -> JSON with lat/lon/alt/fix/sats/UTC
  Action("SQM.Reading", "")   -> JSON with the full SQM reading
"""
import json, socket, threading, time, uuid, os
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

now = time.time          # replaced by start(clock=...) with the GPS/NTP-checked clock

# Alpaca / ASCOM error numbers
OK = 0
NOT_IMPLEMENTED = 0x400
INVALID_VALUE = 0x401
NOT_CONNECTED = 0x407
INVALID_OPERATION = 0x40B
ACTION_NOT_IMPLEMENTED = 0x40C

OC_SENSORS = ["cloudcover", "dewpoint", "humidity", "pressure", "rainrate", "skybrightness",
              "skyquality", "skytemperature", "starfwhm", "temperature", "winddirection",
              "windgust", "windspeed"]
IMPLEMENTED = {
    "dewpoint": "Dew point from Modulino Thermo temperature and humidity (Magnus formula)",
    "humidity": "Modulino Thermo relative humidity",
    "skybrightness": "TSL2591 visible-channel illuminance, lux",
    "skyquality": "TSL2591 sky quality, mag/arcsec^2, calibrated, ~20 deg field of view",
    "temperature": "Modulino Thermo air temperature",
}
# sensors that exist only when the hardware is fitted: NotImplemented until they report
OPTIONAL = {
    "pressure": "BMP388 / BMP390 / BMP581 station pressure at the meter, hPa (not reduced to sea level)",
    "skytemperature": "MLX90614 IR sky temperature, deg C, as measured (the web page also shows it corrected for air temperature)",
    "cloudcover": "Cloud cover estimated from the MLX90614 corrected sky temperature, % (0 = clear, 100 = overcast)",
}


class AlpacaError(Exception):
    def __init__(self, num, msg):
        super().__init__(msg)
        self.num, self.msg = num, msg


class BadRequest(Exception):
    pass


class Device:
    """provider(): returns dict sensor -> (value or None, unix time or None),
    plus 'gps' and 'sqm' views for the actions."""

    def __init__(self, provider, unique_id, ui_port):
        self.provider = provider
        self.unique_id = unique_id
        self.ui_port = ui_port
        self.connected = False
        self.lock = threading.Lock()

    def _need_connected(self):
        if not self.connected:
            raise AlpacaError(NOT_CONNECTED, "Not connected")

    def _sensor(self, name):
        self._need_connected()
        vals = self.provider()
        if name in OPTIONAL and name not in vals:
            raise AlpacaError(NOT_IMPLEMENTED, f"{name} is not available: no sensor fitted")
        v, _ = vals.get(name, (None, None))
        if v is None:
            raise AlpacaError(INVALID_OPERATION, f"No {name} reading available yet")
        return float(v)

    def _sensor_name(self, p):
        if "sensorname" not in p:
            raise BadRequest("Missing SensorName parameter")
        return p["sensorname"].strip().lower()

    # dispatch -----------------------------------------------------------
    def get(self, member, p):
        m = member
        if m == "connected":
            return self.connected
        if m == "connecting":
            return False
        if m == "description":
            return ("Sky quality meter (TSL2591), temperature/humidity (Modulino Thermo), GPS, and when fitted "
                    "pressure (BMP388 / BMP390 / BMP581) and an MLX90614 IR cloud sensor, on an Arduino UNO Q")
        if m == "driverinfo":
            return "SQM Meter Alpaca device, Python on UNO Q Linux side"
        if m == "driverversion":
            return "1.1"
        if m == "interfaceversion":
            return 2
        if m == "name":
            return "SQM Meter"
        if m == "supportedactions":
            return ["GPS.Position", "SQM.Reading"]
        if m == "devicestate":
            self._need_connected()
            vals = self.provider()
            out = []
            for key, nm in (("cloudcover", "CloudCover"), ("dewpoint", "DewPoint"), ("humidity", "Humidity"),
                            ("pressure", "Pressure"), ("skybrightness", "SkyBrightness"), ("skyquality", "SkyQuality"),
                            ("skytemperature", "SkyTemperature"), ("temperature", "Temperature")):
                v, _ = vals.get(key, (None, None))
                if v is not None:
                    out.append({"Name": nm, "Value": v})
            times = [vals[k][1] for k in list(IMPLEMENTED) + list(OPTIONAL) if k in vals and vals[k][1]]
            if times:
                out.append({"Name": "TimeSinceLastUpdate", "Value": round(now() - max(times), 2)})
            out.append({"Name": "TimeStamp", "Value": datetime.fromtimestamp(now(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]})
            return out
        if m == "averageperiod":
            self._need_connected()
            return 0.0
        if m in IMPLEMENTED or m in OPTIONAL:
            return self._sensor(m)
        if m in OC_SENSORS:
            self._need_connected()
            raise AlpacaError(NOT_IMPLEMENTED, f"{m} is not implemented by this device")
        if m == "sensordescription":
            self._need_connected()
            s = self._sensor_name(p)
            if s in IMPLEMENTED:
                return IMPLEMENTED[s]
            if s in OPTIONAL and s in self.provider():
                return OPTIONAL[s]
            if s in OC_SENSORS:
                raise AlpacaError(NOT_IMPLEMENTED, f"{s} is not implemented by this device")
            raise AlpacaError(INVALID_VALUE, f"Unknown sensor name '{s}'")
        if m == "timesincelastupdate":
            self._need_connected()
            s = self._sensor_name(p)
            vals = self.provider()
            if s == "":
                times = [vals[k][1] for k in IMPLEMENTED if k in vals and vals[k][1]]
            elif s in IMPLEMENTED or (s in OPTIONAL and s in vals):
                times = [vals.get(s, (None, None))[1]] if vals.get(s, (None, None))[1] else []
            elif s in OC_SENSORS:
                raise AlpacaError(NOT_IMPLEMENTED, f"{s} is not implemented by this device")
            else:
                raise AlpacaError(INVALID_VALUE, f"Unknown sensor name '{s}'")
            if not times:
                raise AlpacaError(INVALID_OPERATION, "No reading available yet")
            return round(now() - max(times), 2)
        raise BadRequest(f"Unknown member '{member}'")

    def put(self, member, p):
        m = member
        if m == "connected":
            if "connected" not in p:
                raise BadRequest("Missing Connected parameter")
            v = p["connected"].strip().lower()
            if v not in ("true", "false"):
                raise BadRequest(f"Connected must be True or False, got '{p['connected']}'")
            self.connected = v == "true"
            return None
        if m == "connect":
            self.connected = True
            return None
        if m == "disconnect":
            self.connected = False
            return None
        if m == "action":
            self._need_connected()
            if "action" not in p:
                raise BadRequest("Missing Action parameter")
            a = p["action"].strip().lower()
            if a == "gps.position":
                return json.dumps(self.provider().get("gps_view", {}))
            if a == "sqm.reading":
                return json.dumps(self.provider().get("sqm_view", {}))
            raise AlpacaError(ACTION_NOT_IMPLEMENTED, f"Action '{p['action']}' is not supported")
        if m in ("commandblind", "commandbool", "commandstring"):
            self._need_connected()
            raise AlpacaError(NOT_IMPLEMENTED, f"{m} is not implemented")
        if m == "averageperiod":
            self._need_connected()
            if "averageperiod" not in p:
                raise BadRequest("Missing AveragePeriod parameter")
            try:
                v = float(p["averageperiod"])
            except ValueError:
                raise BadRequest("AveragePeriod must be a number")
            if v != 0.0:
                raise AlpacaError(INVALID_VALUE, "Only AveragePeriod = 0 (instantaneous) is supported")
            return None
        if m == "refresh":
            self._need_connected()
            return None
        raise BadRequest(f"Unknown member '{member}'")


def start(provider, port=11111, discovery_port=32227, ui_port=5001, id_file=None, clock=None):
    global now
    if clock:
        now = clock
    uid = None
    if id_file:
        try:
            uid = open(id_file).read().strip() or None
        except OSError:
            pass
        if not uid:
            uid = str(uuid.uuid4())
            try:
                with open(id_file, "w") as f:
                    f.write(uid)
            except OSError:
                pass
    dev = Device(provider, uid or str(uuid.uuid4()), ui_port)
    stid = [0]
    stid_lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _params(self, method):
            q = {k.lower(): v[-1] for k, v in parse_qs(urlparse(self.path).query, keep_blank_values=True).items()}
            if method == "PUT":
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode("utf-8", "replace") if n else ""
                q = {k.lower(): v[-1] for k, v in parse_qs(body, keep_blank_values=True).items()}
            return q

        def _send(self, code, body, ctype="application/json"):
            b = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _reply(self, p, value=None, err=OK, msg="", include_value=True):
            with stid_lock:
                stid[0] += 1
                s = stid[0]
            try:
                ctid = int(p.get("clienttransactionid", "0"))
                if ctid < 0 or ctid > 4294967295:
                    ctid = 0
            except ValueError:
                ctid = 0
            out = {"ClientTransactionID": ctid, "ServerTransactionID": s,
                   "ErrorNumber": err, "ErrorMessage": msg}
            if include_value and err == OK and value is not None:
                out["Value"] = value
            self._send(200, json.dumps(out))

        def _route(self, method):
            path = urlparse(self.path).path.rstrip("/").lower()
            parts = path.strip("/").split("/")
            try:
                p = self._params(method)
            except Exception:
                return self._send(400, "Bad request", "text/plain")
            if parts[:1] == ["management"] and method == "GET":
                if parts == ["management", "apiversions"]:
                    return self._reply(p, [1])
                if parts == ["management", "v1", "description"]:
                    return self._reply(p, {"ServerName": "SQM Meter (Arduino UNO Q)", "Manufacturer": "DIY",
                                           "ManufacturerVersion": "1.0", "Location": socket.gethostname()})
                if parts == ["management", "v1", "configureddevices"]:
                    return self._reply(p, [{"DeviceName": "SQM Meter", "DeviceType": "ObservingConditions",
                                            "DeviceNumber": 0, "UniqueID": dev.unique_id}])
            if parts[:1] == ["setup"] and method == "GET":
                host = (self.headers.get("Host") or "localhost").split(":")[0]
                url = f"http://{host}:{dev.ui_port}/"
                return self._send(200, f'<!doctype html><meta charset="utf-8"><title>SQM Meter setup</title>'
                                       f'<p>Settings and calibration are on the meter\'s web page: <a href="{url}">{url}</a></p>',
                                  "text/html; charset=utf-8")
            if len(parts) == 5 and parts[:2] == ["api", "v1"]:
                _, _, dtype, dnum, member = parts
                if dtype != "observingconditions" or dnum != "0":
                    return self._send(400, f"No such device: {dtype}/{dnum}", "text/plain")
                try:
                    with dev.lock:
                        v = dev.get(member, p) if method == "GET" else dev.put(member, p)
                    return self._reply(p, v, include_value=method == "GET" or member == "action")
                except AlpacaError as e:
                    return self._reply(p, err=e.num, msg=e.msg)
                except BadRequest as e:
                    return self._send(400, str(e), "text/plain")
                except Exception as e:                      # never drop the connection
                    return self._send(500, f"Internal error: {e}", "text/plain")
            self._send(400 if parts[:2] == ["api", "v1"] else 404, "Not found", "text/plain")

        def do_GET(self):
            self._route("GET")

        def do_PUT(self):
            self._route("PUT")

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def discovery():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", discovery_port))
        except OSError as e:
            print(f"Alpaca discovery disabled ({e}); add the device manually by IP")
            return
        reply = json.dumps({"AlpacaPort": port}).encode()
        while True:
            data, addr = s.recvfrom(1024)
            if data.startswith(b"alpacadiscovery1"):
                s.sendto(reply, addr)
    threading.Thread(target=discovery, daemon=True).start()
    return dev
