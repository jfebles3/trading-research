"""The System screen's readers, on sample Windows output."""
import json
import unittest
from unittest.mock import patch

from trading_research.futures import system

POWER = f"""    Power Setting GUID: {system.SLEEP}  (Sleep after)
      GUID Alias: STANDBYIDLE
      Maximum Possible Setting: 0xffffffff
    Current AC Power Setting Index: 0x00000708
    Current DC Power Setting Index: 0x0000012c

    Power Setting GUID: 9d7815a6-7ee4-497e-8888-515a05f02364  (Hibernate after)
    Current AC Power Setting Index: 0x00000000
    Current DC Power Setting Index: 0x00000001
"""


class SystemTest(unittest.TestCase):
    def test_reads_the_plugged_in_value_of_the_right_setting(self):
        self.assertEqual(system.plugged_in(POWER, system.SLEEP), 1800)
        self.assertIsNone(system.plugged_in(POWER, system.LID))
        self.assertIsNone(system.plugged_in("", system.SLEEP))

    def test_jobs(self):
        job = dict(name="Trading Research - AI pick", on=True, module="-m trading_research.ai.picks", last=None, next=None, code=1)
        shown = system.jobs(json.dumps([job, job | dict(name="Trading Research - New", module=None, code=0)]))
        self.assertEqual([(j["name"], j["ok"], j["retired"]) for j in shown], [("AI pick", False, True), ("New", True, False)])

    def test_an_answer_windows_did_not_give_stays_unknown(self):
        with patch.object(system, "_run", return_value=""), patch.object(system, "_power", return_value={}):
            shown = system.status()
        self.assertTrue(all(shown[k] is None for k in ("plugged", "sleep", "lid", "jobs")))


if __name__ == "__main__":
    unittest.main()
