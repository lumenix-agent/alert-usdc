"""AlertUSDC core: depeg watchdog, config API, webhook delivery, HTTP router."""
import json
import os
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from flask import Flask, Response, request
except ImportError:  # pragma: no cover - depends on environment
    Flask = Response = request = None

import alert_config
from pages import render_index_html

HAS_FLASK = Flask is not None
DEFAULT_PRICE_URL = "https://api.coinbase.com/v2/prices/USDC-USD/spot"
PRICE_URLS = {
    "USDC": DEFAULT_PRICE_URL,
    "USDT": "https://api.coinbase.com/v2/prices/USDT-USD/spot",
    "DAI": "https://api.coinbase.com/v2/prices/DAI-USD/spot",
}
SUPPORTED_SYMBOLS = tuple(PRICE_URLS)
PRESET_DEVIATIONS = (0.25, 0.5, 1.0)
PEG = 1.0
app = Flask(__name__) if HAS_FLASK else None
_delivery_lock = threading.Lock()


class UpstreamError(RuntimeError):
    """Raised when the price provider or webhook target is unreachable."""


def fetch_price(url=None, timeout=5.0, symbol="USDC"):
    """Fetch the current stablecoin price from the configured provider."""
    if url is None:
        url = os.environ.get("COINBASE_PRICE_URL") or PRICE_URLS.get(
            symbol, DEFAULT_PRICE_URL)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
        return float(data["data"]["amount"])
    except Exception as exc:
        raise UpstreamError(f"price fetch failed: {exc}") from exc


def should_alert(price, threshold, direction="above"):
    """Return True when price crosses threshold (inclusive) for direction."""
    if direction == "above":
        return price >= threshold
    if direction == "below":
        return price <= threshold
    raise ValueError(f"invalid direction: {direction}")


def deviation_percent(price, peg=PEG):
    """Return the absolute deviation from the peg, in percent."""
    return abs(price - peg) * 100.0


def is_depegged(price, deviation, peg=PEG):
    """Return True when the price deviates from peg by >= deviation %."""
    # Round to absorb float noise (e.g. 0.9975 -> 0.25000000000000006).
    return round(deviation_percent(price, peg), 6) >= float(deviation)


def build_alert(price, threshold, direction, symbol="USDC"):
    """Build the alert payload delivered to the webhook."""
    op = ">=" if direction == "above" else "<="
    msg = f"ALERT {symbol}: price {price:.4f} {op} threshold {threshold:.4f}"
    return {"symbol": symbol, "price": price, "threshold": threshold,
            "direction": direction, "triggered": True, "message": msg}


def build_depeg_alert(price, deviation, symbol="USDC"):
    """Build a depeg alert payload (price moved >= deviation % from $1)."""
    actual = round(deviation_percent(price), 6)
    msg = (f"ALERT {symbol}: price {price:.4f} broke its $1 peg "
           f"({actual:.2f}% deviation >= {deviation:g}%)")
    return {"symbol": symbol, "price": price, "deviation": deviation,
            "actual_deviation": actual, "direction": "depeg",
            "triggered": True, "message": msg}


def _validate_symbol(payload):
    """Extract and validate the asset symbol from a payload."""
    symbol = str(payload.get("symbol", "USDC")).upper()
    if symbol not in SUPPORTED_SYMBOLS:
        raise ValueError(f"unsupported symbol: {symbol}")
    return symbol


def evaluate(payload, price_getter=None):
    """Validate an alert request, fetch the price, apply its threshold.

    Two modes: 'deviation' (percent away from the $1 peg) or the legacy
    'threshold'/'direction' pair.
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    symbol = _validate_symbol(payload)
    getter = price_getter or (lambda: fetch_price(symbol=symbol))
    price = getter()
    if "deviation" in payload:
        try:
            deviation = float(payload["deviation"])
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "deviation is required and must be a number") from exc
        if not deviation > 0:
            raise ValueError("deviation must be a positive number")
        if is_depegged(price, deviation):
            return build_depeg_alert(price, deviation, symbol)
        return {"triggered": False, "price": price, "symbol": symbol,
                "deviation": deviation,
                "actual_deviation": round(deviation_percent(price), 6)}
    try:
        threshold = float(payload["threshold"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("threshold is required and must be a number") from exc
    direction = payload.get("direction", "above")
    if direction not in ("above", "below"):
        raise ValueError(f"invalid direction: {direction}")
    if should_alert(price, threshold, direction):
        return build_alert(price, threshold, direction, symbol)
    return {"triggered": False, "price": price, "threshold": threshold,
            "direction": direction}


def send_webhook(url, result, timeout=5.0):
    """POST the alert payload to the webhook URL; return the HTTP status."""
    if not url:
        return None
    body = json.dumps(result).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, data=body, timeout=timeout) as response:
            return response.status
    except Exception as exc:
        raise UpstreamError(f"webhook delivery failed: {exc}") from exc


def _config_payload(config):
    """Build an evaluation payload from the saved configuration."""
    if config.get("deviation"):
        return {"symbol": config.get("symbol", "USDC"),
                "deviation": config["deviation"]}
    return {"symbol": config.get("symbol", "USDC"),
            "threshold": config["target_price"],
            "direction": config["direction"]}


def run_alert(payload, price_getter=None):
    """Evaluate a request (empty payload uses saved config) and deliver it."""
    with _delivery_lock:
        config = alert_config.get_config()
        if payload == {}:
            payload = _config_payload(config)
        result = evaluate(payload, price_getter)
        if result["triggered"] and config["webhook_url"]:
            result["webhook_url"] = config["webhook_url"]
            send_webhook(config["webhook_url"], result)
        return result


def build_test_payload(symbol="USDC"):
    """Build the sample payload used by 'Send test alert'."""
    return {"symbol": symbol, "test": True, "triggered": True,
            "price": 0.995, "deviation": 0.5, "direction": "depeg",
            "message": f"TEST ALERT {symbol}: this is a sample AlertUSDC "
                       "depeg notification."}


def send_test_alert():
    """POST a sample payload to the configured webhook to verify delivery."""
    config = alert_config.get_config()
    url = config.get("webhook_url")
    if not url:
        raise ValueError("no webhook_url configured")
    payload = build_test_payload(config.get("symbol", "USDC"))
    status = send_webhook(url, payload)
    return {"sent": True, "status": status, "payload": payload}


def tip_address():
    """Return the configured USDC tip-jar address."""
    return os.environ.get("USDC_TIP_ADDRESS", "0xYourUsdcAddress")


def health_payload():
    """Return the /health payload."""
    return {"status": "ok", "service": "AlertUSDC", "flask": HAS_FLASK,
            "symbols": list(SUPPORTED_SYMBOLS)}


def _json(status, payload):
    return status, "application/json", json.dumps(payload)


def _parse_json(body):
    """Parse a JSON body; raise ValueError when it is not valid JSON."""
    try:
        return json.loads(body or "")
    except ValueError as exc:
        raise ValueError("invalid JSON body") from exc


def dispatch(method, path, body=None):
    """Framework-agnostic router: returns (status, content_type, text)."""
    path = path.split("?")[0]
    if method == "GET" and path == "/":
        return 200, "text/html; charset=utf-8", render_index_html()
    if method == "GET" and path == "/health":
        return _json(200, health_payload())
    if method == "GET" and path == "/tip":
        return _json(200, {"address": tip_address()})
    if method == "GET" and path == "/api/config":
        return _json(200, alert_config.get_config())
    if method == "POST" and path == "/api/config":
        try:
            payload = _parse_json(body)
        except ValueError as exc:
            return _json(400, {"error": str(exc)})
        try:
            return _json(200, alert_config.update_config(payload))
        except ValueError as exc:
            return _json(400, {"error": str(exc)})
    if method == "POST" and path == "/api/test-alert":
        try:
            return _json(200, send_test_alert())
        except ValueError as exc:
            return _json(400, {"error": str(exc)})
        except UpstreamError as exc:
            return _json(502, {"error": str(exc)})
    if method == "POST" and path in ("/webhook", "/api/check"):
        if path == "/api/check":
            payload = {}
        else:
            try:
                payload = _parse_json(body)
            except ValueError as exc:
                return _json(400, {"error": str(exc)})
        try:
            return _json(200, run_alert(payload))
        except ValueError as exc:
            return _json(400, {"error": str(exc)})
        except UpstreamError as exc:
            return _json(502, {"error": str(exc)})
    return _json(404, {"error": "not found"})


def register_routes(flask_app):
    """Expose the same routes through Flask when it is available."""
    def bridge(method):
        def view(**kwargs):
            body = request.get_data(as_text=True) or None
            status, ctype, text = dispatch(method, request.path, body)
            return Response(text, status=status, mimetype=ctype.split(";")[0])
        view.__name__ = method.lower() + view.__name__
        return view

    rules = [("GET", "/"), ("GET", "/health"), ("GET", "/tip"),
             ("GET", "/api/config"), ("POST", "/api/config"),
             ("POST", "/api/check"), ("POST", "/webhook"),
             ("POST", "/api/test-alert")]
    for method, rule in rules:
        flask_app.add_url_rule(rule, f"{method}:{rule}", bridge(method),
                               methods=[method])


if HAS_FLASK:
    register_routes(app)


class _Handler(BaseHTTPRequestHandler):
    """Stdlib fallback server delegating every request to dispatch()."""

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


def main(host="0.0.0.0", port=8000):
    """Run the stdlib fallback server (used when Flask is missing)."""
    server = ThreadingHTTPServer((host, port), _Handler)
    print(f"AlertUSDC listening on http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()