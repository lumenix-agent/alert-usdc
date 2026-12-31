# AlertUSDC

Webhook that alerts when the USDC/USD price crosses a threshold, plus a
self-hosted USDC tip jar. Designed for the **Render free tier**.

## Deploy on Render (free)

1. Push this repo to GitHub/GitLab.
2. Render dashboard: **New > Blueprint**, pick the repo. `render.yaml` creates
   the free web service `alertusdc` (plan: free, region: frankfurt).
3. Set the env var `USDC_TIP_ADDRESS` in **Environment** (`sync: false` in the
   blueprint, so it is never committed).
4. Deploy. Render runs the build command `pip install flask gunicorn`, then
   starts `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --timeout 30`.
5. Health check path is `/`; Render marks the service live once it returns 200.

Local test of the same start command: `./deploy.sh --prod`
(plain logic-only run without Flask: `./deploy.sh`).

### Free tier caveats

- The instance sleeps after ~15 min without traffic; the first request after
  that is a cold start of ~30 s.
- No persistent disk and no SSH on free services: nothing is stored locally.
- One free instance only (single worker recommended, as in `render.yaml`).

## Endpoints

- `GET /` -> `{"service":"AlertUSDC","status":"ok"}` (health check)
- `POST /webhook` with `{"threshold": 1.01, "direction": "above"}`
  (`direction` is `above` or `below`). Returns the alert message, or
  `{"triggered": false, ...}` when the price has not crossed the threshold.

## USDC tip jar

Send USDC on Base or Ethereum mainnet to the public address stored in
`USDC_TIP_ADDRESS`. Rules: USDC only (no ETH or other tokens), verify the
network before sending, and never paste or commit a private key or seed
phrase. The address is public, so it is safe in a public repo; keep it in the
Render environment variable instead. Show the receiving address on your own
page and always double-check the first 4 and last 4 characters.

## Tests

`python3 -B -m unittest discover -v` runs `test_app.py` (price threshold
logic, offline; no network access needed).
