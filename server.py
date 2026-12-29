#!/usr/bin/env python3
"""yanzhen-mcp — MCP server wrapping the Yanzhen verification API (yanzhen.dev).

Tools (1:1 with the production API, server_v3):
  verify_email  -> POST /v1/verify/email  {"email": ...}
  verify_phone  -> POST /v1/verify/phone  {"phone": ...}
  verify_ip     -> POST /v1/verify/ip     {"ip": ...}

Auth: the API key is read from the YANZHEN_API_KEY environment variable and
sent as the X-API-Key header. It is never hard-coded or logged.
Base URL: YANZHEN_API_BASE (default https://api.yanzhen.dev).
Timeout:  YANZHEN_TIMEOUT  (default 30 seconds).

Billing (per production rules): a conclusive verdict costs 1 credit;
"unknown" costs 0. Sandbox inputs (e.g. valid@demo.yanzhen.dev,
19900000001, 203.0.113.10) are short-circuited by the API itself:
fixed result, cost 0, response carries sandbox:true.

Protocol: MCP 2026-07-28 (stateless per-request core + server/discover, with
dual-era fallback for legacy initialize clients) via the official Python MCP
SDK (`mcp`), plus Skills over MCP (SEP-2640: `skills/list`, `skills/get`,
`resources/read`, `resources/directory/read`).
Transport: stdio.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import anyio
import mcp_types as types
from mcp.extensions.skills.server import Skills
from mcp.server import Server, ServerRequestContext, apply_extensions
from mcp.server.stdio import stdio_server

SERVER_NAME = "yanzhen-mcp"
SERVER_VERSION = "0.2.0"
SKILLS_DIR = Path(__file__).resolve().parent / "skills"

# Source-of-truth tool definitions (identical to v0.1.0 — do not alter wording or schemas).
TOOLS: list[dict[str, Any]] = [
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

TOOL_MODELS: list[types.Tool] = [types.Tool.model_validate(tool) for tool in TOOLS]
TOOL_SCHEMAS: dict[str, dict[str, Any]] = {tool["name"]: tool["inputSchema"] for tool in TOOLS}

ENDPOINTS: dict[str, tuple[str, str]] = {
    "verify_email": ("/v1/verify/email", "email"),
    "verify_phone": ("/v1/verify/phone", "phone"),
    "verify_ip": ("/v1/verify/ip", "ip"),
}


def _api_base() -> str:
    return os.environ.get("YANZHEN_API_BASE", "https://api.yanzhen.dev").rstrip("/")


def _api_key() -> str:
    return os.environ.get("YANZHEN_API_KEY", "")


def _timeout() -> float:
    return float(os.environ.get("YANZHEN_TIMEOUT", "30"))


def call_api(tool_name: str, value: str) -> tuple[int, Any]:
    """Call the Yanzhen API. Returns (http_status, parsed_json_or_text)."""
    path, field = ENDPOINTS[tool_name]
    req = urllib.request.Request(
        _api_base() + path,
        data=json.dumps({field: value}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-API-Key": _api_key(),
            "User-Agent": f"{SERVER_NAME}/{SERVER_VERSION}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=_timeout()) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"error": "http_error", "detail": raw[:500]}


def _text_result(payload: Any, *, is_error: bool, indent: int | None = None) -> types.CallToolResult:
    return types.CallToolResult(
        content=[
            types.TextContent(
                type="text",
                text=json.dumps(payload, ensure_ascii=False, indent=indent),
            )
        ],
        is_error=is_error,
    )


def execute_tool(tool_name: str, args: dict[str, Any] | None) -> types.CallToolResult:
    """Execute one tool call; return an MCP CallToolResult."""
    if tool_name not in ENDPOINTS:
        return _text_result({"error": "unknown_tool", "tool": tool_name}, is_error=True)

    if not _api_key():
        return _text_result(
            {
                "error": "missing_api_key",
                "detail": "Set the YANZHEN_API_KEY environment variable.",
            },
            is_error=True,
        )

    _, field = ENDPOINTS[tool_name]
    value = (args or {}).get(field)
    if not value or not isinstance(value, str):
        return _text_result({"error": f"missing_field:{field}"}, is_error=True)

    try:
        status, body = call_api(tool_name, value)
    except Exception as e:  # network failure etc. — surface, never fake a verdict
        return _text_result(
            {"error": "api_unreachable", "detail": str(e)[:300]},
            is_error=True,
        )

    return _text_result(body, is_error=status >= 400, indent=2)


async def handle_list_tools(
    ctx: ServerRequestContext[Any],
    params: types.PaginatedRequestParams | None,
) -> types.ListToolsResult:
    return types.ListToolsResult(tools=TOOL_MODELS)


async def handle_call_tool(
    ctx: ServerRequestContext[Any],
    params: types.CallToolRequestParams,
) -> types.CallToolResult:
    return await anyio.to_thread.run_sync(execute_tool, params.name, params.arguments)


def create_server() -> Server[Any]:
    """Create and configure the yanzhen-mcp server (MCP 2026-07-28 + SEP-2640 Skills)."""
    server = Server(
        SERVER_NAME,
        version=SERVER_VERSION,
        get_tool_input_schema=TOOL_SCHEMAS.get,
        on_list_tools=handle_list_tools,
        on_call_tool=handle_call_tool,
    )
    apply_extensions(server, [Skills(SKILLS_DIR)])
    return server


async def serve_stdio() -> None:
    server = create_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def main() -> None:
    anyio.run(serve_stdio)


if __name__ == "__main__":
    main()
