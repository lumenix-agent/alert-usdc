"""AlertUSDC: webhook qui alerte quand le prix USDC franchit un seuil."""
import json
import os
import urllib.request

PRICE_URL = "https://api.coinbase.com/v2/prices/USDC-USD/spot"


def fetch_price(url=PRICE_URL, timeout=5.0):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        data = json.loads(r.read().decode())
    return float(data["data"]["amount"])


def should_alert(price, threshold, direction="above"):
    if direction == "above":
        return price >= threshold
    if direction == "below":
        return price <= threshold
    raise ValueError(f"direction invalide: {direction}")


def build_alert(price, threshold, direction, symbol="USDC"):
    op = ">=" if direction == "above" else "<="
    msg = f"ALERTE {symbol}: prix {price:.4f} {op} seuil {threshold:.4f}"
    return {"symbol": symbol, "price": price, "threshold": threshold,
            "direction": direction, "triggered": True, "message": msg}


def evaluate(payload, price_getter=fetch_price):
    """payload = {threshold: float, direction: 'above'|'below'}"""
    threshold = float(payload["threshold"])
    direction = payload.get("direction", "above")
    price = price_getter()
    if should_alert(price, threshold, direction):
        return build_alert(price, threshold, direction)
    return {"triggered": False, "price": price, "threshold": threshold,
            "direction": direction}


try:
    from flask import Flask, jsonify, request
    app = Flask(__name__)

    @app.post("/webhook")
    def webhook():
        payload = request.get_json(force=True, silent=True) or {}
        if "threshold" not in payload:
            return jsonify({"error": "threshold requis"}), 400
        return jsonify(evaluate(payload))

    @app.get("/")
    def health():
        return jsonify({"service": "AlertUSDC", "status": "ok"})

except ImportError:  # Flask absent (sandbox offline) -> logique seule
    app = None


if __name__ == "__main__" and app is not None:
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
