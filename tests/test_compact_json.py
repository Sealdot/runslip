"""Offline tests for the optional, pre-freeze JSON helper."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/runslip-handoff-check/scripts/compact_json.py"
spec = importlib.util.spec_from_file_location("compact_json", SCRIPT)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class CompactTests(unittest.TestCase):
    def test_only_strip_external_whitespace(self):
        text = r'{ "z" : [ -0, 1.20e+03, "a  b", "a\\" , "a\" b", "\u0020 " ], "a":true }'
        self.assertEqual(helper.compact("\r\n" + text + "\t"),
                         r'{"z":[-0,1.20e+03,"a  b","a\\","a\" b","\u0020 "],"a":true}')

    def test_reject_non_data_and_ambiguous_keys(self):
        for raw in ('null', '1', '{', '[] []', '{"a":[NaN]}', r'[{"a":0,"\u0061":1}]'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                helper.compact(raw)

    def test_dry_run_and_exclusive_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            source, new = Path(folder) / "in", Path(folder) / "out"
            before = '[ "地图" ]\r\n'.encode()
            source.write_bytes(before)
            self.assertFalse(helper.inspect(source)["created"])
            self.assertFalse(new.exists())
            self.assertTrue(helper.inspect(source, new)["created"])
            self.assertEqual(new.read_bytes(), '["地图"]'.encode())
            for target in (new, source):
                with self.assertRaises(FileExistsError):
                    helper.inspect(source, target)
            self.assertEqual(source.read_bytes(), before)
            self.assertFalse(helper.inspect(new, Path(folder) / "noop")["created"])
