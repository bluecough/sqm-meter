"""Model Context Protocol (MCP) endpoint for the SQM meter: Streamable HTTP transport, JSON replies.

An AI assistant (Claude Desktop, Claude Code, ...) connects to  http://<board-ip>:5001/mcp  and can
then call the tools below. All tools only read: nothing here changes the meter, its calibration or
its logs. Like the web page, the endpoint has no password, so keep the board on your own network.

Protocol: JSON-RPC 2.0 over HTTP POST (MCP spec 2025-06-18, also answers 2025-03-26 / 2024-11-05
clients). Each POST carries one message or a batch; requests get a JSON reply, notifications 202.
"""
import json

PROTOCOLS = ["2025-06-18", "2025-03-26", "2024-11-05"]
SERVER = {"name": "sqm-meter", "title": "SQM meter", "version": "1.0"}
INSTRUCTIONS = (
    "Tools for a DIY sky quality meter (TSL2591 light sensor behind a 20-degree tube, Modulino "
    "temperature/humidity, GPS, and when fitted a BMP388 / BMP390 / BMP581 barometer, an MLX90614 IR "
    "cloud sensor and an accelerometer for telescope motion) on an Arduino UNO Q. Sky brightness "
    "is in mag/arcsec^2: larger is darker (about 22 is pristine, 18 is suburban/moonlit). Temperatures "
    "are in degrees C. Times are Unix seconds and UTC ISO strings. A 'night' runs from local noon to "
    "noon and is named by the date it starts. Start with get_current; use get_tonight for twilight "
    "and Moon times and list_nights / get_night for past nights.")


def _err(i, code, msg):
    return {"jsonrpc": "2.0", "id": i, "error": {"code": code, "message": msg}}


class Server:
    """tools: name -> (description, input JSON schema, function(args) -> JSON-able result)."""

    def __init__(self, tools):
        self.tools = tools

    def _call(self, params):
        name = params.get("name")
        args = params.get("arguments") or {}
        if name not in self.tools:
            raise KeyError(name)
        try:
            out = self.tools[name][2](args)
        except Exception as e:                          # a tool failure is a result the model can read
            return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
        text = json.dumps(out, separators=(",", ":"), default=str)
        res = {"content": [{"type": "text", "text": text}]}
        if isinstance(out, dict):
            res["structuredContent"] = out
        return res

    def _one(self, m):
        if not isinstance(m, dict) or m.get("jsonrpc") != "2.0" or "method" not in m:
            return _err(m.get("id") if isinstance(m, dict) else None, -32600, "Invalid request")
        i, method, params = m.get("id"), m["method"], m.get("params") or {}
        if i is None:                                    # notification (initialized, cancelled, ...)
            return None
        if method == "initialize":
            v = params.get("protocolVersion")
            return {"jsonrpc": "2.0", "id": i, "result": {
                "protocolVersion": v if v in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER, "instructions": INSTRUCTIONS}}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": i, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": i, "result": {"tools": [
                {"name": n, "description": d, "inputSchema": s,
                 "annotations": {"readOnlyHint": True, "openWorldHint": False}}
                for n, (d, s, _) in self.tools.items()]}}
        if method == "tools/call":
            try:
                return {"jsonrpc": "2.0", "id": i, "result": self._call(params)}
            except KeyError:
                return _err(i, -32602, f"Unknown tool: {params.get('name')}")
        if method in ("resources/list", "prompts/list"):
            return {"jsonrpc": "2.0", "id": i, "result": {method.split("/")[0]: []}}
        return _err(i, -32601, f"Method not found: {method}")

    def handle(self, raw):
        """raw request body -> (HTTP status, reply bytes or None)."""
        try:
            msg = json.loads(raw or b"null")
        except ValueError:
            return 400, json.dumps(_err(None, -32700, "Parse error")).encode()
        if isinstance(msg, list):
            out = [r for r in (self._one(m) for m in msg) if r is not None]
            return (200, json.dumps(out).encode()) if out else (202, None)
        r = self._one(msg)
        return (202, None) if r is None else (200, json.dumps(r, default=str).encode())


def obj(props=None, required=None):
    s = {"type": "object", "properties": props or {}, "additionalProperties": False}
    if required:
        s["required"] = required
    return s
