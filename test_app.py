"""Unit tests for AlertUSDC (price fetch, thresholds, webhook payloads)."""
import io
import json
import os
import unittest
from unittest import mock

import app


class FakeResponse(io.BytesIO):
    """Minimal urlopen response context manager."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def fake_urlopen(amount="0.9998"):
    body = json.dumps({"data": {"amount": amount}}).encode()

    def _open(url, timeout=None):
        _open.url = url
        _open.timeout = timeout
        return FakeResponse(body)

    return _open


class TestFetchPrice(unittest.TestCase):
    def test_parses_amount_as_float(self):
        opener = fake_urlopen("1.0025")
        with mock.patch("urllib.request.urlopen", opener):
            self.assertEqual(app.fetch_price(), 1.0025)
        self.assertEqual(opener.url, app.DEFAULT_PRICE_URL)

    def test_uses_custom_url_and_timeout(self):
        opener = fake_urlopen("0.5")
        with mock.patch("urllib.request.urlopen", opener):
            self.assertEqual(app.fetch_price("https://x.test/p", timeout=1.0), 0.5)
        self.assertEqual((opener.url, opener.timeout), ("https://x.test/p", 1.0))

    def test_env_url_override(self):
        opener = fake_urlopen("1.0")
        with mock.patch.dict(os.environ, {"COINBASE_PRICE_URL": "https://env.test"}), \
                mock.patch("urllib.request.urlopen", opener):
            app.fetch_price()
        self.assertEqual(opener.url, "https://env.test")

    def test_network_error_becomes_upstream_error(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("boom")):
            with self.assertRaises(app.UpstreamError):
                app.fetch_price()

    def test_malformed_body_becomes_upstream_error(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse(b"{\"nope\": 1}")):
            with self.assertRaises(app.UpstreamError):
                app.fetch_price()


class TestThresholds(unittest.TestCase):
    def test_above_boundary_is_inclusive(self):
        self.assertTrue(app.should_alert(1.0, 1.0, "above"))
        self.assertTrue(app.should_alert(1.01, 1.0, "above"))
        self.assertFalse(app.should_alert(0.99, 1.0, "above"))

    def test_below_boundary_is_inclusive(self):
        self.assertTrue(app.should_alert(0.99, 1.0, "below"))
        self.assertTrue(app.should_alert(1.0, 1.0, "below"))
        self.assertFalse(app.should_alert(1.01, 1.0, "below"))

    def test_invalid_direction(self):
        with self.assertRaises(ValueError):
            app.should_alert(1.0, 1.0, "sideways")

    def test_alert_message_format(self):
        alert = app.build_alert(1.00015, 1.0, "above")
        self.assertEqual(alert["message"], "ALERT USDC: price 1.0002 >= threshold 1.0000")
        self.assertTrue(alert["triggered"])
        self.assertEqual(alert["symbol"], "USDC")


class TestEvaluate(unittest.TestCase):
    def test_triggers_above(self):
        res = app.evaluate({"threshold": 0.95, "direction": "above"},
                           price_getter=lambda: 0.97)
        self.assertTrue(res["triggered"])
        self.assertEqual(res["price"], 0.97)
        self.assertEqual(res["threshold"], 0.95)
        self.assertIn("message", res)

    def test_does_not_trigger_below(self):
        res = app.evaluate({"threshold": 1.05, "direction": "above"},
                           price_getter=lambda: 1.0)
        self.assertFalse(res["triggered"])
        self.assertNotIn("message", res)

    def test_default_direction_is_above(self):
        res = app.evaluate({"threshold": 2.0}, price_getter=lambda: 2.0)
        self.assertTrue(res["triggered"])
        self.assertEqual(res["direction"], "above")

    def test_missing_or_bad_threshold(self):
        for payload in ({}, {"threshold": "abc"}, {"threshold": None}, []):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    app.evaluate(payload, price_getter=lambda: 1.0)

    def test_invalid_direction_rejected(self):
        with self.assertRaises(ValueError):
            app.evaluate({"threshold": 1.0, "direction": "up"},
                         price_getter=lambda: 1.0)


class TestWebhook(unittest.TestCase):
    def _post(self, body, price="1.02"):
        opener = fake_urlopen(price)
        with mock.patch("urllib.request.urlopen", opener):
            status, ctype, text = app.dispatch("POST", "/webhook", body)
        return status, ctype, json.loads(text)

    def test_triggered_payload_shape(self):
        status, ctype, data = self._post(
            json.dumps({"threshold": 1.0, "direction": "above"}), "1.02")
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "application/json")
        self.assertEqual(data, {
            "symbol": "USDC", "price": 1.02, "threshold": 1.0,
            "direction": "above", "triggered": True,
            "message": "ALERT USDC: price 1.0200 >= threshold 1.0000",
        })

    def test_not_triggered_payload_shape(self):
        status, _, data = self._post(
            json.dumps({"threshold": 1.0, "direction": "above"}), "0.98")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"triggered": False, "price": 0.98,
                                "threshold": 1.0, "direction": "above"})

    def test_below_direction_trigger(self):
        status, _, data = self._post(
            json.dumps({"threshold": 1.0, "direction": "below"}), "0.99")
        self.assertEqual(status, 200)
        self.assertTrue(data["triggered"])
        self.assertIn("<= threshold", data["message"])

    def test_invalid_json_returns_400(self):
        status, _, data = self._post("not-json")
        self.assertEqual(status, 400)
        self.assertEqual(data, {"error": "invalid JSON body"})

    def test_validation_error_returns_400(self):
        status, _, data = self._post(json.dumps({"direction": "above"}))
        self.assertEqual(status, 400)
        self.assertIn("threshold", data["error"])

    def test_upstream_error_returns_502(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
            status, _, text = app.dispatch(
                "POST", "/webhook", json.dumps({"threshold": 1.0}))
        self.assertEqual(status, 502)
        self.assertIn("price fetch failed", json.loads(text)["error"])

    def test_unknown_route_returns_404(self):
        status, _, text = app.dispatch("GET", "/nope")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(text), {"error": "not found"})


class TestStaticRoutes(unittest.TestCase):
    def test_health_payload(self):
        status, ctype, text = app.dispatch("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "application/json")
        data = json.loads(text)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["service"], "AlertUSDC")
        self.assertIs(data["flask"], app.HAS_FLASK)

    def test_tip_route_uses_env(self):
        with mock.patch.dict(os.environ, {"USDC_TIP_ADDRESS": "0xDeadBeef"}):
            status, _, text = app.dispatch("GET", "/tip")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(text), {"address": "0xDeadBeef"})

    def test_health_ignores_query_string(self):
        status, _, _ = app.dispatch("GET", "/health?cache=0")
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
