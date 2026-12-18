#!/usr/bin/env python3
"""ASCOM Alpaca discovery responder for the SQM meter.

App Lab runs the app's Python inside a Docker container, and Docker does not
forward UDP *broadcasts* into containers, so the app's own discovery listener
never hears the ASCOM Chooser. This runs on the board itself (outside the
container), answers discovery on UDP 32227, and points clients at the
Alpaca HTTP port (11111), which Docker does forward.
"""
import json, socket

ALPACA_PORT = 11111
DISCOVERY_PORT = 32227

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
s.bind(("", DISCOVERY_PORT))
reply = json.dumps({"AlpacaPort": ALPACA_PORT}).encode()
print(f"Alpaca discovery responder on udp/{DISCOVERY_PORT} -> tcp/{ALPACA_PORT}", flush=True)
while True:
    data, addr = s.recvfrom(1024)
    if data.startswith(b"alpacadiscovery1"):
        s.sendto(reply, addr)
