"""AlertUSDC: alert when the USDC price crosses a threshold."""
import html
import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from flask import Flask, Response, jsonify, request
except ImportError:  # Flask optional: core logic + stdlib server still work
    Flask = Response = jsonify = request = None

HAS_FLASK = Flask is not None
DEFAULT_PRICE_URL = "https://api.coinbase.com/v2/prices/USDC-USD/spot"
app = Flask(__name__) if HAS_FLASK else None


class UpstreamError(RuntimeError):
    """Raised when the price provider cannot be reached or parsed."""


def fetch_price(url=None, timeout=5.0):
    target = url or os.environ.get("COINBASE_PRICE_URL", DEFAULT_PRICE_URL)
    try:
        with urllib.request.urlopen(target, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
        return float(data["data"]["amount"])
    except Exception as exc:
        raise UpstreamError(f"price fetch failed: {exc}") from exc


def should_alert(price, threshold, direction="above"):
    if direction == "above":
        return price >= threshold
    if direction == "below":
        return price <= threshold
    raise ValueError(f"invalid direction: {direction}")


def build_alert(price, threshold, direction, symbol="USDC"):
    op = ">=" if direction == "above" else "<="
    msg = f"ALERT {symbol}: price {price:.4f} {op} threshold {threshold:.4f}"
    return {"symbol": symbol, "price": price, "threshold": threshold,
            "direction": direction, "triggered": True, "message": msg}


def evaluate(payload, price_getter=fetch_price):
    """Validate payload, fetch price and decide whether to alert."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    try:
        threshold = float(payload["threshold"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("threshold is required and must be a number") from exc
    direction = payload.get("direction", "above")
    if direction not in ("above", "below"):
        raise ValueError(f"invalid direction: {direction}")
    price = price_getter()
    if should_alert(price, threshold, direction):
        return build_alert(price, threshold, direction)
    return {"triggered": False, "price": price, "threshold": threshold,
            "direction": direction}


def tip_address():
    return os.environ.get("USDC_TIP_ADDRESS", "0xYourUsdcAddress")


def health_payload():
    return {"status": "ok", "service": "AlertUSDC", "flask": HAS_FLASK}


CURL_EXAMPLE = (
    "curl -X POST $BASE_URL/webhook \\\n"
    "  -H 'Content-Type: application/json' \\\n"
    "  -d '{\"threshold\": 1.0, \"direction\": \"above\"}'"
)

PAGE_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AlertUSDC - USDC price alerts</title>
<style>
:root{--bg:#0b1020;--card:#141b33;--fg:#e8edff;--muted:#93a0c8;--acc:#4f8cff;--ok:#2ecc8f}
*{box-sizing:border-box}body{margin:0;font:16px/1.55 system-ui,sans-serif;
background:radial-gradient(1200px 600px at 20% -10%,#1d2a55,var(--bg));color:var(--fg)}
main{max-width:760px;margin:0 auto;padding:56px 20px}
h1{font-size:2.4rem;margin:0 0 8px;letter-spacing:-.02em}
.tag{color:var(--muted);margin:0 0 32px}
.card{background:var(--card);border:1px solid #23305c;border-radius:16px;
padding:22px;margin:0 0 18px}
h2{font-size:1rem;margin:0 0 10px;color:var(--muted);text-transform:uppercase;letter-spacing:.08em}
code,pre{font-family:ui-monospace,Menlo,monospace}
pre{background:#0a0f1f;border-radius:12px;padding:14px;overflow:auto;color:#bcd0ff}
.addr{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.addr code{background:#0a0f1f;padding:10px 12px;border-radius:10px;word-break:break-all}
button{background:var(--acc);color:#fff;border:0;border-radius:10px;padding:10px 16px;
font-weight:600;cursor:pointer}button:active{transform:scale(.98)}
.pill{display:inline-flex;gap:8px;align-items:center;color:var(--ok);font-size:.9rem}
.pill::before{content:'';width:8px;height:8px;border-radius:50%;background:var(--ok)}
</style></head><body><main>
<h1>AlertUSDC</h1>
<p class="tag">Get alerted whenever the USDC price crosses your threshold.</p>
<div class="card"><h2>Status</h2>
<span class="pill">Live</span> &middot; <a href="/health" style="color:var(--acc)">/health</a>
&middot; <a href="/tip" style="color:var(--acc)">/tip</a></div>
<div class="card"><h2>Tip jar (USDC)</h2>
<div class="addr"><code id="tip">{TIP_ADDRESS}</code>
<button onclick="navigator.clipboard.writeText(document.getElementById('tip').innerText)">Copy address</button>
</div><p class="tag" style="margin:12px 0 0">ERC-20 / equivalent USDC only. Thank you!</p></div>
<div class="card"><h2>Trigger an alert with curl</h2><pre>{CURL_EXAMPLE}</pre></div>
</main></body></html>"""


def render_index_html():
    return PAGE_TEMPLATE.replace("{TIP_ADDRESS}", html.escape(tip_address())) \
        .replace("{CURL_EXAMPLE}", html.escape(CURL_EXAMPLE))


def dispatch(method, path, body=None):
    """Framework-agnostic router: returns (status, content_type, text)."""
    path = path.split("?")[0]
    if method == "GET" and path == "/":
        return 200, "text/html; charset=utf-8", render_index_html()
    if method == "GET" and path == "/health":
        return 200, "application/json", json.dumps(health_payload())
    if method == "GET" and path == "/tip":
        return 200, "application/json", json.dumps({"address": tip_address()})
    if method == "POST" and path == "/webhook":
        try:
            payload = json.loads(body or "")
        except ValueError:
            payload = None
        if payload is None:
            return 400, "application/json", json.dumps({"error": "invalid JSON body"})
        try:
            result = evaluate(payload)
        except ValueError as exc:
            return 400, "application/json", json.dumps({"error": str(exc)})
        except UpstreamError as exc:
            return 502, "application/json", json.dumps({"error": str(exc)})
        return 200, "application/json", json.dumps(result)
    return 404, "application/json", json.dumps({"error": "not found"})


def register_routes(flask_app):
    """Attach HTTP routes; only called when Flask is importable."""

    @flask_app.get("/")
    def index():
        return Response(render_index_html(), mimetype="text/html")

    @flask_app.get("/health")
    def health():
        return jsonify(health_payload())

    @flask_app.get("/tip")
    def tip():
        return jsonify({"address": tip_address()})

    @flask_app.post("/webhook")
    def webhook():
        payload = request.get_json(silent=True)
        if payload is None:
            return jsonify({"error": "invalid JSON body"}), 400
        try:
            result = evaluate(payload)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except UpstreamError as exc:
            return jsonify({"error": str(exc)}), 502
        return jsonify(result), 200


if HAS_FLASK:
    register_routes(app)


class _Handler(BaseHTTPRequestHandler):
    def _serve(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else None
        status, ctype, text = dispatch(method, self.path, body)
        raw = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._serve("GET")

    def do_POST(self):
        self._serve("POST")

    def log_message(self, *args):
        pass


def make_server(host="0.0.0.0", port=8080):
    """Stdlib fallback HTTP server, used when Flask is unavailable."""
    return ThreadingHTTPServer((host, port), _Handler)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    if HAS_FLASK:
        app.run(host="0.0.0.0", port=port)
    else:
        print(f"Flask not installed; serving stdlib fallback on :{port}")
        make_server(port=port).serve_forever()
