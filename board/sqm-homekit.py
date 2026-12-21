#!/usr/bin/env python3
"""Apple Home (HomeKit) bridge for the SQM meter.

Runs on the UNO Q's Linux host, not in the App Lab container: HomeKit finds accessories with
Bonjour (multicast), which Docker doesn't pass into the container. It polls the app's own API
on this board and shows up in the Home app as a bridge with:

  Outside Temperature   temperature sensor
  Outside Humidity      humidity sensor
  Dew Point             temperature sensor showing the dew point
  Sky Quality           light sensor whose value is the sky brightness in mag/arcsec^2
                        (HomeKit has no sky-quality type; Home shows it with a "lux" label)
  Sky Light             light sensor, real illuminance in lux from the TSL2591
  Dew Risk              leak sensor: "leak detected" when the temperature is within 2.5 C
                        of the dew point, so Home can notify you

Pairing state lives in STATE_DIR; delete accessory.state there to pair again from scratch.
"""
import json, logging, os, signal, threading, time, urllib.request

from pyhap.accessory import Accessory, Bridge
from pyhap.accessory_driver import AccessoryDriver
from pyhap.const import CATEGORY_SENSOR

API = os.environ.get("SQM_API", "http://127.0.0.1:5001/api/current")
STATE_DIR = os.environ.get("STATE_DIRECTORY", "/var/lib/sqm-homekit")
PORT = int(os.environ.get("SQM_HAP_PORT", "51826"))
POLL_S = 30

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("sqm-homekit")

_cache = {"t": 0.0, "data": None}
_lock = threading.Lock()

def current():
    """Latest /api/current, fetched at most every 10 s and shared by all accessories."""
    with _lock:                      # the accessories poll from worker threads
        if time.time() - _cache["t"] > 10:
            try:
                with urllib.request.urlopen(API, timeout=5) as r:
                    _cache["data"] = json.load(r)
            except (OSError, ValueError) as e:
                log.warning("can't read %s: %s", API, e)
                _cache["data"] = None
            _cache["t"] = time.time()
        return _cache["data"]


INACTIVE = object()      # read() result: sensor fine, but its value would mislead (e.g. sky quality by day)


class Sensor(Accessory):
    """One HomeKit service with a value and a fault flag; subclasses say where the value comes from."""
    category = CATEGORY_SENSOR
    SERVICE = CHAR = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        svc = self.add_preload_service(self.SERVICE, chars=["StatusFault", "StatusActive"])
        self.value = svc.configure_char(self.CHAR)
        self.fault = svc.configure_char("StatusFault")
        self.active = svc.configure_char("StatusActive")
        self.set_info_service(manufacturer="DIY", model="SQM meter (Arduino UNO Q)",
                              serial_number=self.display_name.replace(" ", "-").lower())

    def read(self, d):
        raise NotImplementedError

    @Accessory.run_at_interval(POLL_S)
    def run(self):
        d = current()
        v = self.read(d) if d else None
        if v is INACTIVE:                      # working, but nothing meaningful to report right now
            self.fault.set_value(0)
            self.active.set_value(False)
            return
        self.active.set_value(v is not None)
        self.fault.set_value(0 if v is not None else 1)
        if v is not None:
            self.value.set_value(v)


class Temperature(Sensor):
    SERVICE, CHAR = "TemperatureSensor", "CurrentTemperature"
    def read(self, d):
        e = d.get("environment") or {}
        return round(e["temp_c"], 1) if e.get("ok") and not e.get("stale") and e.get("temp_c") is not None else None


class Humidity(Sensor):
    SERVICE, CHAR = "HumiditySensor", "CurrentRelativeHumidity"
    def read(self, d):
        e = d.get("environment") or {}
        return round(min(100.0, max(0.0, e["rh"]))) if e.get("ok") and not e.get("stale") and e.get("rh") is not None else None


class DewPoint(Sensor):
    SERVICE, CHAR = "TemperatureSensor", "CurrentTemperature"
    def read(self, d):
        e = d.get("environment") or {}
        return round(e["dewpoint_c"], 1) if e.get("ok") and not e.get("stale") and e.get("dewpoint_c") is not None else None


class SkyQuality(Sensor):
    SERVICE, CHAR = "LightSensor", "CurrentAmbientLightLevel"
    def read(self, d):
        q, t = d.get("sqm") or {}, d.get("tsl2591") or {}
        if (d.get("sky") or {}).get("phase") == "day" or t.get("saturated"):
            return INACTIVE          # daylight: a mag/arcsec² number in a "lux" field only confuses Siri
        if not q.get("available") or q.get("stale") or q.get("mpsas") is None:
            return None              # no reading: shown as a fault
        return round(q["mpsas"], 2)


class SkyLight(Sensor):
    SERVICE, CHAR = "LightSensor", "CurrentAmbientLightLevel"
    def read(self, d):
        t = d.get("tsl2591") or {}
        if not t.get("available") or t.get("stale"):
            return None
        if t.get("saturated"):
            return 100000.0
        lux = t.get("lux")
        return None if lux is None else min(100000.0, max(0.0001, round(lux, 4)))


class DewRisk(Sensor):
    SERVICE, CHAR = "LeakSensor", "LeakDetected"
    def read(self, d):
        e = d.get("environment") or {}
        if not e.get("ok") or e.get("stale") or e.get("dew_risk") is None:
            return None
        return 1 if e["dew_risk"] else 0


def main():
    os.makedirs(STATE_DIR, exist_ok=True)
    driver = AccessoryDriver(port=PORT, persist_file=os.path.join(STATE_DIR, "accessory.state"))
    bridge = Bridge(driver, "SQM Meter")
    bridge.set_info_service(manufacturer="DIY", model="SQM meter bridge", serial_number="sqm-bridge")
    for cls, name in ((Temperature, "Outside Temperature"), (Humidity, "Outside Humidity"), (DewPoint, "Dew Point"),
                      (SkyQuality, "Sky Quality"), (SkyLight, "Sky Light"), (DewRisk, "Dew Risk")):
        bridge.add_accessory(cls(driver, name))
    driver.add_accessory(accessory=bridge)
    code = driver.state.pincode.decode()
    with open(os.path.join(STATE_DIR, "setup-code.txt"), "w") as f:
        f.write(code + "\n")
    log.info("HomeKit setup code: %s (paired: %s)", code, bool(driver.state.paired_clients))
    signal.signal(signal.SIGTERM, driver.signal_handler)
    driver.start()


if __name__ == "__main__":
    main()
