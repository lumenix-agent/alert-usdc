"""Unit tests for AlertUSDC (depeg watchdog, multi-asset, webhooks)."""
import io
import json
import os
import unittest
from unittest import mock

import alert_config
import app
from pages import render_index_html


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


class TestDeviationLogic(unittest.TestCase):
    """Depeg watchdog: preset deviation thresholds from the $1 peg."""

    def test_preset_deviations_exposed(self):
        self.assertEqual(app.PRESET_DEVIATIONS, (0.25, 0.5, 1.0))

    def test_deviation_percent(self):
        self.assertAlmostEqual(app.deviation_percent(1.0), 0.0)
        self.assertAlmostEqual(app.deviation_percent(0.99), 1.0)
        self.assertAlmostEqual(app.deviation_percent(1.005), 0.5)

    def test_is_depegged_is_inclusive(self):
        self.assertTrue(app.is_depegged(0.9975, 0.25))
        self.assertFalse(app.is_depegged(0.998, 0.25))
        self.assertTrue(app.is_depegged(0.995, 0.5))
        self.assertFalse(app.is_depegged(0.997, 0.5))
        self.assertTrue(app.is_depegged(1.01, 1.0))
        self.assertFalse(app.is_depegged(1.005, 1.0))

    def test_build_depeg_alert(self):
        alert = app.build_depeg_alert(0.99, 0.5, "USDC")
        self.assertTrue(alert["triggered"])
        self.assertEqual(alert["symbol"], "USDC")
        self.assertEqual(alert["deviation"], 0.5)
        self.assertAlmostEqual(alert["actual_deviation"], 1.0)
        self.assertIn("$1 peg", alert["message"])


class TestEvaluate(unittest.TestCase):
    def test_triggers_above(self):
        res = app.evaluate({"threshold": 0.95, "direction": "above"},
                           price_getter=lambda: 0.97)
        self.assertTrue(res["triggered"])
        self.assertEqual(res["price"], 0.97)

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
        for payload in ({"threshold": "abc"}, {"threshold": None}, []):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    app.evaluate(payload, price_getter=lambda: 1.0)

    def test_invalid_direction_rejected(self):
        with self.assertRaises(ValueError):
            app.evaluate({"threshold": 1.0, "direction": "up"},
                         price_getter=lambda: 1.0)

    def test_unsupported_symbol_rejected(self):
        with self.assertRaises(ValueError):
            app.evaluate({"threshold": 1.0, "symbol": "BTC"},
                         price_getter=lambda: 1.0)


class TestMultiAsset(unittest.TestCase):
    """USDT and DAI are supported alongside USDC."""

    def setUp(self):
        alert_config.reset_config()

    def test_supported_symbols(self):
        self.assertEqual(app.SUPPORTED_SYMBOLS, ("USDC", "USDT", "DAI"))

    def test_price_url_per_symbol(self):
        for symbol in ("USDC", "USDT", "DAI"):
            with self.subTest(symbol=symbol):
                opener = fake_urlopen("1.0")
                with mock.patch("urllib.request.urlopen", opener):
                    app.fetch_price(symbol=symbol)
                self.assertIn(f"{symbol}-USD", opener.url)

    def _check(self, payload, price):
        opener = fake_urlopen(price)
        with mock.patch("urllib.request.urlopen", opener):
            status, _, text = app.dispatch("POST", "/webhook", json.dumps(payload))
        return status, json.loads(text)

    def test_usdt_depeg_triggers(self):
        status, data = self._check({"symbol": "USDT", "deviation": 0.5}, "0.994")
        self.assertEqual(status, 200)
        self.assertTrue(data["triggered"])
        self.assertEqual(data["symbol"], "USDT")

    def test_dai_within_band_does_not_trigger(self):
        status, data = self._check({"symbol": "DAI", "deviation": 0.5}, "0.999")
        self.assertEqual(status, 200)
        self.assertFalse(data["triggered"])

    def test_unknown_symbol_returns_400(self):
        status, data = self._check({"symbol": "BTC", "deviation": 0.5}, "1.0")
        self.assertEqual(status, 400)
        self.assertIn("error", data)


class TestWebhook(unittest.TestCase):
    def setUp(self):
        alert_config.reset_config()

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
        self.assertTrue(data["triggered"])
        self.assertEqual(data["price"], 1.02)
        self.assertEqual(data["symbol"], "USDC")

    def test_not_triggered_payload_shape(self):
        status, _, data = self._post(
            json.dumps({"threshold": 1.0, "direction": "above"}), "0.98")
        self.assertEqual(status, 200)
        self.assertFalse(data["triggered"])
        self.assertEqual(data["price"], 0.98)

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
        self.assertIn("error", data)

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


class TestTestAlertEndpoint(unittest.TestCase):
    """POST /api/test-alert delivers a sample payload to the webhook."""

    def setUp(self):
        alert_config.reset_config()

    def _fake_webhook_response(self):
        resp = FakeResponse(b'{"ok": true}')
        resp.status = 200
        return resp

    def test_posts_sample_payload_to_configured_webhook(self):
        alert_config.update_config({"webhook_url": "https://hook.test/t"})
        captured = {}

        def opener(req, data=None, timeout=None):
            captured["url"] = req.full_url
            captured["body"] = json.loads(data.decode())
            return self._fake_webhook_response()

        with mock.patch("urllib.request.urlopen", opener):
            status, _, text = app.dispatch("POST", "/api/test-alert")
        self.assertEqual(status, 200)
        self.assertEqual(captured["url"], "https://hook.test/t")
        self.assertTrue(captured["body"].get("triggered")
                        or captured["body"].get("test"))

    def test_without_webhook_is_handled_gracefully(self):
        status, _, text = app.dispatch("POST", "/api/test-alert")
        self.assertLess(status, 500)
        self.assertIn(json.loads(text), ("error", "sent", "status"))

    def test_webhook_failure_returns_502(self):
        alert_config.update_config({"webhook_url": "https://hook.test/t"})
        with mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
            status, _, text = app.dispatch("POST", "/api/test-alert")
        self.assertEqual(status, 502)
        self.assertIn("error", json.loads(text))


class TestLandingPage(unittest.TestCase):
    def test_depeg_positioning_and_seo(self):
        page = render_index_html(alert_config.reset_config())
        lowered = page.lower()
        self.assertIn("breaks its $1 peg", lowered)
        self.assertIn("og:title", lowered)
        self.assertIn("og:description", lowered)
        self.assertIn('name="description"', lowered)
        self.assertIn("<title>", lowered)
        self.assertIn("how it works", lowered)

    def test_form_offers_presets_assets_and_test_button(self):
        page = render_index_html(alert_config.reset_config())
        for token in ("0.25", "0.5", "1", "USDT", "DAI"):
            self.assertIn(token, page)
        self.assertIn("send test alert", page.lower())


class TestStaticRoutes(unittest.TestCase):
    def test_health_payload(self):
        status, ctype, text = app.dispatch("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "application/json")
        data = json.loads(text)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["service"], "AlertUSDC")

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