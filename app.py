"""AlertUSDC: alert when the USDC price crosses a threshold."""
import json
import os
import urllib.request

try:
    from flask import Flask, jsonify, request
except ImportError:  # Flask optional: core logic works without it
    Flask = jsonify = request = None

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


def register_routes(flask_app):
    """Attach HTTP routes; only called when Flask is importable."""

    @flask_app.get("/")
    def index():
        return jsonify({"service": "AlertUSDC", "status": "ok"})

    @flask_app.get("/tip")
    def tip():
        return jsonify({"address": os.environ.get("USDC_TIP_ADDRESS", "")})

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


if __name__ == "__main__":
    if app is None:
        raise SystemExit("Flask is required to run the HTTP server")
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
