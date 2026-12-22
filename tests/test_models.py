import json
from tempfile import TemporaryDirectory
import unittest

from trading_research.backtest import models as m


class ModelTests(unittest.TestCase):
    def test_release_join_and_delay(self):
        data = m.synthetic()
        result = m.evaluate(data)
        first = result["rows"][0]
        self.assertEqual(first["decision"], data["sessions"][41]["decision"])
        self.assertEqual(first["trained_through"], data["sessions"][39]["decision"])
        self.assertEqual(first["sources"]["Related"], data["inputs"]["Related"][40])
        self.assertEqual(first["sources"]["Local"], data["inputs"]["Local"][41])
        for row in result["rows"]:
            self.assertLessEqual(row["latest_label"], row["decision"])
            for p in row["sources"].values():
                self.assertLessEqual(p["available"], row["decision"])

    def test_delayed_label_and_future_changes(self):
        data = m.synthetic()
        before = m.evaluate(data)
        data["sessions"][40]["released"] = data["sessions"][70]["released"]
        delayed = m.evaluate(data)
        self.assertEqual(before["rows"][0], delayed["rows"][0])
        self.assertEqual(delayed["rows"][1]["trained_through"], data["sessions"][39]["decision"])
        for s in data["sessions"][40:]:
            s["change"] *= -1
        data["inputs"]["Related"][41]["value"] = 90
        changed = m.evaluate(data)
        for key in ("probability", "baseline", "sources"):
            self.assertEqual(before["rows"][0][key], changed["rows"][0][key])
        self.assertNotEqual(before["sha256"], changed["sha256"])

    def test_fee_oracle_and_regime_change(self):
        data = m.synthetic(n=44)
        for i, s in enumerate(data["sessions"]):
            s["change"] = .01 if i < 42 else -.01
        result = m.evaluate(data, fee_bps=10)
        first, second, third = result["rows"]
        self.assertEqual(first["probability"], first["baseline"])
        for key in ("Model", "Baseline"):
            self.assertAlmostEqual(first[key], 10000 * 1.01 * .999 / 1.001)
            self.assertAlmostEqual(second[key], first[key] * .99 * .999 / 1.001)
            self.assertAlmostEqual(third[key], second[key] * .99 * .999 / 1.001)
        self.assertAlmostEqual(result["brier"]["probability"], 2/3)
        self.assertEqual(result["calibration"], [dict(bin=9, count=3, predicted=1., actual=1/3)])

    def test_bad_input(self):
        for key, value in (("available", "2020-01-01T08:00Z"), ("observed", "2020-01-01"), ("value", float("nan"))):
            data = m.synthetic()
            data["inputs"]["Local"][0][key] = value
            with self.assertRaises(ValueError):
                m.evaluate(data)
        for key, value in (("synthetic", False), ("source", "unknown"), ("inputs", {})):
            with self.assertRaises(ValueError):
                m.evaluate({**m.synthetic(), key: value})
        with self.assertRaises(ValueError):
            m.evaluate(m.synthetic(n=40))

    def test_saved_and_empty(self):
        with TemporaryDirectory() as root:
            self.assertEqual(m.load_synthetic(root), {})
            path = m.save_synthetic(root)
            result = m.load_synthetic(root)
            self.assertEqual(result, m.evaluate(m.synthetic()))
            self.assertEqual(sum(b["count"] for b in result["calibration"]), len(result["rows"]))
            corrupt = json.loads(path.read_text())
            corrupt["rows"][0]["probability"] = 4
            path.write_text(json.dumps(corrupt))
            with self.assertRaises(ValueError):
                m.load_synthetic(root)
            path.write_text(json.dumps({**result, "synthetic": False}))
            with self.assertRaises(ValueError):
                m.load_synthetic(root)
