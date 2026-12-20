"""Regression tests for the sniper evidence verifier, without launching the game."""

from pathlib import Path
import unittest

from verify_a87_stagef_runtime_log import verify_a87_snipe_convert


# Synthetic parser input only. Actual acceptance requires a new engine log.
def sample_run():
    lines = [
        "snipe watch frame=0 sourceId=1 victimId=2 victim=A87BLUE owner=Russians hp=400",
        "stagef object phase=baseline type=A87SNIPE owner=ZJTRCountry id=1",
        "stagef object phase=baseline type=A87BLUE owner=Russians id=2",
        "newunit snipe-convert order case=a87-snipe-convert sniper=1 victim=2 mission=Attack",
    ]
    for index, (rank, damage, hp) in enumerate([("0->1", 200, 200), ("1->2", 199, 1), ("2->2", 0, 1)]):
        lines += [
            f"convertonfire source=A87SNIPE sourceId=1 victim=A87BLUE victimId=2 rank={rank} owner=ZJTRCountry",
            f"snipe settled frame={100 + 150 * index} sourceId=1 victimId=2 victim=A87BLUE owner=Russians "
            f"damage={damage} hp={hp} rank={rank[-1]} alive=1",
        ]
    for name, target, owner, hp, after in (
            ("full", "A87N", "Russians", 200, 1), ("two", "A87N", "Russians", 2, 1),
            ("one", "A87N", "Russians", 1, 1), ("plate", "A87PROTO", "Russians", 400, 275),
            ("same", "A87YELLOW", "ZJTRCountry", 10, 0), ("other", "E1", "Russians", 10, 0)):
        lines.append(f"snipe matrix test={name} sourceId=1 victim={target} owner={owner} weapon=AWP "
                     f"raw=125 before={hp} damage={hp - after} after={after} alive={int(after > 0)}")
    return "\n".join(f"[A87] {line}" for line in lines)


class SniperLogTest(unittest.TestCase):
    def test_complete_pair(self):
        verify_a87_snipe_convert(sample_run())

    def test_rejects_false_positive(self):
        original = sample_run()
        for old, new in (
                ("0->1", "1->2"), ("2->2", "2->2 spawned=A87N"),
                ("sourceId=1 victim=A87BLUE", "sourceId=8 victim=A87BLUE"),
                ("victimId=2 rank=1", "victimId=9 rank=1"),
                ("victim=2 mission", "victim=0 mission"),
                ("snipe settled frame=400", "missing frame=400"),
                ("owner=Russians damage=0", "owner=ZJTRCountry damage=0"),
                ("hp=1 rank=2 alive=1", "hp=0 rank=2 alive=0"),
                ("before=1 damage=0 after=1", "before=1 damage=1 after=0"),
                ("before=2 damage=1 after=1", "before=2 damage=0 after=2"),
                ("before=10 damage=10 after=0 alive=0", "before=10 damage=9 after=1 alive=1")):
            with self.subTest(old=old):
                self.assertIn(old, original)
                with self.assertRaises(AssertionError):
                    verify_a87_snipe_convert(original.replace(old, new))

    def test_historical_mid_phase_is_insufficient(self):
        # Keep this test reproducible on clones without the local 0.8.53 archive.
        legacy = "\n".join(line for line in sample_run().splitlines()
                           if "snipe settled" not in line)
        legacy += "\n[A87] stagef object phase=mid type=A87BLUE owner=Russians id=2 hp=75 alive=1"
        with self.assertRaisesRegex(AssertionError, "post-damage evidence"):
            verify_a87_snipe_convert(legacy)
        directory = Path(__file__).resolve().parents[1] / "docs/evidence/stagef"
        for path in directory.glob("a87_snipe_convert_PASS_A87-EXT-0.8.53_*.log"):
            with self.assertRaisesRegex(AssertionError, "post-damage evidence"):
                verify_a87_snipe_convert(path.read_text(encoding="utf-8", errors="replace"))


if __name__ == "__main__":
    unittest.main()
