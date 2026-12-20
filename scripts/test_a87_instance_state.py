"""Run offline with Python, Git and g++ (C++20).

Exercise the actual A87 block tails, Phobos byte stream and vector serializer.
The old block prefix, engine types and pointer remapping are stand-ins. This
checks load/save behavior, not binary compatibility with a 32-bit game save.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PHOBOS = ROOT / "third_party/Phobos"


def replay(work: Path):
    # Use clean upstream files even when build_phobos has populated the submodule.
    files = ["src/Utilities/Stream.h", *(
        f"src/Ext/{owner}/Body.{suffix}"
        for owner in ("Techno", "House") for suffix in ("cpp", "h")
    )]
    for name in files:
        target = work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(subprocess.check_output(["git", "show", f"HEAD:{name}"], cwd=PHOBOS))
    for patch in sorted((ROOT / "patches").glob("*.patch")):
        data = patch.read_bytes()
        if any(f"+++ b/{name}".encode() in data for name in files):
            subprocess.run(["git", "apply", "--whitespace=nowarn",
                            *(f"--include={name}" for name in files), str(patch)], cwd=work, check=True)


def block(path: Path, signature: str) -> str:
    # Match only the closing brace aligned with the declaration.
    match = re.search(r"^([ \t]*)" + re.escape(signature) + r".*?^\1};?",
                      path.read_text(encoding="utf-8-sig"), re.M | re.S)
    if not match:
        raise AssertionError(f"cannot extract {signature} from {path}")
    return match[0]


def source(work: Path) -> str:
    utilities = PHOBOS / "src/Utilities"
    stream = utilities / "Stream.cpp"
    cpp = ENGINE
    for signature in ("PhobosByteStream::PhobosByteStream(", "bool PhobosByteStream::Read(",
                      "void PhobosByteStream::Write("):
        cpp += block(stream, signature) + "\n"
    # Keep upstream primitive and vector handling. Omit the MSVC-only explicit
    # namespace qualification on the partial specialization inside Savegame.
    cpp += "namespace Savegame {\n"
    for signature in ("bool PhobosStreamObject<T>::ReadFromStream(",
                      "bool PhobosStreamObject<T>::WriteToStream(",
                      "struct Savegame::PhobosStreamObject<std::vector<T>>"):
        body = block(utilities / "SavegameDef.h", signature)
        cpp += "template<typename T>\n" + body.replace("struct Savegame::", "struct ") + "\n"
    cpp += "}\nnamespace A87 {\n" + block(ROOT / "ext/a87/A87Ext.h", "struct InstanceState") + "\n}\n"
    for owner, field in (("Techno", "A87_State"), ("House", "A87_SpyUnlocks")):
        body = work / "src/Ext" / owner
        header = (body / "Body.h").read_text(encoding="utf-8-sig")
        declaration, = (line for line in header.splitlines() if field in line)
        cpp += f"""
        struct {owner}Ext {{
            struct ExtData : Extension<{owner}Class> {{
                {declaration}
                void LoadFromStream(PhobosStreamReader&);
                void SaveToStream(PhobosStreamWriter&);
            }};
        }};
        """
        for method in ("LoadFromStream", "SaveToStream"):
            cpp += block(body / "Body.cpp", f"void {owner}Ext::ExtData::{method}(") + "\n"
    return cpp + CASES


ENGINE = r"""
#include "src/Utilities/Stream.h"
#include <cstdio>
#include <cstring>
#include <tuple>
#define CHECK(test) do { if (!(test)) throw #test; } while (false)
PhobosByteStream::~PhobosByteStream() = default;
struct CellStruct { short X, Y; bool operator==(const CellStruct&) const = default; };
struct TechnoClass {};
struct HouseClass {};
struct TechnoTypeClass {};
TechnoTypeClass saved[3], restored[3];
struct Swizzle {
    template<typename T> Swizzle(T&) {}
    Swizzle(TechnoTypeClass*& ptr) {
        for (int i = 0; i < 3; ++i)
            if (ptr == &saved[i]) { ptr = &restored[i]; return; }
    }
};
namespace Savegame {
    template<class T> struct PhobosStreamObject {
        bool ReadFromStream(PhobosStreamReader&, T&, bool) const;
        bool WriteToStream(PhobosStreamWriter&, const T&) const;
    };
    template<class T> bool ReadPhobosStream(PhobosStreamReader& s, T& t, bool remap) {
        return PhobosStreamObject<T>{}.ReadFromStream(s, t, remap);
    }
    template<class T> bool WritePhobosStream(PhobosStreamWriter& s, const T& t) {
        return PhobosStreamObject<T>{}.WriteToStream(s, t);
    }
}
template<class Owner> struct Extension {
    int base = 0, previous = 0;
    void LoadFromStream(PhobosStreamReader& s) { s.Process(base); }
    void SaveToStream(PhobosStreamWriter& s) { s.Process(base); }
    template<class Stream> void Serialize(Stream& s) { s.Process(previous); }
};
"""


CASES = r"""
struct Block : PhobosByteStream {
    void resize(size_t n) { Data.resize(n); }
};
Block save(auto& object) {
    Block b;
    PhobosStreamWriter writer(b);
    object.base = 41;
    object.previous = 52;
    object.SaveToStream(writer);
    CHECK(writer.Success());
    return b;
}
bool load(auto& object, Block b) {
    PhobosStreamReader reader(b);
    object.base = object.previous = 0;
    object.LoadFromStream(reader);
    if (!reader.ExpectEndOfBlock()) return false;
    CHECK(object.base == 41 && object.previous == 52);
    return true;
}
void checkBoundaries(auto& object, const Block& full) {
    Block legacy;
    legacy.Save(41);
    legacy.Save(52);
    CHECK(full.Size() > legacy.Size());
    // Only cutting precisely at the legacy boundary is indistinguishable from
    // an old block. Partial prefixes, partial tails and trailing bytes fail.
    for (size_t n = 0; n <= full.Size() + 1; ++n) {
        if (n == legacy.Size() || n == full.Size()) continue;
        Block partial = full;
        partial.resize(n);
        auto scratch = object;
        CHECK(!load(scratch, partial));
    }
    CHECK(load(object, legacy));
}
auto fields(const A87::InstanceState& state) {
    const auto& [shots, share, heal, hostility, resonance, lure, fired, due, done, ticks, cells] = state;
    return std::tie(shots, share, heal, hostility, resonance, lure, fired, due, done, ticks, cells);
}
void techno() {
    using State = A87::InstanceState;
    const State early{1,2,3,4,5,6,false,75,false,7,{{1,2},{3,4},{5,6},{7,8},{9,10}}};
    const State late{11,12,13,14,15,16,true,175,true,17,{{42,23}}};
    TechnoExt::ExtData unit, other;
    unit.A87_State = early;
    auto before = save(unit);
    unit.A87_State = late;
    auto after = save(unit);
    CHECK(load(other, after));
    CHECK(load(unit, before) && fields(unit.A87_State) == fields(early));
    CHECK(fields(other.A87_State) == fields(late));
    CHECK(load(unit, after) && fields(unit.A87_State) == fields(late));
    checkBoundaries(unit, after);
    CHECK(fields(unit.A87_State) == fields(State{}) && unit.A87_State.AdminDue == -1);
    CHECK(fields(other.A87_State) == fields(late));
}
void house() {
    HouseExt::ExtData player, rival;
    auto before = save(player);
    player.A87_SpyUnlocks = {&saved[0], &saved[2]};
    auto after = save(player);
    rival.A87_SpyUnlocks = {&saved[1]};
    CHECK(load(rival, save(rival)));
    CHECK(load(player, before) && player.A87_SpyUnlocks.empty());
    CHECK(load(player, after));
    using Unlocks = std::vector<TechnoTypeClass*>;
    CHECK(player.A87_SpyUnlocks == Unlocks({&restored[0], &restored[2]}));
    checkBoundaries(player, after);
    CHECK(player.A87_SpyUnlocks.empty());
    CHECK(rival.A87_SpyUnlocks == Unlocks({&restored[1]}));
}
int main(int argc, char** argv) try {
    CHECK(argc == 2);
    if (std::strcmp(argv[1], "techno") == 0) techno();
    else { CHECK(std::strcmp(argv[1], "house") == 0); house(); }
} catch (const char* error) { std::fprintf(stderr, "%s\n", error); return 1; }
"""


@unittest.skipUnless(shutil.which("g++"), "g++ with C++20 support is required")
class InstanceStateTest(unittest.TestCase):
    def test_load_save(self):
        with tempfile.TemporaryDirectory(prefix="a87-state-") as tmp:
            work = Path(tmp)
            replay(work)
            exe = work / "state.exe"
            subprocess.run(["g++", "-std=c++20", "-x", "c++", "-", "-o", str(exe)],
                           input=source(work), text=True, check=True, cwd=work)
            for kind in ("techno", "house"):
                with self.subTest(kind=kind):
                    result = subprocess.run([str(exe), kind], text=True, capture_output=True, cwd=work)
                    self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
