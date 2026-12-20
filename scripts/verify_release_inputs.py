# -*- coding: utf-8 -*-
"""Verify that every input of the A87 release build is tracked and reproducible.

Checks (docs/41 stage 0, item 5):
  1. every compilable source under ext/a87 is tracked by Git;
  2. every patch under patches/ is tracked by Git;
  3. regenerating mod/rulesmd.ini leaves no diff against the working tree;
  4. the DevBuild and Release DLLs exist with the expected sizes and version
     string, and both export the A87 extension tag;
  5. rad2/Phobos.dll is byte-identical to DevBuild;
  6. optional release mode rejects dirty tracked build inputs.

Usage:
  python scripts/verify_release_inputs.py [--dll-size N] [--release-dll-size N]
      [--dll-version A87-EXT-0.8.57] [--require-clean-build-inputs]
"""
import argparse
import hashlib
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args):
    return subprocess.run(('git',) + args, cwd=ROOT, capture_output=True, text=True)


def fail(messages, message):
    messages.append(message)
    print('FAIL: ' + message)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dll-size', type=int, default=1225728)
    parser.add_argument('--release-dll-size', type=int, default=1140224)
    parser.add_argument('--dll-version', default='A87-EXT-0.8.57')
    parser.add_argument('--require-clean-build-inputs', action='store_true')
    args = parser.parse_args()

    messages = []

    # 1. ext/a87 compilable sources must all be tracked.
    a87_dir = os.path.join(ROOT, 'ext', 'a87')
    on_disk = sorted(name for name in os.listdir(a87_dir)
                     if name.lower().endswith(('.cpp', '.h')))
    tracked = set()
    tracked_run = git('ls-files', 'ext/a87')
    if tracked_run.returncode != 0:
        fail(messages, 'git ls-files ext/a87 failed: ' + tracked_run.stderr.strip())
    else:
        tracked = {line.split('/')[-1] for line in tracked_run.stdout.splitlines() if line}
    for name in on_disk:
        if name not in tracked:
            fail(messages, 'ext/a87/%s is not tracked by Git' % name)
    if not any('not tracked' in m for m in messages):
        print('PASS: all %d ext/a87 sources tracked' % len(on_disk))

    # 2. patches must all be tracked.
    patches_dir = os.path.join(ROOT, 'patches')
    patches_on_disk = sorted(name for name in os.listdir(patches_dir)
                             if name.lower().endswith('.patch'))
    patches_tracked_run = git('ls-files', 'patches')
    patches_tracked = {line.split('/')[-1] for line in patches_tracked_run.stdout.splitlines() if line}
    for name in patches_on_disk:
        if name not in patches_tracked:
            fail(messages, 'patches/%s is not tracked by Git' % name)
    if not any('patches/' in m for m in messages):
        print('PASS: all %d patches tracked' % len(patches_on_disk))

    # 3. regenerating the faction rules must leave the working tree unchanged.
    before = hashlib.sha256(open(os.path.join(ROOT, 'mod', 'rulesmd.ini'), 'rb').read()).hexdigest()
    regen = subprocess.run((sys.executable, os.path.join(ROOT, 'scripts', 'build_a87_faction.py')),
                           cwd=ROOT, capture_output=True, text=True)
    if regen.returncode != 0:
        fail(messages, 'build_a87_faction.py failed: ' + regen.stderr.strip()[:400])
    after = hashlib.sha256(open(os.path.join(ROOT, 'mod', 'rulesmd.ini'), 'rb').read()).hexdigest()
    if before != after:
        fail(messages, 'mod/rulesmd.ini changed on regeneration (generator is drifting)')
    else:
        print('PASS: mod/rulesmd.ini regeneration is idempotent (%s...)' % before[:12])

    # 4. DevBuild DLL checks.
    dev_dll = os.path.join(ROOT, 'third_party', 'Phobos', 'DevBuild', 'Phobos.dll')
    if not os.path.isfile(dev_dll):
        fail(messages, 'DevBuild DLL missing: %s' % dev_dll)
    else:
        blob = open(dev_dll, 'rb').read()
        if len(blob) != args.dll_size:
            fail(messages, 'DevBuild DLL size %d != expected %d' % (len(blob), args.dll_size))
        else:
            print('PASS: DevBuild DLL size %d' % len(blob))
        if args.dll_version.encode() not in blob:
            fail(messages, 'DevBuild DLL does not contain version string %s' % args.dll_version)
        else:
            print('PASS: DevBuild DLL carries %s' % args.dll_version)
        if b'_A87_ExtensionTag' not in blob:
            fail(messages, 'DevBuild DLL does not contain the _A87_ExtensionTag export name')
        else:
            print('PASS: DevBuild DLL contains _A87_ExtensionTag')
        dev_sha = hashlib.sha256(blob).hexdigest()

        game_dll = os.path.join(ROOT, 'rad2', 'Phobos.dll')
        if not os.path.isfile(game_dll):
            print('SKIP: no rad2/Phobos.dll (clean clone without a game deployment)')
        else:
            game_blob = open(game_dll, 'rb').read()
            if hashlib.sha256(game_blob).hexdigest() != dev_sha:
                fail(messages, 'rad2/Phobos.dll differs from DevBuild (stale or downgraded?)')
            else:
                print('PASS: rad2/Phobos.dll matches DevBuild (%s...)' % dev_sha[:12])

    # 5. Release DLL checks. A release gate is incomplete if it only proves that
    # the diagnostic DevBuild exists: Release has different preprocessor paths.
    release_dll = os.path.join(ROOT, 'third_party', 'Phobos', 'Release', 'Phobos.dll')
    if not os.path.isfile(release_dll):
        fail(messages, 'Release DLL missing: %s' % release_dll)
    else:
        blob = open(release_dll, 'rb').read()
        if len(blob) != args.release_dll_size:
            fail(messages, 'Release DLL size %d != expected %d' %
                 (len(blob), args.release_dll_size))
        else:
            print('PASS: Release DLL size %d' % len(blob))
        if args.dll_version.encode() not in blob:
            fail(messages, 'Release DLL does not contain version string %s' %
                 args.dll_version)
        else:
            print('PASS: Release DLL carries %s' % args.dll_version)
        if b'_A87_ExtensionTag' not in blob:
            fail(messages, 'Release DLL does not contain the _A87_ExtensionTag export name')
        else:
            print('PASS: Release DLL contains _A87_ExtensionTag')
        dev_only_tokens = (b'inputdiag', b'A87.Debug', b'stagef harness armed',
                           b'Fc06Harness', b'swap layers', b'stagef terrain-probe',
                           b'stagef terrain-bridge', b'stagef bridge-sweep',
                           b'stagef disarm-probe', b'stagef bomb-list',
                           # 0.8.36/0.8.37 probes: the statue attribution pair, the
                           # build-tray reader and the admin-filter harness.
                           b'statuefire', b'statuedamage', b'sidebarprobe',
                           b'adminfilter', b'mcfilter',
                           # 0.8.38: the hostility pulse's own audit lines and the
                           # harness that injects its precondition. The pulse ships; the
                           # logging and the forced lock do not.
                           b'neutralhostility', b'hostility step=', b'HostilityHarness',
                           # 0.8.39: the admin's on-placement sweep logs.
                           b'adminconvert',
                           # 0.8.40: the per-phase buildability table the lost-slot case
                           # reads, and the INI key that arms it.
                           b'buildability', b'BuildabilityTrack',
                           # 0.8.41: the house's superweapon list and power budget.
                           b'stagef superweapon', b'SuperWeaponTrack',
                           # 0.8.42: the role-list reading, which is how the crash fixture
                           # measures the data the AI base plan dereferences.
                           b'stagef rolelist',
                           # 0.8.51: the pulse that pins the engine's Short Game option on.
                           b'shortgame forced',
                           # 0.8.52: the sniper's hit-conversion audit line (its shape
                           # changed with the promotion rework).
                           b'convertonfire',
                           # 0.8.53: the graded-miner payout line and the garrison-sum line.
                           b'mining grade', b'garrisonfire',
                           # 0.8.53 follow-up: the click-path enter-legality probe, which is
                           # a harness read and must not exist in Release at all.
                           b'enterprobe',
                           # 0.8.55: clone placement and sniper regression diagnostics.
                           b'studio test', b'studio reward', b'cloneplaced', b'snipe watch', b'snipe settled', b'snipe matrix')
        leaked = [token.decode() for token in dev_only_tokens if token in blob]
        if leaked:
            fail(messages, 'Release DLL contains DevBuild-only marker(s): ' +
                 ', '.join(leaked))
        else:
            print('PASS: Release DLL excludes DevBuild-only diagnostics')
        release_sha = hashlib.sha256(blob).hexdigest()
        print('PASS: Release DLL sha256 %s...' % release_sha[:12])

    # 6. For a release/archive run, tracked build inputs must match HEAD. This is
    # optional so developers can still use the structural gate before committing.
    if args.require_clean_build_inputs:
        build_inputs = (
            'ext/a87', 'patches', 'scripts/build_phobos.ps1',
            'scripts/build_a87_faction.py', 'mod/rulesmd.ini',
        )
        unstaged = git('diff', '--quiet', '--', *build_inputs)
        staged = git('diff', '--cached', '--quiet', '--', *build_inputs)
        if unstaged.returncode != 0 or staged.returncode != 0:
            fail(messages, 'tracked release build inputs differ from HEAD')
        else:
            print('PASS: tracked release build inputs match HEAD')

    if messages:
        print('\nFAIL: %d release-input problem(s)' % len(messages))
        return 1
    print('\nPASS: release inputs are tracked and reproducible')
    return 0


if __name__ == '__main__':
    sys.exit(main())
