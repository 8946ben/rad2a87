#!/usr/bin/env python3
"""Static gate: every A87::AuditLog format string must match its argument list.

Why this exists
---------------
0.8.21 produced a C0000005 inside Phobos.dll during the e-disarm observe run.
The module bases logged by the fixture put the faulting address at
Phobos+0xC25C0, a statically linked CRT routine that walks a string looking for
a NUL, and the disassembly showed the classic `%s` shape: a bounded scan over
`[ebp+8]` as a pointer. The cause was in our own new line:

    A87::AuditLog("... disarmMode=%s action=ivan-attack-carrier ...", id, ...);

`disarmMode=%s` had no matching argument, so vfprintf consumed the next value --
the Ivan's UniqueID, 0x1032015 -- as a `char*` and dereferenced it. Three paired
real-game runs were spent isolating it before the address was resolved.

The bug is silent: the compiler does not warn about it unless the format is
checked, and the failure surfaces as an access violation in game code that has
nothing to do with the log line. So the count is checked here instead.

What it checks
--------------
For every `A87::AuditLog(...)` call in ext/a87, the number of `%` conversions in
the concatenated string literals must equal the number of top-level arguments.
Argument counting understands string literals, character literals, parentheses
and braces, so a comma inside `foo(a, b)` or `'%'` is not counted as a separator.
It is deliberately a count check and not a type check: a count mismatch is the
fatal, unambiguous form of this bug, and type mismatches with matching counts are
not what bit us.

Exit code 0 = every call matches, 1 = at least one does not.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = sorted((ROOT / "ext" / "a87").glob("*.cpp"))

# A % conversion: optional flags, width, precision, then a length modifier and a
# conversion character. '%%' is a literal percent and consumes no argument.
CONVERSION = re.compile(r"%(?:%|[-+ #0]*\d*(?:\.\d+)?(?:hh|h|ll|l|j|z|t|L)?[a-zA-Z])")
CALL = re.compile(r"A87::AuditLog\s*\(")


def split_arguments(text: str) -> list[str]:
    """Split a call's argument text on top-level commas.

    String and character literals are consumed whole so a comma or a brace inside
    them cannot be mistaken for a separator, and bracket depth is tracked so a
    comma inside foo(a, b) or a brace initialiser is not counted either.
    """
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    index = 0
    length = len(text)

    while index < length:
        char = text[index]

        if char == '"' or char == "'":
            quote = char
            current.append(char)
            index += 1
            while index < length:
                current.append(text[index])
                if text[index] == "\\" and index + 1 < length:
                    current.append(text[index + 1])
                    index += 2
                    continue
                if text[index] == quote:
                    index += 1
                    break
                index += 1
            continue

        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append("".join(current))
            current = []
            index += 1
            continue

        current.append(char)
        index += 1

    parts.append("".join(current))
    return parts


def extract_call(source: str, open_paren: int) -> str | None:
    """Return the text between the call's parentheses, or None if unbalanced."""
    depth = 1
    index = open_paren + 1
    length = len(source)

    while index < length:
        char = source[index]

        if char == '"' or char == "'":
            quote = char
            index += 1
            while index < length:
                if source[index] == "\\":
                    index += 2
                    continue
                if source[index] == quote:
                    break
                index += 1
            index += 1
            continue

        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return source[open_paren + 1:index]

        index += 1

    return None


def strip_comments(text: str) -> str:
    """Blank out C++ comments while preserving every character offset.

    Comments have to go before anything is scanned. A comment inside an argument
    list can contain quotes and commas -- the object-dump call carries the note
    ``docs/65 listed "the log never shows AttachedBomb" as a reason`` -- and a
    scanner that reads those as code reports a mismatch that does not exist.
    Replacing each comment with spaces rather than deleting it keeps the reported
    line numbers correct.
    """
    out: list[str] = []
    index = 0
    length = len(text)

    while index < length:
        char = text[index]

        if char == '"' or char == "'":
            quote = char
            out.append(char)
            index += 1
            while index < length:
                out.append(text[index])
                if text[index] == "\\" and index + 1 < length:
                    out.append(text[index + 1])
                    index += 2
                    continue
                if text[index] == quote:
                    index += 1
                    break
                index += 1
            continue

        if char == "/" and index + 1 < length and text[index + 1] == "/":
            while index < length and text[index] != "\n":
                out.append(" ")
                index += 1
            continue

        if char == "/" and index + 1 < length and text[index + 1] == "*":
            out.append("  ")
            index += 2
            while index < length:
                if text[index] == "*" and index + 1 < length and text[index + 1] == "/":
                    out.append("  ")
                    index += 2
                    break
                out.append("\n" if text[index] == "\n" else " ")
                index += 1
            continue

        out.append(char)
        index += 1

    return "".join(out)


def check_source(path: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    scannable = strip_comments(source)
    failures: list[str] = []

    for match in CALL.finditer(scannable):
        line = source[:match.start()].count("\n") + 1
        call = extract_call(scannable, match.end() - 1)
        if call is None:
            failures.append(f"{path.name}:{line}: unbalanced A87::AuditLog call")
            continue

        parts = split_arguments(call)
        if not parts or not parts[0].strip():
            failures.append(f"{path.name}:{line}: A87::AuditLog has no format string")
            continue

        # Only the first argument is the format; anything before it would itself
        # be a mistake, but the count check below catches that as a mismatch.
        literal = re.findall(r'"((?:[^"\\]|\\.)*)"', parts[0])
        if not literal:
            failures.append(
                f"{path.name}:{line}: first A87::AuditLog argument is not a string literal")
            continue

        conversions = sum(1 for spec in CONVERSION.findall("".join(literal))
                          if spec != "%%")
        arguments = len([part for part in parts[1:] if part.strip()])

        if conversions != arguments:
            failures.append(
                f"{path.name}:{line}: A87::AuditLog has {conversions} conversion(s) "
                f"but {arguments} argument(s); a %s with no matching char* argument "
                f"makes vfprintf dereference an integer as a pointer "
                f"(this exact mismatch caused the 0.8.21 C0000005)")

    return failures


def main() -> int:
    if not SOURCES:
        print("FAIL: no ext/a87 sources found")
        return 1

    failures: list[str] = []
    for path in SOURCES:
        failures.extend(check_source(path))

    if failures:
        print(f"FAIL ({len(failures)}):")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    print(f"PASS: every A87::AuditLog call in {len(SOURCES)} ext/a87 sources has a "
          f"matching format string")
    return 0


if __name__ == "__main__":
    sys.exit(main())