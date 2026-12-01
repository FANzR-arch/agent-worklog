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
                # 换行符不参与比较：CSV 固定 \r\n，git 在各系统检出的换行也不同
                normalize = lambda data: data.replace(b"\r\n", b"\n")
                self.assertEqual(normalize(expected.read_bytes()), normalize((Path(out) / expected.name).read_bytes()), expected.name)
