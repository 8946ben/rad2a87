"""Run with python scripts/test_a87_mining_runtime_log.py. Evidence stays read-only."""

from pathlib import Path
import unittest

from verify_a87_stagef_runtime_log import last_case_run, verify_case


def archived_run(case: str, version: str) -> str:
    directory = Path(__file__).resolve().parents[1] / "docs/evidence/stagef"
    path = next(directory.glob(f"{case.replace('-', '_')}_PASS_{version}_*.log"))
    return last_case_run(path.read_text(encoding="utf-8", errors="replace"), case)


class MiningLogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.regen = archived_run("min-m06a", "0.8.25")
        cls.move = archived_run("min-v06", "0.8.27")

    def test_original_evidence(self):
        verify_case("min-m06a", self.regen)
        verify_case("min-v06", self.move)

    def test_regeneration_never_happened(self):
        lines = self.regen.splitlines()
        post = iter(line.replace("phase=post-damage", "phase=final") for line in lines
                    if "mining node phase=post-damage " in line)
        run = "\n".join(next(post) if "mining node phase=final " in line else line
                        for line in lines)
        with self.assertRaises(AssertionError):
            verify_case("min-m06a", run)

    def test_regeneration_wrong_identity(self):
        row = next(line for line in self.regen.splitlines()
                   if "mining node phase=final " in line and "index=0 " in line)
        for replacement in ("slave=1032523", "slave=1033329", "factory=999", "index=1"):
            key = replacement.split("=")[0]
            field = next(field for field in row.split() if field.startswith(key + "="))
            with self.subTest(replacement=replacement), self.assertRaises(AssertionError):
                verify_case("min-m06a", self.regen.replace(row, row.replace(field, replacement)))

    def test_incomplete_damage(self):
        targets = [line for line in self.regen.splitlines()
                   if "mining damage case=min-m06a target=" in line]
        self.assertEqual(len(targets), 3)
        partial = self.regen.replace(targets[-1], "").replace("issued=3", "issued=2")
        with self.assertRaises(AssertionError):
            verify_case("min-m06a", partial)

    def test_full_roster_transfers_garrison(self):
        run = archived_run("min-m06a", "A87-EXT-0.8.55")
        verify_case("min-m06a", run)
        for key, changed in (("passengers=2", "passengers=1"), ("sum=50", "sum=25"),
                             ("occupants=2 fp=1.6666", "occupants=2 fp=0.0100")):
            self.assertIn(key, run)
            with self.subTest(key=key), self.assertRaises(AssertionError):
                verify_case("min-m06a", run.replace(key, changed))

    def test_move_with_initial_miner(self):
        no_growth = self.move.replace("miners=0/20", "miners=1/20")
        with self.assertRaises(AssertionError):
            verify_case("min-v06", no_growth)
        wrong_nodes = no_growth.replace("slaveCount=1", "slaveCount=2")
        with self.assertRaises(AssertionError):
            verify_case("min-v06", wrong_nodes)
        current = wrong_nodes.replace("slaveNodes=1", "slaveNodes=2")
        verify_case("min-v06", current)
        five = self.move.replace("miners=0/20", "miners=5/20")
        with self.assertRaises(AssertionError):
            verify_case("min-v06", five)
        verify_case("min-v06", five.replace("slaveCount=1", "slaveCount=6")
                    .replace("slaveNodes=1", "slaveNodes=6"))

    def test_move_duplicate_or_wrong_entrant(self):
        row = next(line for line in self.move.splitlines() if "mining convert entrant=" in line)
        for run in (self.move.replace(row, row + "\n" + row),
                    self.move.replace("phase=final type=A87N owner=ZJTRCountry id=1032012 ",
                                      "phase=final type=A87N owner=ZJTRCountry id=1032016 "),
                    self.move.replace("passengers=0", "passengers=1")):
            with self.assertRaises(AssertionError):
                verify_case("min-v06", run)


if __name__ == "__main__":
    unittest.main()
