"""Compile the actual mining tick with a simulated engine and fallible node vector."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


EXT = Path(__file__).resolve().parents[1] / "ext/a87"
COMPILER = shutil.which("g++")


def mining_functions() -> str:
    source = (EXT / "A87Ext.cpp").read_text(encoding="utf-8")
    header = (EXT / "A87Ext.h").read_text(encoding="utf-8")
    parts = re.findall(r"constexpr double (?:Min|Max)GarrisonFirepower = [^;]+;", header)
    for name in ("bool ResolveMiningEntryQuery", "bool IsConvertibleEntrant",
                 "InfantryTypeClass* MinerTypeForEntrant", "int PrimaryWeaponDamage",
                 "void GarrisonGunTick", "static void TryConvertMiningEntrant",
                 "void MiningFactoryTick"):
        # The outer closing brace lines up with the function signature.
        match = re.search(r"^([ \t]*)" + re.escape(name) + r"\(.*?^\1}", source, re.M | re.S)
        if not match:
            raise AssertionError(f"cannot extract {name}")
        parts.append(match[0])
    return "\n".join(parts)


ENGINE = r"""
#include "A87Mining.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#define AuditLog std::printf
#define CHECK(condition) if (!(condition)) throw #condition

namespace A87 {
enum class AbstractType { Unit, Building, Infantry, InfantryType };
enum class MarkType { Change };
enum class SlaveControlStatus { Dead, ScanningForTiberium };
template<class T, class U> T abstract_cast(U* p) { return static_cast<T>(p); }
template<class T> struct Field { T value; T Get() const { return value; } };
struct TechnoTypeClass {
    const char* ID;
    int SlaveRegenRate = 500;
    Field<bool> A87_MiningFactoryEnabled{true}, A87_MiningFactoryConvertible{true};
    Field<int> A87_MiningFactoryFortressCapacity{15}, A87_MiningFactoryMaxMiners{20};
    Field<TechnoTypeClass*> A87_MiningFactoryMinerType{nullptr};
    AbstractType WhatAmI() const { return AbstractType::InfantryType; }
};
using InfantryTypeClass = TechnoTypeClass;
namespace TechnoTypeExt {
    struct { auto Find(TechnoTypeClass* t) { return t; } } ExtMap;
}
template<class T> struct Slots {
    T slots[20]{};
    int Count = 0;
    bool reject = false;
    T operator[](int i) { CHECK(i >= 0 && i < Count); return slots[i]; }
    bool AddItem(T item) {
        if (reject || Count >= 20) return false;
        slots[Count++] = item;
        return true;
    }
    void RemoveItem(int i) {
        CHECK(i >= 0 && i < Count);
        --Count;
        for (int j = i; j < Count; ++j) slots[j] = slots[j+1];
    }
};
int allocated = 0;
template<class T> T* GameCreate() { ++allocated; return new T{}; }
template<class T> void GameDelete(T* p) { --allocated; delete p; }

struct FootClass;
struct SlaveManagerClass;
struct Weapon { int Damage; };
struct WeaponInfo { Weapon* WeaponType; };
struct TechnoClass {
    unsigned UniqueID = 0;
    int Owner = 1, Health = 100;
    bool IsAlive = true, InLimbo = false;
    AbstractType kind = AbstractType::Infantry;
    AbstractType WhatAmI() { return kind; }
    TechnoTypeClass type{"A87N"};
    TechnoTypeClass* Type = &type;
    auto GetTechnoType() { return Type; }
    double FirepowerMultiplier = 1;
    Weapon gun{30};
    WeaponInfo primary{&gun};
    auto GetWeapon(int slot) { return slot ? nullptr : &primary; }
    void Mark(MarkType) {}
    SlaveManagerClass* SlaveManager = nullptr;
    struct {
        FootClass* first = nullptr;
        int NumPassengers = 0;
        auto GetFirstPassenger() { return first; }
    } Passengers;
    int GetOccupantCount();
};
struct FootClass : TechnoClass {
    FootClass* NextObject = nullptr;
    void Limbo() { InLimbo = true; }
    void RegisterDestruction(TechnoClass*) {}
    void UnInit() { CHECK(IsAlive); IsAlive = false; }
    void RemovePassenger(FootClass* p) {
        CHECK(Passengers.first == p);
        Passengers.first = p->NextObject;
        --Passengers.NumPassengers;
    }
};
struct BuildingClass : TechnoClass {
    Slots<FootClass*> Occupants;
    int FiringOccupantIndex = 0;
    BuildingClass() { kind = AbstractType::Building; type.ID = "A87MMM"; UniqueID = 10; }
};
int TechnoClass::GetOccupantCount() { return static_cast<BuildingClass*>(this)->Occupants.Count; }
struct SlaveManagerClass {
    struct SlaveControl {
        FootClass* Slave;
        SlaveControlStatus State;
        struct {
            int StartTime = 0, TimeLeft = 0;
            void Start(int delay) { TimeLeft = delay; }
        } RespawnTimer;
    };
    int SlaveCount = 0;
    TechnoTypeClass basic{"A87MINER"};
    TechnoTypeClass* SlaveType = &basic;
    Slots<SlaveControl*> SlaveNodes;
    FootClass created;
    void CreateSlave(SlaveControl* node) { created.Type = SlaveType; node->Slave = &created; }
};
void DetachMember(FootClass*) {}
namespace TechnoExt {
    double GetCurrentFirepowerMultiplier(FootClass* p) { return p->FirepowerMultiplier; }
}
"""


CASES = r"""
void checkBuilding() {
    SlaveManagerClass manager;
    BuildingClass factory;
    factory.SlaveManager = &manager;
    MiningFactoryTick(&factory);
    CHECK(factory.FirepowerMultiplier == 0.01);

    FootClass yellow;
    TechnoTypeClass grade{"A87MINERY"};
    yellow.type.ID = "A87YELLOW";
    yellow.type.A87_MiningFactoryMinerType.value = &grade;
    yellow.UniqueID = 42;
    yellow.InLimbo = true;
    yellow.gun.Damage = 60;
    factory.Occupants.AddItem(&yellow);
    manager.SlaveNodes.reject = true;
    MiningFactoryTick(&factory);
    CHECK(allocated == 0 && manager.SlaveCount == 0 && manager.SlaveNodes.Count == 0);
    CHECK(factory.Occupants.Count == 1 && factory.Occupants[0] == &yellow);
    CHECK(yellow.UniqueID == 42 && yellow.IsAlive && factory.FirepowerMultiplier == 2.0);

    // Retrying must remove the card's firepower in this very tick.
    manager.SlaveNodes.reject = false;
    MiningFactoryTick(&factory);
    CHECK(allocated == 1 && manager.SlaveCount == 1 && manager.SlaveNodes.Count == 1);
    CHECK(factory.Occupants.Count == 0 && !yellow.IsAlive && factory.FirepowerMultiplier == 0.01);
    CHECK(manager.SlaveNodes[0]->Slave == &manager.created);
    CHECK(manager.created.Type == &grade && manager.SlaveType == &manager.basic);
    CHECK(manager.SlaveNodes[0]->RespawnTimer.StartTime == -1);
    GameDelete(manager.SlaveNodes[0]);
}

void checkFullRoster() {
    SlaveManagerClass manager;
    manager.SlaveCount = manager.SlaveNodes.Count = 20;
    BuildingClass factory;
    factory.SlaveManager = &manager;
    FootClass recruit;
    recruit.FirepowerMultiplier = 1.5;
    factory.Occupants.AddItem(&recruit);
    MiningFactoryTick(&factory);
    CHECK(manager.SlaveCount == 20 && recruit.IsAlive && factory.FirepowerMultiplier == 1.5);
    factory.Occupants.RemoveItem(0);
    MiningFactoryTick(&factory);
    CHECK(factory.FirepowerMultiplier == 0.01);
}

void checkTruck() {
    SlaveManagerClass manager;
    manager.SlaveCount = manager.SlaveNodes.Count = 1;
    FootClass truck, recruit;
    truck.kind = AbstractType::Unit;
    truck.UniqueID = 20;
    truck.type.ID = "A87MM";
    truck.SlaveManager = &manager;
    recruit.UniqueID = 81;
    recruit.InLimbo = true;
    recruit.type.A87_MiningFactoryMinerType.value = &manager.basic;
    truck.Passengers = {&recruit, 1};
    manager.SlaveNodes.reject = true;
    MiningFactoryTick(&truck);
    CHECK(allocated == 0 && manager.SlaveCount == 1 && manager.SlaveNodes.Count == 1);
    CHECK(truck.Passengers.NumPassengers == 1 && truck.Passengers.first == &recruit);
    CHECK(recruit.IsAlive && recruit.UniqueID == 81);
    manager.SlaveNodes.reject = false;
    MiningFactoryTick(&truck);
    CHECK(allocated == 1 && manager.SlaveCount == 2 && manager.SlaveNodes.Count == 2);
    CHECK(!recruit.IsAlive && !truck.Passengers.first && truck.Passengers.NumPassengers == 0);
    CHECK(manager.SlaveNodes[1]->RespawnTimer.TimeLeft == 500);
    GameDelete(manager.SlaveNodes[1]);
}
}

int main() try {
    A87::checkBuilding();
    A87::checkFullRoster();
    A87::checkTruck();
    CHECK(A87::allocated == 0);
} catch (const char* error) { std::fprintf(stderr, "%s\n", error); return 1; }
"""


@unittest.skipUnless(COMPILER, "mining tick simulation requires g++ with C++17 support")
class MiningRuntimeTest(unittest.TestCase):
    def test_registration_retry_and_garrison_firepower(self):
        with tempfile.TemporaryDirectory(prefix="a87-mining-") as tmp:
            exe = Path(tmp) / "mining.exe"
            subprocess.run([COMPILER, "-std=c++17", "-I", str(EXT), str(EXT / "A87Mining.cpp"),
                            "-x", "c++", "-", "-o", str(exe)], input=ENGINE + mining_functions() + CASES,
                           text=True, encoding="utf-8", check=True, cwd=tmp)
            result = subprocess.run([str(exe)], text=True, capture_output=True, cwd=tmp)
            self.assertEqual(result.returncode, 0, result.stderr)
            # Failed registrations must not emit a successful conversion audit.
            self.assertEqual(result.stdout.count("[A87] mining convert "), 2)
            self.assertIn("entrant=42(A87YELLOW) factory=10 via=occupants miners=0/20", result.stdout)
            self.assertIn("entrant=81(A87N) factory=20 via=cargo miners=1/20", result.stdout)


if __name__ == "__main__":
    unittest.main()
