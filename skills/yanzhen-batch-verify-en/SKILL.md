---
name: yanzhen-batch-verify-en
description: "Operational playbook for batch verifying email, phone, and IP lists with yanzhen-mcp: local deduplication and normalization, zero-charge unknown rules, sandbox test inputs, credit-saving practices, and API boundaries."
---

# yanzhen.dev Batch List Verification Playbook

This playbook is for agents and batch verification workflows calling `yanzhen-mcp` (`verify_email` / `verify_phone` / `verify_ip`). It helps you test your pipeline before running production lists, spend credits efficiently, and stay within the API's capability boundaries. Free tier: 200 credits for new users.

## 1. Deduplicate First, Normalize, Then Submit

Submitting the same value multiple times charges credits repeatedly (each conclusive result costs 1 credit), which wastes budget. Before starting any batch verification, **you must normalize and deduplicate locally**:

| Field Type | Tool | Local Normalization Rule | Deduplication Key |
|---|---|---|---|
| Email | `verify_email` | Trim leading/trailing whitespace and convert to lowercase (`strip().lower()`) | Normalized email string |
| Phone | `verify_phone` | Strip separators such as spaces, hyphens `-`, parentheses `()`, and dots `.`; keep the leading `+` for international numbers | Cleaned digit string |
| IP | `verify_ip` | Trim leading/trailing whitespace only; **keep the address itself unchanged** | Original IP string |

For batch processing, maintain a mapping table of `normalized value → list of original rows`. Call the API once per unique value, then backfill the result to all corresponding original rows.

## 2. How to Use Zero-Charge `unknown` Results (`unknown, cost=0`)

The yanzhen API only charges for conclusive results; unknown results are not charged. When the API returns `status: "unknown"`, `cost` is `0` and no credits are deducted.

- **Probe unfamiliar lists at zero cost:** For lists from unknown sources that may contain many unverifiable entries, you can submit them to probe safely—inconclusive results do not consume credits.
- **Do not repeatedly retry the same `unknown`:** `unknown` means there is insufficient evidence under the current rules or probing conditions (e.g., rate limiting or greylisting on the target mail server, unknown current carrier after number portability, or insufficient intelligence on the IP range). Repeatedly re-calling the same value in a short window only wastes latency and API rate limit quota.
- **Validate formatting before scaling up:** Before running a live list, run a few sandbox inputs (see Section 3) or sample calls with existing credits to confirm input field formatting, JSON response parsing, and error-handling branches.

## 3. Sandbox Test Inputs (Verify Pipeline Before Live Runs)

Call the following sandbox inputs with any valid `YANZHEN_API_KEY`. The API short-circuits at the outermost layer and returns fixed responses with `sandbox: true` and `cost: 0`—**no credits are charged and no real network probes are sent**. Always run through the normal, risk, and 402 stop-batch paths using this table before switching to real lists.

### Email (`verify_email`)

| Sandbox Input | Expected Behavior / Typical Return | Purpose |
|---|---|---|
| `valid@demo.yanzhen.dev` | Fixed `valid`, `sandbox: true`, `cost: 0` | Test normal valid path |
| `invalid@demo.yanzhen.dev` | Fixed `invalid`, `sandbox: true`, `cost: 0` | Test invalid interception path |
| `unknown@demo.yanzhen.dev` | Fixed `unknown`, `sandbox: true`, `cost: 0` | Test zero-charge unknown branch |
| `disposable@demo.yanzhen.dev` | Fixed `risky` (disposable email, `reason: disposable_domain`), `sandbox: true`, `cost: 0` | Test disposable email risk branch |
| `catchall@demo.yanzhen.dev` | Fixed `unknown` (catch-all domain, `reason: catch_all_domain`), `sandbox: true`, `cost: 0` | Test catch-all domain handling |
| `quota402@demo.yanzhen.dev` | Returns HTTP 402 (tool `isError: true`) | **Required test:** verify immediate batch stop on insufficient credits |

### Phone (`verify_phone`)

| Sandbox Input | Expected Behavior / Typical Return | Purpose |
|---|---|---|
| `19900000001` | Fixed `valid_format`, `sandbox: true`, `cost: 0` | Test valid format/prefix path |
| `19900000002` | Fixed `invalid`, `sandbox: true`, `cost: 0` | Test invalid number path |
| `19900000003` | Fixed `unknown`, `sandbox: true`, `cost: 0` | Test unknown branch |

### IP (`verify_ip`)

| Sandbox Input | Expected Behavior / Typical Return | Purpose |
|---|---|---|
| `203.0.113.10` | Fixed `risky` (`ip_type: datacenter`), `sandbox: true`, `cost: 0` | Test datacenter IP detection |
| `203.0.113.11` | Fixed `risky` (`ip_type: tor_exit`), `sandbox: true`, `cost: 0` | Test Tor exit node detection branch |
| `203.0.113.12` | Fixed `unknown`, `sandbox: true`, `cost: 0` | Test unknown branch |

## 4. Credit-Saving Rules (Batch Best Practices)

1. **Only conclusive results cost 1 credit:** Only conclusive outcomes (such as `valid` / `valid_format` / `invalid` / `risky`) deduct 1 credit. Both `unknown` results and sandbox inputs record `cost: 0`.
2. **Sample first to estimate hit rate:** For large, unfamiliar lists, do not run the entire list at once. Randomly sample 20–50 unique values first, observe the valid, invalid, and `unknown` ratios, and estimate expected credit consumption before committing to a full run.
3. **Cache results to disk and never re-verify the same value:** As each call completes, immediately write `normalized value → raw API JSON response` to a local cache (e.g., JSONL or SQLite). On re-runs, incremental list merges, or resume-after-interrupt, check the local cache first and skip hits so you never pay twice for the same value.
4. **Stop the batch immediately on HTTP 402:** When the tool returns `isError: true` and the response body indicates HTTP 402 (insufficient credits), **immediately abort the entire batch loop**, save current progress, and prompt to top up credits. Never ignore the error and keep hammering the remaining list item by item.
5. **Monitor remaining credits:** Use `credits_remaining` in successful responses to track your balance and alert or pause in batches as it approaches a threshold.

## 5. Capability Boundaries and Data Definitions

- **Phone checks format and prefix only, not live line status:** `verify_phone` validates Chinese mobile/landline/MVNO prefixes, original carrier allocation, and international number formatting (libphonenumber). It **does not check whether a number is disconnected, unassigned, or active on the network**. The current carrier of a ported number cannot be determined from its prefix alone and returns `unknown` per rule.
- **IP returns risk intelligence, not real-world identity:** `verify_ip` outputs cloud provider subnets (AWS/Azure/GCP/Aliyun/Tencent), Tor exit nodes, datacenter/proxy/residential classifications, and `risk_score` for signup and business risk control. It **does not provide real-name identity or exact physical addresses**.
- **Raw passthrough with no speculative rewriting:** `yanzhen-mcp` passes the raw API JSON response directly to the caller without modifying conclusions or fabricating results. When summarizing or making decisions, agents should also preserve the original `status`, `reason`, `cost`, and other fields verbatim, and must never infer or rewrite `unknown` as `valid` or `invalid`.
- **Authentication and privacy:** The API key is passed solely via the `YANZHEN_API_KEY` environment variable into the `X-API-Key` request header. Never write it into prompts, logs, or cache files.
