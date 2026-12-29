---
name: yanzhen-batch-verify
description: "yanzhen-mcp 批量核验邮箱、电话、IP 名单的操作手册：本地去重与规范化、unknown 零扣点规则、沙盒输入表、省点策略与能力边界。"
---

# 验真（yanzhen.dev）批量验名单打法手册

本手册面向调用 `yanzhen-mcp`（`verify_email` / `verify_phone` / `verify_ip`）的 agent 与批量核验流程，帮助你在跑真名单前把链路测通、把点数花在刀刃上，并严守接口能力边界。新用户免费 200 点，可先用免费点数跑通样本、摸清命中率再上量（计费口径见第 2、4 节）。

## 1. 先去重、再规范化、最后送验

同一个值重复送验会重复扣点（每次确定结论扣 1 点），纯属浪费。在发起任何批量核验前，**必须先在本地做规范化与去重**：

| 字段类型 | 对应工具 | 本地规范化规则 | 去重键 |
|---|---|---|---|
| 邮箱 | `verify_email` | 去除首尾空白，整体转小写（`strip().lower()`） | 规范化后的邮箱字符串 |
| 电话 | `verify_phone` | 去除空格、短横线 `-`、括号 `()`、点号 `.` 等分隔符；国际号码保留开头的 `+` | 清洗后的纯号码串 |
| IP | `verify_ip` | 仅去除首尾空白，**地址本身保持原样** | 原始 IP 字符串 |

批量处理建议维护一张「规范化值 → 原始行列表」的映射表：每个唯一值只调用一次 API，拿到结果后再回填到所有对应原始行。

## 2. 「判不出不扣点（unknown, cost=0）」怎么用

验真 API 遵循「确定结论才计费，证据不足不扣点」规则：当 API 返回 `status: "unknown"` 时，`cost` 为 `0`，不扣减额度。

- **善用零扣点探路**：对于来源不明、可能存在大量无法确认项的名单，可以放心送验探路——判不出不会烧点数。
- **不要对同一个 `unknown` 反复重试**：`unknown` 表示当前规则或探测条件下证据不足（如目标邮箱服务器限频/灰名单、携号转网现归属不可知、IP 段无足够情报），短时间内对同一值反复重调只会白白消耗耗时和接口速率配额。
- **先跑通格式再上量**：在跑真名单前，先用沙盒输入（见第 3 节）或现有可用额度跑几条样本，确认入参字段、返回 JSON 解析逻辑和错误处理分支无误，再启动批量任务。

## 3. 沙盒测试输入表（先跑通链路，再上真名单）

使用任意有效 `YANZHEN_API_KEY` 调用以下沙盒输入，API 会在最外层直接短路返回固定结果，响应携带 `sandbox: true` 与 `cost: 0`，**不扣点、不发起真实网络探测**。务必先用本表把正常返回、风险分支与 402 停批逻辑全部跑通，再切到真实名单。

### 邮箱（`verify_email`）

| 沙盒输入 | 预期行为 / 典型返回 | 用途 |
|---|---|---|
| `valid@demo.yanzhen.dev` | 固定 `valid`，`sandbox: true`，`cost: 0` | 联调正常有效路径 |
| `invalid@demo.yanzhen.dev` | 固定 `invalid`，`sandbox: true`，`cost: 0` | 联调无效拦截路径 |
| `unknown@demo.yanzhen.dev` | 固定 `unknown`，`sandbox: true`，`cost: 0` | 联调零扣点未知分支 |
| `disposable@demo.yanzhen.dev` | 固定 `risky`（一次性邮箱，`reason: disposable_domain`），`sandbox: true`，`cost: 0` | 联调临时邮箱风控分支 |
| `catchall@demo.yanzhen.dev` | 固定 `unknown`（catch-all 域，`reason: catch_all_domain`），`sandbox: true`，`cost: 0` | 联调泛收域处理逻辑 |
| `quota402@demo.yanzhen.dev` | 返回 HTTP 402（工具 `isError: true`） | **必测**：联调余额不足立即停批 |

### 电话（`verify_phone`）

| 沙盒输入 | 预期行为 / 典型返回 | 用途 |
|---|---|---|
| `19900000001` | 固定 `valid_format`，`sandbox: true`，`cost: 0` | 联调格式/号段有效路径 |
| `19900000002` | 固定 `invalid`，`sandbox: true`，`cost: 0` | 联调无效号码路径 |
| `19900000003` | 固定 `unknown`，`sandbox: true`，`cost: 0` | 联调未知分支 |

### IP（`verify_ip`）

| 沙盒输入 | 预期行为 / 典型返回 | 用途 |
|---|---|---|
| `203.0.113.10` | 固定 `risky`（`ip_type: datacenter`），`sandbox: true`，`cost: 0` | 联调数据中心 IP 识别 |
| `203.0.113.11` | 固定 `risky`（`ip_type: tor_exit`），`sandbox: true`，`cost: 0` | 联调 Tor 出口识别分支 |
| `203.0.113.12` | 固定 `unknown`，`sandbox: true`，`cost: 0` | 联调未知分支 |

## 4. 省点规则（批量作业最佳实践）

1. **确定结论才扣 1 点**：只有得出确定结论（如 `valid` / `valid_format` / `invalid` / `risky` 等）才会扣 1 点，`unknown` 与沙盒输入均记 `cost: 0`。
2. **先小样抽测估命中率**：面对大批量陌生名单，不要一上来全量开跑。先随机抽 20～50 条唯一值试跑，观察有效率、无效比例和 `unknown` 占比，核算预期点数消耗后再决定是否全量推进。
3. **结果落盘缓存，同值不重验**：每完成一条就把「规范化值 → API 原始返回 JSON」即时写入本地缓存（如 JSONL / SQLite）。二次运行、增量名单合并或中断续跑时先查本地缓存，命中即跳过，绝不对同一值二次付费。
4. **遇 402 余额不足立即停批**：当工具返回 `isError: true` 且响应体对应 HTTP 402（余额不足）时，**必须立即中止整批循环**，保存当前进度并提示补充额度；严禁忽略错误继续逐条硬撞剩余名单。
5. **留意剩余额度**：成功响应中的 `credits_remaining` 可用于监控剩余点数，在接近阈值时提前预警或分批暂停。

## 5. 能力边界与数据口径

- **电话只判格式与号段，不查在网状态**：`verify_phone` 校验中国手机/固话/虚拟运营商号段、原归属运营商以及国际号码格式（libphonenumber），**不检测号码是否停机、空号或在网**；携号转网后的现归属运营商无法由号段判定，按规则返回 `unknown`。
- **IP 是风险情报，不是实名信息**：`verify_ip` 输出云厂商网段（AWS/Azure/GCP/Aliyun/Tencent）、Tor 出口节点、数据中心/代理/住宅分类及 `risk_score`，用于注册与业务风控，**不提供实名身份或精确物理地址**。
- **返回原样透传，不做推测性改写**：`yanzhen-mcp` 只将 API 原始 JSON 响应透传给调用方，不修改结论、不伪造结果；agent 在汇总或决策时也应如实保留 `status`、`reason`、`cost` 等原始字段，不得把 `unknown` 擅自推断改写成 `valid` 或 `invalid`。
- **鉴权与隐私**：API Key 仅通过环境变量 `YANZHEN_API_KEY` 传入 `X-API-Key` 请求头，绝不写入提示词、日志或缓存文件。
