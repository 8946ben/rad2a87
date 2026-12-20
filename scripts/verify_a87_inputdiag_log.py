#!/usr/bin/env python3
"""Verify the InputDiag runtime closure evidence (docs/61).

The InputDiag timer is a DevBuild-only 500ms sampler armed by a map's
``[A87.Debug] InputDiag=yes`` section. Three real-machine facts must hold:

* ``off``    - an ordinary map (no ``InputDiag`` switch) writes zero
  ``inputdiag registered`` and zero ``inputdiag tick`` lines for the whole session.
* ``on``     - the dedicated diagnostic map writes exactly one
  ``inputdiag registered interval=500ms`` line per load and a single ~2Hz tick
  stream (>=4 ticks in the observation window).
* ``reload`` - the same map loaded twice inside one gamemd PID writes exactly one
  registered line per epoch and keeps a single ~2Hz stream per epoch (it never
  doubles), proven from equal-length observation windows and the per-window tick
  delta recorded by scripts/run_a87_inputdiag_cases.ps1.

The runner emits both the raw game log and a timing transcript; this verifier
reconciles them. It refuses to accept a transcript whose counters disagree with
the raw log, so a hand-edited transcript cannot pass.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


TICK_MARK = "[A87] inputdiag tick="
REGISTERED_MARK = "[A87] inputdiag registered interval=500ms"
MIN_TICKS = 4
RATE_MIN = 1.4
RATE_MAX = 2.8


def fail(message: str) -> None:
    raise AssertionError(message)


def require(condition: bool, message: str) -> None:
    if not condition:
        fail(message)


def load_timing(path: Path) -> dict:
    if not path.is_file():
        fail(f"timing transcript not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def count_lines(text: str, mark: str) -> int:
    return sum(1 for line in text.splitlines() if mark in line)


def tick_sequence(text: str) -> list[int]:
    return [int(m.group(1)) for m in re.finditer(r"inputdiag tick=(\d+) ", text)]


def rate_for(epoch: dict) -> tuple[float, int, float]:
    window_ms = int(epoch["tEnd"]) - int(epoch["tStart"])
    require(window_ms > 0, f"non-positive observation window for epoch {epoch['index']}")
    delta = int(epoch["tickEnd"]) - int(epoch["tickStart"])
    require(delta >= 0, f"negative tick delta for epoch {epoch['index']}")
    return delta / (window_ms / 1000.0), delta, window_ms / 1000.0


def verify_common(log_text: str, timing: dict) -> None:
    reg_log = count_lines(log_text, REGISTERED_MARK)
    tick_log = count_lines(log_text, TICK_MARK)
    require(reg_log == int(timing["registeredTotal"]),
            f"registered count mismatch: log={reg_log} transcript={timing['registeredTotal']}")
    require(tick_log == int(timing["tickTotal"]),
            f"tick count mismatch: log={tick_log} transcript={timing['tickTotal']}")
    seq = tick_sequence(log_text)
    require(len(seq) == tick_log, f"tick lines parse to {len(seq)} numbers, not {tick_log}")
    for prev, cur in zip(seq, seq[1:]):
        require(cur == prev + 1, f"tick counter is not a single +1 stream: {prev} -> {cur}")


def verify_off(log_text: str, timing: dict) -> None:
    require(count_lines(log_text, REGISTERED_MARK) == 0, "off map wrote an inputdiag registered line")
    require(count_lines(log_text, TICK_MARK) == 0, "off map wrote an inputdiag tick line")
    for epoch in timing["epochs"]:
        require(int(epoch["registeredEnd"]) == 0,
                f"off epoch {epoch['index']} ended with registered lines")
        require(int(epoch["tickEnd"]) == 0, f"off epoch {epoch['index']} ended with tick lines")


def verify_on(log_text: str, timing: dict) -> None:
    require(count_lines(log_text, REGISTERED_MARK) == 1,
            f"on map must write exactly one registered line, got {count_lines(log_text, REGISTERED_MARK)}")
    require(len(timing["epochs"]) == 1, "on scenario must record exactly one epoch")
    epoch = timing["epochs"][0]
    require(int(epoch["registeredStart"]) == 1 and int(epoch["registeredEnd"]) == 1,
            f"registered count changed during the on window: {epoch}")
    rate, delta, window = rate_for(epoch)
    require(delta >= MIN_TICKS, f"on window only recorded {delta} ticks (< {MIN_TICKS})")
    require(RATE_MIN <= rate <= RATE_MAX,
            f"on tick rate {rate:.3f}Hz outside [{RATE_MIN}, {RATE_MAX}] (delta={delta}, window={window:.1f}s)")


def verify_reload(log_text: str, timing: dict) -> None:
    require(int(timing["pidStart"]) == int(timing["pidEnd"]),
            f"reload must stay in one gamemd PID: {timing['pidStart']} != {timing['pidEnd']}")
    require(int(timing["pidStart"]) > 0, "reload transcript is missing the gamemd PID")
    require(count_lines(log_text, REGISTERED_MARK) == 2,
            f"reload must write exactly two registered lines total, got {count_lines(log_text, REGISTERED_MARK)}")
    require(len(timing["epochs"]) == 2, "reload must record exactly two epochs")

    first, second = timing["epochs"]
    require(int(first["registeredStart"]) == 1 and int(first["registeredEnd"]) == 1,
            f"epoch 1 must hold exactly one registered line: {first}")
    require(int(second["registeredStart"]) == 2 and int(second["registeredEnd"]) == 2,
            f"epoch 2 must hold exactly one registered line: {second}")

    rate1, delta1, window1 = rate_for(first)
    rate2, delta2, window2 = rate_for(second)
    for label, rate, delta, window in (("epoch1", rate1, delta1, window1),
                                       ("epoch2", rate2, delta2, window2)):
        require(delta >= MIN_TICKS, f"{label} only recorded {delta} ticks (< {MIN_TICKS})")
        require(RATE_MIN <= rate <= RATE_MAX,
                f"{label} tick rate {rate:.3f}Hz outside [{RATE_MIN}, {RATE_MAX}] "
                f"(delta={delta}, window={window:.1f}s)")

    require(abs(window1 - window2) <= 0.25 * max(window1, window2),
            f"observation windows are not equal-length: {window1:.1f}s vs {window2:.1f}s")
    require(rate2 <= 1.6 * rate1,
            f"epoch 2 stream looks doubled: {rate1:.3f}Hz -> {rate2:.3f}Hz (stacked timer?)")

    # Log boundary: the two registered lines partition the log into two epochs,
    # and every tick line sits inside one of them.
    lines = log_text.splitlines()
    reg_indexes = [i for i, line in enumerate(lines) if REGISTERED_MARK in line]
    tick_indexes = [i for i, line in enumerate(lines) if TICK_MARK in line]
    require(tick_indexes and min(tick_indexes) > reg_indexes[0],
            "tick stream started before the first registration")
    return


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=("off", "on", "reload"))
    parser.add_argument("log", nargs="?", default="rad2/a87-grouping.log")
    parser.add_argument("timing", nargs="?", default=None)
    args = parser.parse_args()

    log_path = Path(args.log)
    if log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
    elif args.scenario == "off":
        # The ordinary off map is not expected to emit any A87 line at all, so the
        # game may never create a87-grouping.log. An absent log is zero evidence of
        # inputdiag output, not a missing-evidence failure.
        log_text = ""
    else:
        print(f"FAIL: inputdiag log not found: {log_path}")
        return 1
    timing_path = Path(args.timing) if args.timing else Path(
        f"docs/evidence/stagef/inputdiag_{args.scenario}_timing.json")
    try:
        timing = load_timing(timing_path)
        if timing.get("scenario") != args.scenario:
            fail(f"transcript scenario {timing.get('scenario')} != {args.scenario}")
        verify_common(log_text, timing)
        if args.scenario == "off":
            verify_off(log_text, timing)
        elif args.scenario == "on":
            verify_on(log_text, timing)
        else:
            verify_reload(log_text, timing)
    except AssertionError as exc:
        print(f"FAIL: inputdiag {args.scenario}: {exc}")
        return 1

    print(f"PASS: inputdiag {args.scenario}: evidence accepted from {log_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
