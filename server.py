#!/usr/bin/env python3
"""yanzhen-mcp — MCP server wrapping the Yanzhen verification API (yanzhen.dev).

Tools (1:1 with the production API, server_v3):
  verify_email  -> POST /v1/verify/email  {"email": ...}
  verify_phone  -> POST /v1/verify/phone  {"phone": ...}
  verify_ip     -> POST /v1/verify/ip     {"ip": ...}

Auth: the API key is read from the YANZHEN_API_KEY environment variable and
sent as the X-API-Key header. It is never hard-coded or logged.
Base URL: YANZHEN_API_BASE (default https://api.yanzhen.dev).

Billing (per production rules): a conclusive verdict costs 1 credit;
"unknown" costs 0. Sandbox inputs (e.g. valid@demo.yanzhen.dev,
19900000001, 203.0.113.10) are short-circuited by the API itself:
fixed result, cost 0, response carries sandbox:true.

Transport: stdio, newline-delimited JSON-RPC 2.0 (MCP). Stdlib only —
no third-party dependencies. Python 3.10+.
"""

import json
import os
import sys
import urllib.error
import urllib.request

API_BASE = os.environ.get("YANZHEN_API_BASE", "https://api.yanzhen.dev").rstrip("/")
API_KEY = os.environ.get("YANZHEN_API_KEY", "")
TIMEOUT = float(os.environ.get("YANZHEN_TIMEOUT", "30"))

SERVER_INFO = {"name": "yanzhen-mcp", "version": "0.1.0"}
PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "verify_email",
        "description": (
            "Verify an email address via Yanzhen (yanzhen.dev): syntax, domain/MX, "
            "disposable-domain detection and SMTP recipient probing. Returns status "
            "(valid / invalid / risky / unknown), score, reason and cost. "
            "A conclusive verdict costs 1 credit; unknown costs 0. "
            "Sandbox test input: valid@demo.yanzhen.dev (also invalid@, unknown@, "
            "disposable@, catchall@demo.yanzhen.dev) — fixed result, no charge."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "email": {"type": "string", "description": "Email address to verify"}
            },
            "required": ["email"],
        },
    },
    {
        "name": "verify_phone",
        "description": (
            "Verify a phone number via Yanzhen (yanzhen.dev): format and segment "
            "(号段) validity for Chinese mobile/landline/virtual-operator numbers, "
            "original carrier by segment, international numbers via libphonenumber. "
            "Returns status (valid_format / invalid / unknown), reason and cost. "
            "Does NOT check live network status; ported current carrier is unknown. "
            "Sandbox test inputs: 19900000001 (valid_format), 19900000002 (invalid), "
            "19900000003 (unknown) — fixed result, no charge."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "phone": {"type": "string", "description": "Phone number to verify"}
            },
            "required": ["phone"],
        },
    },
    {
        "name": "verify_ip",
        "description": (
            "IP intelligence via Yanzhen (yanzhen.dev): cloud provider ranges "
            "(AWS/Azure/GCP/Aliyun/Tencent), Tor exit nodes, datacenter/proxy and "
            "residential classification for registration risk control. Returns "
            "status (valid / risky / unknown), risk_score, ip_type, reason and cost. "
            "Sandbox test inputs: 203.0.113.10 (datacenter), 203.0.113.11 (tor_exit), "
            "203.0.113.12 (unknown) — fixed result, no charge."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ip": {"type": "string", "description": "IPv4/IPv6 address to look up"}
            },
            "required": ["ip"],
        },
    },
]

ENDPOINTS = {
    "verify_email": ("/v1/verify/email", "email"),
    "verify_phone": ("/v1/verify/phone", "phone"),
    "verify_ip": ("/v1/verify/ip", "ip"),
}


def call_api(tool_name, value):
    """Call the production API. Returns (http_status, parsed_json_or_text)."""
    path, field = ENDPOINTS[tool_name]
    req = urllib.request.Request(
        API_BASE + path,
        data=json.dumps({field: value}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-API-Key": API_KEY,
            "User-Agent": "yanzhen-mcp/0.1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"error": "http_error", "detail": raw[:500]}


def tool_result(tool_name, args):
    """Execute one tool call; return an MCP CallToolResult dict."""
    if not API_KEY:
        return {
            "content": [{"type": "text", "text": json.dumps(
                {"error": "missing_api_key",
                 "detail": "Set the YANZHEN_API_KEY environment variable."})}],
            "isError": True,
        }
    _, field = ENDPOINTS[tool_name]
    value = (args or {}).get(field)
    if not value or not isinstance(value, str):
        return {
            "content": [{"type": "text", "text": json.dumps(
                {"error": f"missing_field:{field}"})}],
            "isError": True,
        }
    try:
        status, body = call_api(tool_name, value)
    except Exception as e:  # network failure etc. — surface, never fake a verdict
        return {
            "content": [{"type": "text", "text": json.dumps(
                {"error": "api_unreachable", "detail": str(e)[:300]})}],
            "isError": True,
        }
    is_error = status >= 400
    return {
        "content": [{"type": "text", "text": json.dumps(
            body, ensure_ascii=False, indent=2)}],
        "isError": is_error,
    }


def handle(msg):
    """Handle one JSON-RPC message; return response dict or None (notification)."""
    method = msg.get("method", "")
    msg_id = msg.get("id")
    if method == "initialize":
        params = msg.get("params") or {}
        version = params.get("protocolVersion") or PROTOCOL_VERSION
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        }}
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        if name not in ENDPOINTS:
            return {"jsonrpc": "2.0", "id": msg_id, "result": {
                "content": [{"type": "text", "text": json.dumps(
                    {"error": "unknown_tool", "tool": name})}],
                "isError": True,
            }}
        return {"jsonrpc": "2.0", "id": msg_id,
                "result": tool_result(name, params.get("arguments"))}
    if msg_id is None:
        return None
    return {"jsonrpc": "2.0", "id": msg_id,
            "error": {"code": -32601, "message": f"method not found: {method}"}}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
