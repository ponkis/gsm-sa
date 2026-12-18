"""Poor man's sampling profiler for gta_sa.exe (32-bit, runs from 64-bit Python, no dependencies).

While you play, it briefly suspends the game's threads ~250 times a second, reads where each
one is executing (EIP), and maps that to the loaded module (gta_sa.exe, an .asi/.cleo mod,
d3d9, the NVIDIA driver, ...). When a thread is inside Windows/driver code, the stack is
scanned for the first game/mod return address to show *which mod called it*.

    python -I tools\\profile_game.py --seconds 40 [--wait]   (--wait: wait for the game to start)

Prints per-thread CPU use, the modules the main thread spends its time in, and the hottest
gta_sa.exe addresses (look them up in gta-reversed, e.g. 0x53C200 = CGame::Process).
"""
from __future__ import annotations

import argparse
import ctypes
import time
from collections import Counter, defaultdict
from ctypes import wintypes as wt

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")

TH32CS_SNAPPROCESS, TH32CS_SNAPTHREAD = 0x2, 0x4
PROCESS_ALL = 0x0400 | 0x0010  # QUERY_INFORMATION | VM_READ
THREAD_ACCESS = 0x0002 | 0x0008 | 0x0040 | 0x0800  # SUSPEND_RESUME | GET_CONTEXT | QUERY_INFORMATION | QUERY_LIMITED
WOW64_CONTEXT_CONTROL = 0x00010001
LIST_MODULES_32BIT = 0x01


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", wt.WCHAR * 260)]


class THREADENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ThreadID", wt.DWORD),
                ("th32OwnerProcessID", wt.DWORD), ("tpBasePri", ctypes.c_long), ("tpDeltaPri", ctypes.c_long),
                ("dwFlags", wt.DWORD)]


class WOW64_CONTEXT(ctypes.Structure):
    _fields_ = [("ContextFlags", wt.DWORD), ("_pad", ctypes.c_byte * (0xB8 - 4)), ("Eip", wt.DWORD),
                ("SegCs", wt.DWORD), ("EFlags", wt.DWORD), ("Esp", wt.DWORD), ("_rest", ctypes.c_byte * 600)]


class MODULEINFO(ctypes.Structure):
    _fields_ = [("lpBaseOfDll", ctypes.c_void_p), ("SizeOfImage", wt.DWORD), ("EntryPoint", ctypes.c_void_p)]


k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.OpenProcess.restype = wt.HANDLE
k32.OpenThread.restype = wt.HANDLE
k32.Wow64GetThreadContext.argtypes = [wt.HANDLE, ctypes.POINTER(WOW64_CONTEXT)]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                  ctypes.POINTER(ctypes.c_size_t)]
k32.GetThreadTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
k32.SuspendThread.argtypes = k32.ResumeThread.argtypes = [wt.HANDLE]
k32.SuspendThread.restype = k32.ResumeThread.restype = wt.DWORD


def find_pid(name: str) -> int | None:
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    e = PROCESSENTRY32W(dwSize=ctypes.sizeof(PROCESSENTRY32W))
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    try:
        while ok:
            if e.szExeFile.lower() == name:
                return e.th32ProcessID
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return None


def thread_ids(pid: int) -> list[int]:
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    e = THREADENTRY32(dwSize=ctypes.sizeof(THREADENTRY32))
    out, ok = [], k32.Thread32First(snap, ctypes.byref(e))
    while ok:
        if e.th32OwnerProcessID == pid:
            out.append(e.th32ThreadID)
        ok = k32.Thread32Next(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return out


def modules(hproc) -> list[tuple[int, int, str]]:
    arr = (ctypes.c_void_p * 2048)()
    need = wt.DWORD()
    psapi.EnumProcessModulesEx(hproc, arr, ctypes.sizeof(arr), ctypes.byref(need), LIST_MODULES_32BIT)
    mods = []
    for i in range(need.value // ctypes.sizeof(ctypes.c_void_p)):
        mi = MODULEINFO()
        psapi.GetModuleInformation(hproc, ctypes.c_void_p(arr[i]), ctypes.byref(mi), ctypes.sizeof(mi))
        name = ctypes.create_unicode_buffer(260)
        psapi.GetModuleBaseNameW(hproc, ctypes.c_void_p(arr[i]), name, 260)
        mods.append((mi.lpBaseOfDll or 0, mi.SizeOfImage, name.value))
    return sorted(mods)


SYSTEM = {"ntdll.dll", "kernel32.dll", "kernelbase.dll", "wow64.dll", "wow64cpu.dll", "win32u.dll", "user32.dll",
          "gdi32.dll", "gdi32full.dll", "msvcrt.dll", "ucrtbase.dll", "d3d9.dll", "dxgi.dll", "combase.dll",
          "dsound.dll", "winmm.dll", "ws2_32.dll", "advapi32.dll", "rpcrt4.dll", "sechost.dll", "msvcp_win.dll"}


def thread_cpu(h) -> float:
    c, e, k, u = (wt.FILETIME() for _ in range(4))
    k32.GetThreadTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u))
    f = lambda t: (t.dwHighDateTime << 32 | t.dwLowDateTime) / 1e7
    return f(k) + f(u)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=40)
    ap.add_argument("--hz", type=float, default=250)
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--process", default="gta_sa.exe")
    ap.add_argument("--pid", type=int)
    args = ap.parse_args()

    pid = args.pid or find_pid(args.process.lower())
    while pid is None and args.wait:
        time.sleep(1)
        pid = find_pid(args.process.lower())
    if pid is None:
        print(f"{args.process} is not running")
        return 1
    hproc = k32.OpenProcess(PROCESS_ALL, False, pid)
    mods = modules(hproc)
    bases = [m[0] for m in mods]
    mods_main = args.process.lower()

    def mod_of(addr: int) -> str:
        import bisect
        i = bisect.bisect_right(bases, addr) - 1
        if i >= 0 and addr < mods[i][0] + mods[i][1]:
            return mods[i][2]
        return "?"

    def caller_mod(hproc, esp: int) -> str:
        buf = (wt.DWORD * 256)()
        got = ctypes.c_size_t()
        if not k32.ReadProcessMemory(hproc, ctypes.c_void_p(esp), buf, ctypes.sizeof(buf), ctypes.byref(got)):
            return "?"
        for v in buf[: got.value // 4]:
            m = mod_of(v)
            if m != "?" and m.lower() not in SYSTEM and not m.lower().startswith(("nvd3d", "nvldum", "nvgpu", "nvwgf")):
                return m
        return "?"

    threads = {}
    for tid in thread_ids(pid):
        h = k32.OpenThread(THREAD_ACCESS, False, tid)
        if h:
            threads[tid] = h
    cpu0 = {tid: thread_cpu(h) for tid, h in threads.items()}
    t0 = time.perf_counter()
    time.sleep(1.0)
    busy = {tid: thread_cpu(h) - cpu0[tid] for tid, h in threads.items()}
    hot = sorted(busy, key=busy.get, reverse=True)[:4]  # profile the 4 busiest threads
    main_tid = hot[0]
    print(f"{args.process} pid {pid}, {len(threads)} threads, {len(mods)} modules; sampling {args.seconds:.0f} s "
          f"at {args.hz:.0f} Hz on threads {hot}")

    samples = {tid: Counter() for tid in hot}
    callers = {tid: Counter() for tid in hot}
    hot_eip = Counter()
    ctx = WOW64_CONTEXT()
    period = 1.0 / args.hz
    cpu_start = {tid: thread_cpu(threads[tid]) for tid in threads}
    wall_start = time.perf_counter()
    end = wall_start + args.seconds
    n = 0
    while time.perf_counter() < end:
        for tid in hot:
            h = threads[tid]
            if k32.SuspendThread(h) == 0xFFFFFFFF:
                continue
            try:
                ctx.ContextFlags = WOW64_CONTEXT_CONTROL
                if k32.Wow64GetThreadContext(h, ctypes.byref(ctx)):
                    m = mod_of(ctx.Eip)
                    samples[tid][m] += 1
                    if m.lower() in SYSTEM or m == "?" or m.lower().startswith("nv"):
                        callers[tid][f"{m} <- {caller_mod(hproc, ctx.Esp)}"] += 1
                    if tid == main_tid and m.lower() == mods_main:
                        hot_eip[ctx.Eip & ~0xFF] += 1
            finally:
                k32.ResumeThread(h)
        n += 1
        time.sleep(period)
    wall = time.perf_counter() - wall_start

    print(f"\n{n} sample rounds in {wall:.1f} s\n\nThread CPU use (100% = one full core):")
    for tid, h in sorted(threads.items(), key=lambda kv: -(thread_cpu(kv[1]) - cpu_start[kv[0]])):
        pct = (thread_cpu(h) - cpu_start[tid]) / wall * 100
        if pct >= 1:
            print(f"  thread {tid:6d}: {pct:5.1f}%{'   <- main (busiest)' if tid == main_tid else ''}")
    for tid in hot:
        tot = sum(samples[tid].values()) or 1
        print(f"\nThread {tid}: where it runs")
        for m, c in samples[tid].most_common(12):
            print(f"  {c / tot * 100:5.1f}%  {m}")
        if callers[tid]:
            print("  inside system/driver code, called from:")
            for m, c in callers[tid].most_common(8):
                print(f"    {c / tot * 100:5.1f}%  {m}")
    tot = sum(hot_eip.values()) or 1
    print("\nMain thread, hottest gta_sa.exe areas (256-byte buckets):")
    for a, c in hot_eip.most_common(15):
        print(f"  {c / tot * 100:5.1f}%  0x{a:08X}")
    for h in threads.values():
        k32.CloseHandle(h)
    k32.CloseHandle(hproc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
