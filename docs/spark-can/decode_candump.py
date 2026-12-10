#!/usr/bin/env python3
"""Summarize a candump log using REV's SPARK frame names.

    candump -L can_s0 > capture.log        # on the robot; stop with Ctrl+C
    python decode_candump.py capture.log   # here; uses spark.public.dbc next to this script
    python decode_candump.py capture.log --dbc other.dbc --api 2e0 --api 002

Prints one line per CAN ID: count, rate, first time seen, payload lengths, how many different payloads,
the most common payload, and the decoded FRC fields (device type / manufacturer / API / device number)
with REV's frame name. --api <hex> also prints that frame's signal layout from the DBC.
Stdlib only.
"""
import argparse
import collections
import os
import re

TYPES = {0: "broadcast", 1: "robot-ctrl", 2: "motor-ctrl", 3: "relay", 4: "gyro", 5: "accel", 6: "ultrasonic",
         7: "gear-tooth", 8: "power-dist", 9: "pneumatics", 10: "misc", 11: "io-breakout", 12: "servo",
         31: "fw-update"}
MFRS = {0: "broadcast", 1: "NI", 2: "LM", 3: "DEKA", 4: "CTRE", 5: "REV", 6: "Grapple", 7: "MindSensors",
        8: "TeamUse", 9: "Kauai", 10: "Copperforge", 11: "PWF", 12: "Studica", 13: "TheThriftyBot",
        14: "ReduxRobotics", 15: "AndyMark", 16: "VividHosting"}
LINE = re.compile(r"\((\d+\.\d+)\) (\S+) ([0-9A-Fa-f]+)#(R\d*|#?[0-9A-Fa-f]*)")


def load_dbc(path):
    """{can_id_without_device: {"name", "dlc", "sigs", "comment"}} for device number 0."""
    txt = open(path, encoding="latin-1").read()
    msgs, cur = {}, None
    for line in txt.splitlines():
        m = re.match(r"BO_ (\d+) (\w+): (\d+)", line)
        if m:
            cur = msgs[int(m.group(1)) & 0x1FFFFFFF] = {"name": m.group(2), "dlc": int(m.group(3)),
                                                        "sigs": [], "comment": ""}
            continue
        m = re.match(r"\s+SG_ (\w+)\s*\S*\s*: (\d+)\|(\d+)@(\d)([+-]) \(([^,]+),([^)]+)\) \[[^\]]*\] \"([^\"]*)\"",
                     line)
        if m and cur is not None:
            cur["sigs"].append(m.groups())
    for m in re.finditer(r'CM_ BO_ (\d+) "([^"]*)";', txt, re.S):
        cid = int(m.group(1)) & 0x1FFFFFFF
        if cid in msgs:
            msgs[cid]["comment"] = " ".join(m.group(2).split())
    return msgs


def fields(cid):
    return (cid >> 24) & 0x1F, (cid >> 16) & 0xFF, (cid >> 6) & 0x3FF, cid & 0x3F


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log")
    ap.add_argument("--dbc", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "spark.public.dbc"))
    ap.add_argument("--api", action="append", default=[], help="print the DBC layout of this API (hex), repeatable")
    a = ap.parse_args()
    dbc = load_dbc(a.dbc)

    frames = []
    for line in open(a.log):
        m = LINE.match(line)
        if m:
            ts, _, cid, data = m.groups()
            if data.startswith("R"):  # remote frame (RTR): a request, no data; shown as len "R<n>"
                frames.append((float(ts), int(cid, 16), "R" + (data[1:] or "0")))
            else:
                frames.append((float(ts), int(cid, 16), bytes.fromhex(data[1:] if data.startswith("#") else data)))
    if not frames:
        raise SystemExit("no candump -L lines found")
    t0, t1 = frames[0][0], frames[-1][0]
    span = max(t1 - t0, 1e-9)
    print(f"{len(frames)} frames over {span:.1f} s")
    seen = collections.OrderedDict()
    for ts, cid, d in frames:
        e = seen.setdefault(cid, {"n": 0, "first": ts, "lens": set(), "data": collections.Counter()})
        e["n"] += 1
        e["lens"].add(d if isinstance(d, str) else len(d))
        e["data"][d if isinstance(d, str) else d.hex()] += 1
    print(f"{'id':>8} {'count':>6} {'Hz':>6} {'first':>7} {'len':<5} {'diff':>4}  {'most common':<16}  decoded")
    for cid, e in sorted(seen.items()):
        t, mfr, api, dev = fields(cid)
        frame = dbc.get(cid & ~0x3F, {}).get("name", "") if mfr == 5 else ""
        print(f"{cid:08X} {e['n']:6d} {e['n'] / span:6.1f} {e['first'] - t0:7.2f} {','.join(sorted(map(str, e['lens']))):<5}"
              f" {len(e['data']):4d}  {e['data'].most_common(1)[0][0]:<16}  "
              f"{TYPES.get(t, t)}/{MFRS.get(mfr, mfr)} api={api:#05x} dev={dev} {frame}")
    for h in a.api:
        api = int(h, 16)
        hits = [(cid, m) for cid, m in dbc.items() if (cid >> 6) & 0x3FF == api]
        if not hits:
            print(f"\napi {api:#05x}: not in the DBC")
        for cid, m in hits:
            print(f"\napi {api:#05x} {m['name']} dlc={m['dlc']}  {m['comment']}")
            for name, start, length, order, sign, scale, off, unit in m["sigs"]:
                print(f"  {name:<30} bit {start:>2} len {length:>2} {'little' if order == '1' else 'big'}-endian "
                      f"{'signed' if sign == '-' else 'unsigned'} x{scale} +{off} {unit}")


if __name__ == "__main__":
    main()
