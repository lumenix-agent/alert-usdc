# AlertUSDC — Post-Deployment Plan

Operational checklist to run after the first Render deploy (`alertusdc`, free
tier, region frankfurt). Goal: know within minutes if the service breaks, if
tips arrive, and what users think.

## 1. Monitoring metrics

### Availability & health
- **Uptime** on `GET /` (expected body `{"service":"AlertUSDC","status":"ok"}`).
  Check every 5 min from an external free monitor (e.g. UptimeRobot/cron-job.org)
  so the free instance does not sleep and cold starts stay invisible to users.
- **Health-check latency (p50 / p95)** — alert if p95 > 2 s after warm-up.
- **Cold-start rate** — count of requests taking > 10 s (expected after ~15 min
  idle on the free tier). Track it, do not page on it.

### Application
- **`POST /webhook` volume** per hour, split by `direction` (`above` / `below`).
- **Trigger rate** = `triggered: true` / total webhook calls.
- **Error rate** — 4xx (malformed JSON, bad `direction`, missing `threshold`)
  and 5xx separately. Target: 0 % 5xx.
- **Response latency** p50 / p95 of `/webhook` (free tier budget: worker timeout 30 s).
- **Price-input failures** — upstream USDC/USD fetch errors; if > 5 % over 1 h,
  the alert logic is blind and must be treated as an incident.

### Platform (Render free tier)
- Build success/failure per deploy; keep the last green deploy hash.
- Memory and CPU usage — free instance has 512 MB; alert at 80 % memory.
- Restart count (should stay 0 outside deploys).

### Suggested alert thresholds
| Signal | Warning | Critical |
|---|---|---|
| Uptime check failed | 1 consecutive | 3 consecutive (15 min) |
| `/webhook` 5xx rate | > 2 % over 15 min | > 10 % over 5 min |
| `/webhook` p95 latency | > 5 s | > 20 s |
| Price fetch errors | > 5 % / 1 h | > 25 % / 15 min |

Logs: Render dashboard **Logs** (no persistent disk, so nothing is stored
locally — copy anything worth keeping into an external log/notes file).

## 2. Revenue tracking (USDC tip jar)

The only revenue stream is the public tip address in `USDC_TIP_ADDRESS`
(Base or Ethereum mainnet, USDC only).

- **Weekly check (Monday, 10:00)** — look up the address on a block explorer and
  record: balance, number of incoming USDC transfers, amounts, timestamps.
- **Ledger file** (kept outside the repo): date, tx hash, network, amount USDC,
  USD value at receipt, running total.
- **Metrics to follow**: total USDC received, tips per week, average tip size,
  unique senders, share of traffic converting to a tip (tips / weekly webhook calls).
- **Reconciliation rules**: count USDC only; ignore ETH or other tokens sent by
  mistake; verify network before crediting (Base vs Ethereum mainnet).
- **Security**: never commit a private key or seed phrase; the address is public,
  and no withdrawal action is ever performed from the app.

## 3. User feedback collection

- **In-product hook (cheap)**: the `GET /` response stays stable; add a
  `feedback` field only if it does not break the health check contract. Prefer
  pointing users to a GitHub Issues link in the README.
- **GitHub Issues** — templates for `bug`, `feature request`, `wrong alert`.
  Label and triage weekly.
- **Lightweight form** (1 question: "Did the alert reach you in time?") linked
  from the README and the landing page.
- **Direct channel** — monitor mentions of `AlertUSDC` and reply within 48 h.
- **Review cadence**: week 1 after launch, then monthly. For each cycle record
  count of new issues, top 3 pain points, and one shipped fix.

## 4. First-week runbook

- Day 1: confirm `/` returns 200, send a manual `/webhook` call for both
  directions, verify the tip address on the explorer.
- Day 2–7: check the dashboard daily (uptime, 5xx, latency, price-fetch errors),
  one revenue ledger entry, one feedback triage pass.
- End of week 1: write a short summary (uptime %, webhook calls, trigger rate,
  USDC received, top feedback) and pick the next single improvement.
