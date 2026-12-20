"""Offline spawn regression. Run with Python, Git and g++ (C++17).

Use the actual A87 spawn and clone-release functions, including their DevBuild
diagnostics. Only engine services and the outcome of placement are simulated.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "ext/a87"


def function(source: str, signature: str) -> str:
    """The outer closing brace of these functions lines up with the signature."""
    match = re.search(r"^([ \t]*)" + re.escape(signature) + r"\(.*?^\1}", source, re.M | re.S)
    if not match:
        raise AssertionError(f"cannot extract {signature}")
    return match[0]


def placement_result(work: Path) -> str:
    # Replay the patch against upstream, independent of the current build tree.
    target = Path("src/Ext/TechnoType/Body.cpp")
    dest = work / target
    dest.parent.mkdir(parents=True)
    dest.write_bytes(subprocess.check_output(
        ["git", "show", f"HEAD:{target.as_posix()}"], cwd=ROOT / "third_party/Phobos"))
    patch = ROOT / "patches/0034-a87-createunit-placement-failure.patch"
    subprocess.run(["git", "apply", str(patch)], cwd=work, check=True)
    create = function(dest.read_text(encoding="utf-8"), "TechnoClass* TechnoTypeExt::CreateUnit")
    # Substitute only the engine's success-side setup. Keep the entire failure
    # branch and the common return, including the former stale-pointer path.
    branch = re.search(r"^([ \t]*)if \(success\)\s*\{.*?^\1\}(.*?return pTechno;)", create, re.M | re.S)
    if not branch:
        raise AssertionError("cannot extract CreateUnit placement handling")
    return "if (success) {}" + branch[2]


ENGINE = r"""
#include "A87Reinforcements.h"
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <deque>
#include <string>
using namespace A87;
template<class T> using ValueableVector = std::vector<T>;
enum class MarkType { Change };
enum class DirType { North };
enum class Mission { Guard, Hunt };
struct CoordStruct { int X, Y, Z; };
struct CellClass { static auto Coord2Cell(CoordStruct c) { return c; } };
struct TechnoTypeClass { const char* ID; };
struct HouseClass {
    TechnoTypeClass* Type;
    static HouseClass* FindNeutral();
};
TechnoTypeClass neutralType{"Neutral"};
HouseClass neutral{&neutralType};
HouseClass* HouseClass::FindNeutral() { return &neutral; }
struct VeterancyStruct {
    double rank;
    explicit VeterancyStruct(double value) : rank(value) {}
    bool IsElite() const { return rank >= 2; }
    bool IsVeteran() const { return rank >= 1; }
};
struct TechnoClass {
    TechnoTypeClass* type;
    HouseClass* Owner;
    unsigned UniqueID;
    Mission mission;
    VeterancyStruct Veterancy{0};
    int cleaned = 0, marked = 0;
    void UnInit() { ++cleaned; }
    void Mark(MarkType) { ++marked; }
    void ForceMission(Mission m) { mission = m; }
    auto GetTechnoType() { return type; }
    CoordStruct GetCenterCoords() { return {}; }
    CoordStruct GetCoords() { if (cleaned) throw "read after cleanup"; return {}; }
};
struct Field { int value; int Get() const { return value; } };
struct Extensions {
    ValueableVector<TechnoTypeClass*> A87_DeferredClones;
    Field A87_DeferredCloningRank{1}, A87_DeferredCloningNeutral{1};
    Extensions* Find(void*) { return this; }
};
namespace TechnoExt { Extensions ExtMap; }
std::deque<TechnoClass> units;
int failAt = -1;
namespace TechnoTypeExt {
    Extensions ExtMap;
    TechnoClass* CreateUnit(TechnoTypeClass* t, CoordStruct, DirType, void*, HouseClass* owner,
        TechnoClass*, HouseClass*, void*, int, bool, bool, bool, Mission mission, void*) {
        unsigned id = unsigned(units.size()) + 1;
        units.push_back({t, owner, id, mission});
        auto* pTechno = &units.back();
        bool success = int(id) != failAt;
        // PLACEMENT
    }
}
CoordStruct SpawnOffsetFor(int) { return {}; }
TechnoClass* CreateKillCardAtVictim(...) { throw "unexpected victim placement"; }
#define _strcmpi std::strcmp
#define _snprintf_s(buf, limit, ...) std::snprintf(buf, sizeof(buf), __VA_ARGS__)
#define AuditLog std::printf
"""


CASES = r"""
#define CHECK(condition) if (!(condition)) throw #condition
int main() try {
    TechnoTypeClass center{"A87CLON"}, recruit{"A87N"}, blue{"A87BLUE"};
    HouseClass owner{&center};
    TechnoClass factory{&center, &owner, 10, Mission::Guard};
    auto& buffer = TechnoExt::ExtMap.A87_DeferredClones;
    for (int rank : {1, 0, 2}) {
        units.clear();
        failAt = rank == 1 ? 2 : -1;
        TechnoTypeExt::ExtMap.A87_DeferredCloningRank.value = rank;
        buffer = {&recruit, &recruit, &blue};
        ReleaseDeferredClones(&factory);
        ReleaseDeferredClones(&factory);
        CHECK(buffer.empty() && units.size() == 3);
        for (auto& u : units) {
            if (int(u.UniqueID) == failAt) {
                CHECK(u.cleaned == 1 && !u.marked && u.Veterancy.rank == 0);
            } else {
                CHECK(!u.cleaned && u.marked && u.Veterancy.rank == rank);
                CHECK(u.Owner == &neutral && u.mission == Mission::Guard);
            }
        }
    }
    // An elite killer selects the elite quantity without promoting its drops.
    units.clear();
    SpawnReinforcements({&blue}, {{1},{2},{3}}, Reinforcements::RankTier::Elite,
                        {}, &owner, &factory, &center, 10, false);
    CHECK(units.size() == 3);
    for (auto& u : units) { CHECK(!u.cleaned && !u.marked && u.Veterancy.rank == 0); }
} catch (const char* error) { std::fprintf(stderr, "%s\n", error); return 1; }
"""


@unittest.skipUnless(shutil.which("g++"), "g++ with C++17 support is required")
class SpawnRuntimeTest(unittest.TestCase):
    def test_failed_placement_and_clone_rank(self):
        with tempfile.TemporaryDirectory(prefix="a87-spawn-") as tmp:
            work = Path(tmp)
            source = (EXT / "A87Ext.cpp").read_text(encoding="utf-8")
            cpp = ENGINE.replace("// PLACEMENT", placement_result(work))
            for name in ("Reinforcements::RankTier RankOf", "void SpawnReinforcements",
                         "void ReleaseDeferredClones"):
                cpp += function(source, name) + "\n"
            exe = work / "spawn.exe"
            subprocess.run(["g++", "-std=c++17", "-I", str(EXT), str(EXT / "A87Reinforcements.cpp"),
                            "-x", "c++", "-", "-o", str(exe)], input=cpp + CASES,
                           text=True, check=True, cwd=work)
            result = subprocess.run([str(exe)], text=True, capture_output=True, cwd=work)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("A87N:1/2 A87BLUE:1/1", result.stdout)
            self.assertEqual(result.stdout.count("[A87] cloneplaced "), 8)


if __name__ == "__main__":
    unittest.main()
