"""Tests for AlertUSDC. Core logic and the stdlib router run without Flask."""
import json
import unittest

import app as alertusdc


class CoreLogicTest(unittest.TestCase):
    def test_should_alert_above(self):
        self.assertTrue(alertusdc.should_alert(1.01, 1.0, "above"))
        self.assertFalse(alertusdc.should_alert(0.99, 1.0, "above"))

    def test_should_alert_below(self):
        self.assertTrue(alertusdc.should_alert(0.99, 1.0, "below"))
        self.assertFalse(alertusdc.should_alert(1.01, 1.0, "below"))

    def test_should_alert_invalid_direction(self):
        with self.assertRaises(ValueError):
            alertusdc.should_alert(1.0, 1.0, "sideways")

    def test_build_alert(self):
        alert = alertusdc.build_alert(1.2, 1.0, "above")
        self.assertTrue(alert["triggered"])
        self.assertIn("ALERT USDC", alert["message"])

    def test_evaluate_triggered(self):
        res = alertusdc.evaluate({"threshold": 1.0}, price_getter=lambda: 1.5)
        self.assertTrue(res["triggered"])

    def test_evaluate_not_triggered(self):
        res = alertusdc.evaluate({"threshold": 2.0}, price_getter=lambda: 1.5)
        self.assertFalse(res["triggered"])

    def test_evaluate_requires_threshold(self):
        with self.assertRaises(ValueError):
            alertusdc.evaluate({}, price_getter=lambda: 1.0)

    def test_evaluate_rejects_non_dict(self):
        with self.assertRaises(ValueError):
            alertusdc.evaluate([1, 2], price_getter=lambda: 1.0)


class DispatchTest(unittest.TestCase):
    def test_index_is_modern_html_page(self):
        status, ctype, body = alertusdc.dispatch("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn("<title>AlertUSDC", body)
        self.assertIn("/health", body)
        self.assertIn("Tip jar", body)
        self.assertIn("/webhook", body)
        self.assertIn("curl ", body)

    def test_index_escapes_tip_address(self):
        import os
        os.environ["USDC_TIP_ADDRESS"] = "<b>x</b>"
        try:
            _, _, body = alertusdc.dispatch("GET", "/")
            self.assertNotIn("<b>x</b>", body)
            self.assertIn("&lt;b&gt;x&lt;/b&gt;", body)
        finally:
            os.environ.pop("USDC_TIP_ADDRESS", None)

    def test_health(self):
        status, _, body = alertusdc.dispatch("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "ok")

    def test_tip(self):
        status, _, body = alertusdc.dispatch("GET", "/tip")
        self.assertEqual(status, 200)
        self.assertIn("address", json.loads(body))

    def test_unknown_route(self):
        self.assertEqual(alertusdc.dispatch("GET", "/nope")[0], 404)

    def test_webhook_invalid_json(self):
        self.assertEqual(alertusdc.dispatch("POST", "/webhook", "nope")[0], 400)

    def test_webhook_missing_threshold(self):
        self.assertEqual(alertusdc.dispatch("POST", "/webhook", "{}")[0], 400)

    def test_webhook_ok(self):
        original = alertusdc.fetch_price
        alertusdc.fetch_price = lambda *a, **k: 1.5
        try:
            status, _, body = alertusdc.dispatch(
                "POST", "/webhook", json.dumps({"threshold": 1.0}))
        finally:
            alertusdc.fetch_price = original
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["triggered"])


@unittest.skipIf(not alertusdc.HAS_FLASK, "Flask not installed")
class HttpTest(unittest.TestCase):
    def setUp(self):
        self.client = alertusdc.app.test_client()

    def test_index(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"AlertUSDC", resp.data)

    def test_health(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.get_json()["status"], "ok")

    def test_tip(self):
        self.assertEqual(self.client.get("/tip").status_code, 200)

    def test_webhook_invalid_json(self):
        resp = self.client.post("/webhook", data="nope",
                                content_type="application/json")
        self.assertEqual(resp.status_code, 400)

    def test_webhook_missing_threshold(self):
        self.assertEqual(self.client.post("/webhook", json={}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
