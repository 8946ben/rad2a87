"""Run the existing Phobos solution with a case-normalized Windows environment.

Codex's host environment can expose both Path and PATH to .NET Framework. MSBuild's
ToolTask then rejects the duplicate key before starting cl.exe. This helper keeps
all values but emits exactly one Path entry.
"""
import os
import subprocess
import sys

msbuild = r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\MSBuild.exe"
env = {k: v for k, v in os.environ.items() if k.lower() != "path"}
path_value = next((v for k, v in os.environ.items() if k.lower() == "path"), "")
env["Path"] = path_value
args = [
    msbuild,
    "/m",
    "/nologo",
    "/p:Configuration=DevBuild",
    "/p:GitCommit=A87-EXT-0.8.2",
    "/p:GitBranch=codex-stagef",
    r"third_party\Phobos\Phobos.sln",
]
sys.exit(subprocess.call(args, env=env))
