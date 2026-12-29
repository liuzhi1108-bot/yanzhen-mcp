# yanzhen-mcp

An MCP server for the Yanzhen verification API ([yanzhen.dev](https://yanzhen.dev)):
any MCP-capable agent can call the email / phone / IP verification endpoints
directly instead of hand-rolling HTTP requests.

Source-available wrapper around a hosted API. The server itself is MIT-licensed;
the verification API is a separate hosted service (free API key available at
https://yanzhen.dev).

**Version 0.2.0** — rebuilt on the official Python MCP SDK, speaking MCP
protocol **2026-07-28** (stateless core + `server/discover`, with a dual-era
fallback for legacy `initialize` clients), and shipping a batch-verification
playbook via **Skills over MCP (SEP-2640)**.

## Tools (1:1 with the production API)

| MCP tool | API | Input | Billing |
|---|---|---|---|
| `verify_email` | `POST /v1/verify/email` | `{"email": "..."}` | Conclusive verdict 1 credit, unknown 0 |
| `verify_phone` | `POST /v1/verify/phone` | `{"phone": "..."}` | Same |
| `verify_ip` | `POST /v1/verify/ip` | `{"ip": "..."}` | Same |

Responses are the API's raw JSON: `status` (valid / valid_format / invalid /
risky / unknown), `reason`, `cost`, `credits_remaining`, etc. When evidence is
insufficient the API returns `unknown` and charges 0 credits; the server passes
responses through unchanged and never fabricates a verdict.

## Skills over MCP (SEP-2640)

The server ships an operations manual as a skill, served through the official
SDK's Skills extension (`io.modelcontextprotocol/skills`):

- `skills/list` / `skills/get`: enumerate and fetch the skill manifest
  (with byte size and `sha256` digest).
- `resources/read`: fetch the manual text itself.
- Skill: `yanzhen-batch-verify` —
  `skill://yanzhen-batch-verify/SKILL.md` (source:
  [`skills/yanzhen-batch-verify/SKILL.md`](skills/yanzhen-batch-verify/SKILL.md)).
  It covers local dedupe/normalisation before batch runs, how to use the
  zero-cost `unknown` rule, the sandbox test inputs, credit-saving rules and
  the endpoints' capability boundaries.

## Configuration

Environment variables:

- `YANZHEN_API_KEY` (required): your Yanzhen API key, sent as the `X-API-Key`
  header. Never hard-coded or logged. Get a free key at https://yanzhen.dev.
- `YANZHEN_API_BASE` (optional): default `https://api.yanzhen.dev`.
- `YANZHEN_TIMEOUT` (optional): default 30 seconds.

Client configuration example (stdio):

```json
{
  "mcpServers": {
    "yanzhen": {
      "command": "/path/to/.venv/bin/python",
      "args": ["/path/to/yanzhen-mcp/server.py"],
      "env": { "YANZHEN_API_KEY": "yz_your_key_here" }
    }
  }
}
```

Requirements: Python 3.10+ and the pinned dependencies in
[`requirements.txt`](requirements.txt) (official MCP SDK `mcp==2.4.1`) —
install with `pip install -r requirements.txt`, ideally in a virtualenv.

## Credits and buying

- A free API key from [yanzhen.dev](https://yanzhen.dev) includes **200 credits**.
- Each conclusive verdict costs **1 credit**; `unknown` results cost **0**.
- **Starter pack: ¥49 for 1,000 credits, never expires.** Subscription plans
  (Starter / Growth / Pro) are listed at yanzhen.dev.
- To buy: follow the purchase instructions on yanzhen.dev — payment is taken
  via WeChat and the credits are activated the same day.

## Sandbox test inputs (no charge, no probing)

With your own key, the API short-circuits these inputs to fixed results
(`sandbox: true`, `cost: 0`):

- Email: `valid@ / invalid@ / unknown@ / disposable@ / catchall@demo.yanzhen.dev`
  (plus `quota402@demo.yanzhen.dev`, which simulates an insufficient-balance 402)
- Phone: `19900000001` (valid_format) / `19900000002` (invalid) / `19900000003` (unknown)
- IP: `203.0.113.10` (datacenter) / `203.0.113.11` (tor_exit) / `203.0.113.12` (unknown)

## Notes

- The phone endpoint checks format, number segment and original carrier only;
  it does not check live network status, and the current carrier after number
  porting is returned as unknown.
- Queries are not stored by this server; it only forwards the API response to
  the caller.

## License

MIT — see [LICENSE](LICENSE).
