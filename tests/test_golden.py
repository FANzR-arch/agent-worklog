import tempfile
import unittest
from pathlib import Path
from support import ROOT, legacy_outputs

class GoldenTests(unittest.TestCase):
    def test_legacy_day_week_month_outputs_are_byte_identical(self):
        with tempfile.TemporaryDirectory() as out:
            for granularity in ["day", "week", "month"]:
                legacy_outputs(out, granularity)
            for expected in (ROOT / "tests/golden").iterdir():
                self.assertEqual(expected.read_bytes(), (Path(out) / expected.name).read_bytes(), expected.name)
