"""Tests for AlertUSDC. HTTP tests are skipped when Flask is missing."""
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


@unittest.skipIf(not alertusdc.HAS_FLASK, "Flask not installed")
class HttpTest(unittest.TestCase):
    def setUp(self):
        self.client = alertusdc.app.test_client()

    def test_index(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["status"], "ok")

    def test_tip(self):
        resp = self.client.get("/tip")
        self.assertEqual(resp.status_code, 200)

    def test_webhook_invalid_json(self):
        resp = self.client.post("/webhook", data="nope",
                                content_type="application/json")
        self.assertEqual(resp.status_code, 400)

    def test_webhook_missing_threshold(self):
        resp = self.client.post("/webhook", json={})
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
