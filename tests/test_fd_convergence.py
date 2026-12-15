"""Synthetic single-sample FD text. No solver installation or native project required."""
import unittest

from autocst.fd_convergence import IterationWarning, inspect_iterations, iteration_warnings


def alert(x, i):
    return f"Detected possible stagnation of the iterative solver ({x} after {i} iterations.)"


START = "Calculation 1 of 1 (Frequency: 2.5 GHz)"
WARN = "2000-01-01 10:00:02   " + alert("2e-3", 20)
END = """    Stimulation port : 1
    Accuracy : 6e-7
    Iterations : 123
    Magnetic-field recovery accuracy: 1e-11
    Total Solver Time : 4 s  (= 0 h, 0 m, 4 s)
2000-01-01 10:00:10   Postprocessing finished.
----
"""


def check(text, ok=True, limit=1e-6):
    return inspect_iterations(text, native_success=ok, limit=limit)


class TestIterationRecords(unittest.TestCase):
    def test_progress_is_not_native_completion(self):
        stream = "WARNING:\n" + WARN + "\n" + alert("2e-6", 70)[:-2]
        self.assertEqual(iteration_warnings(stream), (IterationWarning(20, .002),))
        r = check(START + "\n" + stream, None)
        self.assertIsNone(r.meets_limit)
        self.assertFalse(r.checked)
        self.assertFalse(r.complete_record)

    def test_recovered_stall(self):
        r = check("\r\n".join([START, WARN, alert("2e-6", 70), END]))
        self.assertTrue(r.checked)
        self.assertEqual(r.warnings, (IterationWarning(20, .002), IterationWarning(70, 2e-6)))
        self.assertEqual(r.iterations, 123)
        self.assertEqual(r.accuracy, 6e-7)

    def test_none_and_failed_return(self):
        for ok in (None, False):
            r = check(START + "\n" + END, ok)
            self.assertTrue(r.meets_limit)
            self.assertFalse(r.checked)
            self.assertTrue(r.postprocessed)

    def test_limit_is_literal(self):
        text = START + "\n" + END
        self.assertTrue(check(text, limit=6e-7).checked)
        self.assertFalse(check(text, limit=5e-7).checked)
        self.assertFalse(check(text.replace("6e-7", "1.00001e-6")).checked)

    def test_bad_order_missing_data_or_native_error(self):
        for middle in ("*** Error ***", "*** Fatal error ***", "Calculation failed.",
                       alert("3e-2", 180), alert("1e-1", 30) + "\n" + WARN, WARN[:-5]):
            self.assertFalse(check("\n".join([START, middle, END])).checked)
        for line in ("Stimulation port", "Total Solver Time", "Iterations", "Accuracy", "Postprocessing finished."):
            self.assertFalse(check(START + "\n" + END.replace(line, "OTHER")).checked)
        self.assertFalse(check(END + START).checked)
        self.assertFalse(check(START + "\n" + END + "another run").checked)

    def test_second_excitation_or_sample(self):
        for s in (START + "\n" + END + END, START.replace("of 1", "of 3") + "\n" + END,
                  START + "\nStimulation port : 2\n" + END,
                  START + "\nAccuracy : 6e-8\n" + END):
            with self.assertRaises(ValueError):
                check(s)

    def test_invalid_values(self):
        for value in ("nan", "1e309", "-0.001", "1e-999", "1_0", "0.1 %", "1e"):
            with self.assertRaises(ValueError):
                check(START + "\n" + END.replace("6e-7", value))
        for value in (-1, 0, True, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                check("", limit=value)
        with self.assertRaises(ValueError):
            check("", ok=1)
        with self.assertRaises(ValueError):
            check(START + "\n" + END.replace("123", "3.5"))
        self.assertFalse(check(START + "\n" + END.replace("123", "0")).checked)
        self.assertFalse(check(START + "\n" + END.replace("4 s  (", "bad (")).checked)
