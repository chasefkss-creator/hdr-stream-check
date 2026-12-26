#!/usr/bin/env python3
"""Check Linux KMS for a possible missing HDR conversion in screen capture."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import textwrap

VERSION = "0.1.0"
CONNECTOR = r"[A-Za-z][A-Za-z0-9_.-]{0,63}"
CAVEAT = ("This checks for a display correction that capture software may miss. "
          "Night Light and calibration can also change the gamma table. "
          "The check cannot measure the brightness of a TV.")


def records(text, heading):
    """Split modetest sections without treating indented property IDs as records."""
    header = re.search(rf"(?m)^{heading}:[ \t]*$", text)
    if not header:
        raise ValueError("Missing section")
    body = re.split(r"(?m)^[A-Za-z][A-Za-z ]*:$", text[header.end():], maxsplit=1)[0]
    for record in re.split(r"(?m)^(?=\d+[ \t])", body)[1:]:
        row, _, props = record.partition("\n")
        yield row.split(), props


def blob(props, name):
    """An empty value disables a LUT. Missing or invalid values are unknown."""
    blocks = re.split(r"(?m)^[ \t]+\d+[ \t]+([^:\n]+):[ \t]*$", props)
    values = [v for k, v in zip(blocks[1::2], blocks[2::2]) if k == name]
    if len(values) != 1:
        return None
    value = re.search(r"(?m)^[ \t]+value:[ \t]*(?:\n|$)", values[0])
    if value:
        try:
            return bytes.fromhex(values[0][value.end():])
        except ValueError:
            pass
    return None


def transfer(data):
    if data == b"":
        return "none"
    if not data or len(data) < 30 or data[:4] != bytes(4) or data[5] != 0:
        return "unknown"
    return {0: "sdr", 1: "traditional_hdr", 2: "pq", 3: "hlg"}.get(data[4], "unknown")


def gamma(data):
    if data == b"":
        return "empty", 0
    if not data or len(data) < 16 or len(data) % 8:
        return "unknown", None
    # drm_color_lut holds three native-endian 16-bit channels and a reserved field.
    count = len(data) // 8
    for i, entry in enumerate(struct.iter_unpack("=4H", data)):
        target = i * 65535 / (count - 1)
        if any(abs(v - target) > 1 for v in entry[:3]):
            return "modified", count
    return "identity", count


def parse(text, card):
    encoders = {row[0]: row[1] for row, _ in records(text, "Encoders") if len(row) >= 2}
    controllers = {}
    for row, props in records(text, "CRTCs"):
        size = re.fullmatch(r"\(([1-9]\d*)x([1-9]\d*)\)", row[-1])
        if size:
            controllers[row[0]] = (*map(int, size.groups()), gamma(blob(props, "GAMMA_LUT")))
    displays = []
    for row, props in records(text, "Connectors"):
        if len(row) < 4 or row[2] != "connected" or not re.fullmatch(CONNECTOR, row[3]):
            continue
        crtc = controllers.get(encoders.get(row[1]))
        if crtc is None:
            continue
        width, height, (lut, count) = crtc
        tf = transfer(blob(props, "HDR_OUTPUT_METADATA"))
        if tf == "unknown":
            result = "unknown"
        elif tf != "pq":
            result = "not_pq"
        elif lut == "unknown":
            result = "unknown"
        else:
            result = "possible_mismatch" if lut == "modified" else "clear"
        displays.append(dict(card=card, output=row[3], width=width, height=height,
                             transfer=tf, gamma_entries=count, gamma_lut=lut, result=result))
    return displays


def scan(tool):
    displays, warnings = [], []
    for path in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        if not re.fullmatch(r"card\d+", path.name):
            continue
        try:
            driver = (path / "device/driver").resolve(strict=True).name
            node = "/dev/dri/" + path.name
            # Only query encoders, connectors and planes. Never issue modesets.
            cmd = [tool, "-M", driver, "-D", node, "-a", "-e", "-c", "-p"]
            info = subprocess.run(cmd, check=True, capture_output=True, timeout=5,
                                  encoding="utf-8", errors="replace", env={**os.environ, "LC_ALL": "C"})
            displays.extend(parse(info.stdout, path.name))
        except (OSError, ValueError, subprocess.SubprocessError):
            warnings.append(f"Could not read {path.name}. Check display access and modetest support.")
    return displays, warnings


def style(text, code):
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR") or os.getenv("TERM") == "dumb":
        return text
    return f"\033[{code}m{text}\033[0m"


def describe(display):
    d = display
    transfer_name = {"pq": "HDR (PQ)", "hlg": "HDR (HLG)", "sdr": "SDR",
                     "traditional_hdr": "traditional HDR", "none": "no HDR metadata",
                     "unknown": "unknown transfer function"}[d["transfer"]]
    count = d["gamma_entries"]
    lut = d["gamma_lut"] + (f" ({count:,} entries)" if count else "")
    label, color, advice = {
        "clear": ("CLEAR", "1;32", "No extra gamma correction detected."),
        "possible_mismatch": ("POSSIBLE MISMATCH", "1;33", "Capture may miss this correction."),
        "not_pq": ("NO PQ SIGNAL", "1;36", "Check the host output and client HDR settings."),
        "unknown": ("UNKNOWN", "1;33", "The driver reported incomplete display data."),
    }[d["result"]]
    output = style(f"{d['card']}/{d['output']}", "1")
    lines = [f"{output}   {d['width']}×{d['height']}   {transfer_name}",
             f"  Gamma table {lut}",
             f"  {style(label, color)}   {advice}"]
    if d["result"] == "possible_mismatch":
        lines.append("  KDE Plasma users can try Prefer accuracy on this display.")
    return "\n".join(lines)


def demo():
    # No display probes or permissions needed. Use the normal result formatter.
    screen = dict(card="card1", output="DP-2", width=3840, height=2160, transfer="pq")
    print(style("HDR Stream Check", "1;36"), "  /  Demo with simulated data\n")
    print(describe(dict(screen, gamma_lut="modified", gamma_entries=4096,
                        result="possible_mismatch")))
    print("\n" + style("After changing the KDE preference", "1;36") + "\n")
    print(describe(dict(screen, gamma_lut="empty", gamma_entries=0, result="clear")))
    print("\nCompare the same scene in Moonlight to verify the picture.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=CAVEAT)
    parser.add_argument("--version", action="version", version="HDR Stream Check " + VERSION)
    parser.add_argument("--output", help="Select one output, e.g. DP-2 or card1/HDMI-A-1")
    parser.add_argument("--json", action="store_true", help="Print a machine-readable report")
    parser.add_argument("--demo", action="store_true", help="Show simulated before and after results without probing hardware")
    args = parser.parse_args(argv)
    if args.demo:
        if args.output is not None or args.json:
            parser.error("--demo cannot be combined with --output or --json")
        demo()
        return 0
    tool = shutil.which("modetest")
    if not tool:
        displays, warnings, status = [], ["Install the modetest utility from libdrm."], 2
    else:
        displays, warnings = scan(tool)
        if args.output is not None:
            displays = [d for d in displays if args.output in
                        (d["output"], d["card"] + "/" + d["output"])]
        if args.output is not None and len(displays) > 1:
            displays, status = [], 2
            warnings.append("Multiple displays match. Include the card name, e.g. card1/DP-2.")
        elif not displays:
            status = 1
            warnings.append("No matching active displays found. Run without --output to list displays."
                            if args.output else "No active displays found. Run on the Linux streaming host.")
        else:
            status = 0
    if args.json:
        print(json.dumps(dict(outputs=displays, warnings=warnings)))
    else:
        for message in warnings:
            print(message, file=sys.stderr)
        if displays:
            print(style("HDR Stream Check", "1;36"), " ", VERSION)
            print()
            print("\n\n".join(map(describe, displays)), textwrap.fill(CAVEAT, width=72), sep="\n\n")
    return status


if __name__ == "__main__":
    sys.exit(main())
