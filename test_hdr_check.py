import io
import json
import struct
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

import hdr_check as check


def sample(lut="", eotf=2):
    hdr = (bytes(4) + bytes([eotf]) + bytes(27)).hex()
    return f"""Encoders:
id crtc type
12 8 TMDS
13 9 TMDS
14 0 TMDS
Connectors:
id encoder status name
22 12 connected DP-4 600x300 3 12
  props:
    1 EDID:
      flags: blob
      value:
        deadbeef
    8 HDR_OUTPUT_METADATA:
      flags: blob
      value:
        {hdr[:32]}
        {hdr[32:]}
23 13 connected HDMI-A-2 600x300 3 13
  props:
    8 HDR_OUTPUT_METADATA:
      flags: blob
      value:
24 14 connected DP-3
25 12 disconnected DP-1
CRTCs:
id fb pos size
9 10 (0,0) (1920x1080)
  props:
    29 GAMMA_LUT:
      flags: blob
      value:
8 42 (0,0) (3840x2160)
  props:
    29 GAMMA_LUT:
      flags: blob
      value:
        {lut}
    30 GAMMA_LUT_SIZE:
      value: 4096
Planes:
1 0 0
"""


def table(mid):
    return b"".join(struct.pack("=4H", *rgb, 0)
                    for rgb in ((0, 0, 0), mid, (65535, 65535, 65535))).hex()


class Report(unittest.TestCase):
    def test_only_active(self):
        first, second = check.parse(sample(), "card0")
        self.assertEqual((first["output"], first["width"], first["height"]), ("DP-4", 3840, 2160))
        self.assertEqual((first["gamma_entries"], first["result"]), (0, "clear"))
        self.assertEqual((second["output"], second["result"]), ("HDMI-A-2", "not_pq"))

    def test_identity(self):
        d = check.parse(sample(table((32767, 32768, 32767))), "card0")[0]
        self.assertEqual((d["gamma_lut"], d["gamma_entries"]), ("identity", 3))

    def test_modified(self):
        d = check.parse(sample(table((32768, 32768, 30000))), "card0")[0]
        self.assertEqual(d["result"], "possible_mismatch")
        self.assertNotIn("deadbeef", json.dumps(d))

    def test_large_multiline_gamma_table(self):
        # One channel differs from the nominal ramp in the middle of a 4096-entry table.
        ramp = [round(i * 65535 / 4095) for i in range(4096)]
        raw = b"".join(struct.pack("=4H", x, x, x + (32 if i == 2048 else 0), 0)
                       for i, x in enumerate(ramp))
        text = "\n        ".join(raw[i:i+16].hex() for i in range(0, len(raw), 16))
        display = check.parse(sample(text), "card0")[0]
        self.assertEqual((display["gamma_entries"], display["result"]), (4096, "possible_mismatch"))
        self.assertIn("Prefer accuracy", check.describe(display))

    def test_unreadable_hdr_metadata(self):
        self.assertEqual(check.transfer(b"\0" * 12), "unknown")
        self.assertEqual(check.transfer(b"\0" * 4 + bytes([255]) + b"\0" * 27), "unknown")

    def test_not_pq(self):
        for transfer in (0, 1, 3):
            d = check.parse(sample(table((0, 250, 50)), transfer), "card0")[0]
            self.assertEqual(d["result"], "not_pq")

    def test_malformed_lut(self):
        for data in ("not hex", "abc", "aa", "00"*8):
            self.assertEqual(check.parse(sample(data), "card1")[0]["result"], "unknown")

    def test_missing_property(self):
        for name in ("GAMMA_LUT", "HDR_OUTPUT_METADATA"):
            status = check.parse(sample().replace(name, "OTHER"), "card0")[0]["result"]
            self.assertEqual(status, "unknown")

    def test_missing_section(self):
        with self.assertRaises(ValueError):
            check.parse("", "card0")


class Command(unittest.TestCase):
    def invoke(self, *args, tool="modetest"):
        displays = check.parse(sample(), "card0") + check.parse(sample(), "card1")
        output = io.StringIO()
        with patch.object(check.shutil, "which", return_value=tool), \
                patch.object(check, "scan", return_value=(displays, [])), \
                redirect_stdout(output), redirect_stderr(output):
            status = check.main(args)
        return status, output.getvalue()

    def test_disambiguate(self):
        self.assertEqual(self.invoke("--output", "DP-4")[0], 2)
        rc, report = self.invoke("--output", "card1/DP-4", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual([x["card"] for x in json.loads(report)["outputs"]], ["card1"])

    def test_no_match(self):
        rc, report = self.invoke("--output", "private-name", "--json")
        self.assertEqual(rc, 1)
        self.assertNotIn("private-name", report)
        self.assertEqual(json.loads(report)["outputs"], [])

    def test_missing_tool(self):
        rc, report = self.invoke("--json", tool=None)
        self.assertEqual(rc, 2)
        self.assertIn("modetest", json.loads(report)["warnings"][0])

    def test_caveat(self):
        self.assertIn("Night Light", self.invoke()[1])

    def test_version_without_gpu_or_tool(self):
        with patch.object(check.shutil, "which", side_effect=AssertionError("probed hardware")), \
                redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as exit_status:
            check.main(["--version"])
        self.assertEqual(exit_status.exception.code, 0)
        self.assertIn(check.VERSION, output.getvalue())

    def test_demo_is_labeled_and_never_probes(self):
        with patch.object(check.shutil, "which", side_effect=AssertionError("probed hardware")), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(check.main(["--demo"]), 0)
        shown = output.getvalue()
        for expected in ("simulated data", "POSSIBLE MISMATCH", "CLEAR", "Prefer accuracy"):
            self.assertIn(expected, shown)
        self.assertNotIn("\033", shown)

    def test_demo_never_mixes_simulated_and_real_results(self):
        for arg in (["--json"], ["--output", "DP-2"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as status:
                check.main(["--demo"] + arg)
            self.assertEqual(status.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
