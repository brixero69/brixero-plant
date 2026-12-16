"""Tests for the plant itself, with scripted agents, so no model is called."""
import pathlib
import tempfile
import unittest

import plant

PLAN = {"module": "adder", "signature": "add(a, b)", "rules": ["returns the sum"]}
TESTS = "import unittest\nfrom adder import add\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n"
GOOD, WRONG = "def add(a, b):\n    return a + b\n", "def add(a, b):\n    return a - b\n"
OK, NO = {"approved": True, "notes": []}, {"approved": False, "notes": ["defect"]}


class PlantTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        plant.HERE = pathlib.Path(self.tmp.name)
        plant.PRODUCT = plant.HERE / "product"

    def tearDown(self):
        self.tmp.cleanup()

    def line(self, codes, reviews=(OK,), tests=(TESTS,), plan=PLAN):
        self.calls, codes, reviews, tests = [], list(codes), list(reviews), list(tests)

        def agent(role, **context):
            self.calls.append((role, context))
            return {"planner": lambda: dict(plan), "tester": lambda: {"code": tests.pop(0)}, "coder": lambda: {"code": codes.pop(0)},
                    "reviewer": lambda: reviews.pop(0), "release": lambda: {"commit": "Add adder", "notes": "Adds."}}[role]()
        return plant.produce({"id": "o1", "title": "Adder", "text": "add"}, agent=agent)

    def test_good_code_is_committed_and_packaged(self):
        r = self.line([GOOD])
        self.assertEqual((r["status"], r["passed"], r["fixes"]), ("delivered", 1, 0))
        self.assertEqual(plant.git("log", "--format=%s"), "Add adder")
        self.assertTrue((plant.HERE / "delivered" / r["delivery"]["package"]).exists())

    def test_failing_code_goes_back_with_the_report_then_passes(self):
        r = self.line([WRONG, GOOD])
        self.assertEqual((r["status"], r["fixes"]), ("delivered", 1))
        self.assertIn("-1 != 5", [c for role, c in self.calls if role == "coder"][1]["failure_report"])

    def test_line_stops_and_delivers_nothing_when_never_solved(self):
        r = self.line([WRONG] * 9)
        self.assertEqual((r["status"], r["fixes"]), ("stopped", plant.MAX_FIXES + 1))
        self.assertFalse(plant.PRODUCT.exists())

    def test_rejected_code_is_fixed_and_tested_again(self):
        r = self.line([GOOD, WRONG, GOOD], [NO, OK])
        self.assertEqual((r["status"], r["fixes"]), ("delivered", 2))

    def test_unsafe_code_never_runs(self):
        for code in ("import os\n", "from subprocess import run\n", "x = open('/etc/hosts')\n", "x = ().__class__\n", "def add(:\n"):
            self.assertTrue(plant.inspect(code), code)
        self.assertEqual(self.line(["import os\n" + GOOD, GOOD])["status"], "delivered")

    def test_blocked_tests_get_one_more_try(self):
        self.assertEqual(self.line([GOOD], tests=["import os\n" + TESTS, TESTS])["status"], "delivered")
        self.assertEqual(self.line([GOOD], tests=["import os\n"] * 2)["status"], "stopped")

    def test_a_file_without_tests_does_not_count_as_passed(self):
        self.assertEqual(self.line([GOOD] * 9, tests=["import adder\n"])["status"], "stopped")

    def test_module_name_cannot_leave_the_folder(self):
        for name in ("../x", "os.path", "json-x", "re", "test_x"):
            self.assertEqual(self.line([GOOD], plan=dict(PLAN, module=name))["status"], "stopped", name)

    def test_coder_never_sees_the_tests_and_tester_never_sees_the_code(self):
        self.line([GOOD])
        for role, context in self.calls:
            if role in ("coder", "tester"):
                self.assertEqual(set(context), {"specification"})


if __name__ == "__main__":
    unittest.main()
