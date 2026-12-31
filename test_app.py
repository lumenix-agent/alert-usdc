import unittest

import app


class TestAlertUSDC(unittest.TestCase):
    def test_above(self):
        self.assertTrue(app.should_alert(1.001, 1.0, "above"))
        self.assertFalse(app.should_alert(0.999, 1.0, "above"))

    def test_below(self):
        self.assertTrue(app.should_alert(0.995, 1.0, "below"))
        self.assertFalse(app.should_alert(1.01, 1.0, "below"))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            app.should_alert(1.0, 1.0, "sideways")

    def test_alert(self):
        a = app.build_alert(1.002, 1.0, "above")
        self.assertEqual(a["symbol"], "USDC")
        self.assertTrue(a["triggered"])
        self.assertIn("ALERTE USDC", a["message"])

    def test_evaluate_triggered(self):
        r = app.evaluate({"threshold": 1.0}, price_getter=lambda: 1.5)
        self.assertTrue(r["triggered"])
        self.assertEqual(r["price"], 1.5)

    def test_evaluate_not_triggered(self):
        r = app.evaluate({"threshold": 1.0, "direction": "below"},
                         price_getter=lambda: 1.5)
        self.assertFalse(r["triggered"])
        self.assertEqual(r["direction"], "below")

    @unittest.skipIf(app.app is None, "Flask non installe")
    def test_webhook(self):
        client = app.app.test_client()
        bad = client.post("/webhook", json={})
        self.assertEqual(bad.status_code, 400)
        ok = client.get("/")
        self.assertEqual(ok.status_code, 200)
