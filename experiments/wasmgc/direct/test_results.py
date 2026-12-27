"""Counter-accounting tests. Inputs are independent of the guest fixtures."""

import sys
import unittest

from results import EXITS, classify


def path(dispatch=1, interp=0, native=1, osr=0, returns=1, resumed=0, dropped=0):
    counts = dict.fromkeys(EXITS, 0)
    counts.update(Dispatch=dispatch, Interpreter=interp, Native=native, OSR=osr, Return=returns,
                  Resumed=resumed, DroppedBefore=dropped)
    return {"0": counts}


class Evidence(unittest.TestCase):
    def test_lost_entry_is_not_native(self):
        entries = path(interp=1, native=0, returns=0, dropped=1)
        self.assertEqual("interpreter", classify(entries, {"OSR": 0, "InstrExits": 0}))

    def test_attempt_only(self):
        with self.assertRaisesRegex(ValueError, "EnterAt"):
            classify(path(returns=0), {"OSR": 0, "InstrExits": 0})

    def test_unresolved_dispatch(self):
        with self.assertRaisesRegex(ValueError, "dispatch"):
            classify(path(dispatch=2), {"OSR": 0, "InstrExits": 0})

    def test_osr_is_not_native_from_entry(self):
        entries = path(interp=1, native=0, osr=1)
        self.assertEqual("mixed-OSR", classify(entries, {"OSR": 1, "InstrExits": 0}))
        with self.assertRaisesRegex(ValueError, "OSR"):
            classify(entries, {"OSR": 0, "InstrExits": 0})

    def test_counter_only_exit(self):
        with self.assertRaisesRegex(ValueError, "instruction exit"):
            classify(path(), {"OSR": 0, "InstrExits": 1})

    def test_resume_and_instruction_exit(self):
        entries = path(resumed=1)
        entries["0"]["Poll"] = 1
        self.assertEqual("native", classify(entries, {"OSR": 0, "InstrExits": 0}))
        entries["0"].update(Poll=0, Instr=1)
        self.assertEqual("mixed", classify(entries, {"OSR": 0, "InstrExits": 1}))


if __name__ == "__main__":
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(Evidence))
    sys.exit(not result.wasSuccessful())
