#!/usr/bin/env python3
"""Verify the pinned Phobos/SyringeEx runtime payload and deployment."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

EXPECTED = {
    "Ares.dll": (879104, "4CBE28DF7F5E8EB4CB6383DB6209B8D4537AA98518EA9EE25A0F0408FFFCA93A"),
    "Phobos.dll": (1064960, "7B8C37E1B82E2296E4DBABD2F00C7B53B9D52590E021684FAFADDAE32218FC85"),
    "Phobos.pdb": (23498752, "0447B4F9AD07DA5F4F407D48B907CE3DBD66DEA8BD1586399F10913D97288983"),
    "Syringe.exe": (868864, "61309451E28D2FCA70A2542CD47917A03CB212AF880C569FD286C6B9BBC54200"),
    "Syringe.pdb": (7442432, "0B8A9DB891144A06E6BAC1007D1603A9232D43735F6058CFF9592F2FEF5FAF5D"),
    "license_phobos.txt": (7652, "E3A994D82E644B03A792A930F574002658412F62407F5FEE083F2555C5F23118"),
    "license_syringeex.txt": (7652, "E3A994D82E644B03A792A930F574002658412F62407F5FEE083F2555C5F23118"),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def verify(directory: Path, label: str) -> None:
    errors: list[str] = []
    for name, (expected_size, expected_hash) in EXPECTED.items():
        path = directory / name
        if not path.is_file():
            errors.append(f"missing {label}/{name}")
            continue
        actual_size = path.stat().st_size
        if actual_size != expected_size:
            errors.append(
                f"size {label}/{name}: expected {expected_size}, got {actual_size}"
            )
            continue
        actual_hash = sha256(path)
        if actual_hash != expected_hash:
            errors.append(
                f"sha256 {label}/{name}: expected {expected_hash}, got {actual_hash}"
            )
    if errors:
        raise SystemExit("FAIL:\n- " + "\n- ".join(errors))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--deployed",
        action="store_true",
        help="also verify the runtime files in rad2/",
    )
    args = parser.parse_args()

    verify(ROOT / "mod", "mod")
    if args.deployed:
        verify(ROOT / "rad2", "rad2")

    where = "mod and deployed rad2" if args.deployed else "mod"
    print(
        "PASS: pinned Ares 3.0p1 + Phobos 0.4.0.2 + "
        f"SyringeEx 0.1.0.2 runtime in {where}"
    )


if __name__ == "__main__":
    main()
