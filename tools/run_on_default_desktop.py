#!/usr/bin/env python3
r"""Run a command on the interactive WinSta0\Default desktop and wait for it."""

from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
from ctypes import wintypes


CREATE_NO_WINDOW = 0x08000000
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
INFINITE = 0xFFFFFFFF
# ProcThreadAttributeValue(ProcThreadAttributeMitigationPolicy, FALSE, TRUE, FALSE)
PROC_THREAD_ATTRIBUTE_MITIGATION_POLICY = 0x00020007
# The Codex host can opt into mandatory ASLR and child processes inherit it. RA2/YR
# and Syringe are fixed-base x86 images with relocations stripped, so that inherited
# policy makes CreateProcess fail with ERROR_ILLEGAL_DLL_RELOCATION (623). Windows
# explicitly supports turning only this policy off for one child process.
PROCESS_CREATION_MITIGATION_POLICY_FORCE_RELOCATE_IMAGES_ALWAYS_OFF = 0x00000200


class STARTUPINFO(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


class STARTUPINFOEX(ctypes.Structure):
    _fields_ = [
        ("StartupInfo", STARTUPINFO),
        ("lpAttributeList", ctypes.c_void_p),
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cwd", default=os.getcwd())
    parser.add_argument(
        "--legacy-fixed-base",
        action="store_true",
        help="disable inherited mandatory ASLR for this fixed-base legacy child",
    )
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.command:
        parser.error("a command is required")

    executable = os.path.abspath(args.command[0])
    command_line = ctypes.create_unicode_buffer(subprocess.list2cmdline(args.command))
    startup = STARTUPINFOEX()
    startup.StartupInfo.cb = ctypes.sizeof(startup) if args.legacy_fixed_base else ctypes.sizeof(STARTUPINFO)
    startup.StartupInfo.lpDesktop = "WinSta0\\Default"
    process = PROCESS_INFORMATION()

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(STARTUPINFO),
        ctypes.POINTER(PROCESS_INFORMATION),
    ]
    kernel32.CreateProcessW.restype = wintypes.BOOL
    kernel32.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
    kernel32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
    kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    kernel32.DeleteProcThreadAttributeList.restype = None
    attribute_buffer = None
    flags = CREATE_NO_WINDOW
    if args.legacy_fixed_base:
        size = ctypes.c_size_t()
        kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        attribute_buffer = ctypes.create_string_buffer(size.value)
        startup.lpAttributeList = ctypes.cast(attribute_buffer, ctypes.c_void_p)
        if not kernel32.InitializeProcThreadAttributeList(
            startup.lpAttributeList, 1, 0, ctypes.byref(size)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        policy = ctypes.c_ulonglong(
            PROCESS_CREATION_MITIGATION_POLICY_FORCE_RELOCATE_IMAGES_ALWAYS_OFF
        )
        if not kernel32.UpdateProcThreadAttribute(
            startup.lpAttributeList,
            0,
            PROC_THREAD_ATTRIBUTE_MITIGATION_POLICY,
            ctypes.byref(policy),
            ctypes.sizeof(policy),
            None,
            None,
        ):
            kernel32.DeleteProcThreadAttributeList(startup.lpAttributeList)
            raise ctypes.WinError(ctypes.get_last_error())
        flags |= EXTENDED_STARTUPINFO_PRESENT

    try:
        if not kernel32.CreateProcessW(
            executable,
            command_line,
            None,
            None,
            False,
            flags,
            None,
            os.path.abspath(args.cwd),
            ctypes.byref(startup.StartupInfo),
            ctypes.byref(process),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        if startup.lpAttributeList:
            kernel32.DeleteProcThreadAttributeList(startup.lpAttributeList)

    print(f"DEFAULT_DESKTOP_PID {process.dwProcessId}", flush=True)
    kernel32.CloseHandle(process.hThread)
    kernel32.WaitForSingleObject(process.hProcess, INFINITE)
    exit_code = wintypes.DWORD()
    if not kernel32.GetExitCodeProcess(process.hProcess, ctypes.byref(exit_code)):
        raise ctypes.WinError(ctypes.get_last_error())
    kernel32.CloseHandle(process.hProcess)
    print(f"DEFAULT_DESKTOP_EXIT {exit_code.value}", flush=True)
    return int(exit_code.value)


if __name__ == "__main__":
    sys.exit(main())
