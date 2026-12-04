# -*- coding: utf-8 -*-
"""处理 Windows 窗口定位、进程关系和单实例锁。

- 从本地端口反查是哪个进程连过来的（hook 里的 curl）
- 顺着父进程一路往上找，找到那个会话所在的终端 / VS Code / 桌面版窗口
- 把窗口叫到前台
- 单实例锁，免得开出两只

别的平台上这些函数什么都不做，返回空值。
"""

import ctypes
import sys
from ctypes import wintypes

IS_WIN = sys.platform.startswith("win")
_KEEP = []

if IS_WIN:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    iphlpapi = ctypes.WinDLL("iphlpapi")

    INVALID_HANDLE = ctypes.c_void_p(-1).value
    TH32CS_SNAPPROCESS = 0x2
    AF_INET = 2
    TCP_TABLE_OWNER_PID_ALL = 5
    ERROR_INSUFFICIENT_BUFFER = 122
    ERROR_ALREADY_EXISTS = 183

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    class MIB_TCPROW_OWNER_PID(ctypes.Structure):
        _fields_ = [
            ("dwState", wintypes.DWORD),
            ("dwLocalAddr", wintypes.DWORD),
            ("dwLocalPort", wintypes.DWORD),
            ("dwRemoteAddr", wintypes.DWORD),
            ("dwRemotePort", wintypes.DWORD),
            ("dwOwningPid", wintypes.DWORD),
        ]

    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    iphlpapi.GetExtendedTcpTable.restype = wintypes.DWORD
    iphlpapi.GetExtendedTcpTable.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL,
                                             wintypes.ULONG, ctypes.c_int, wintypes.ULONG]

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t]


def _swap16(port):
    return ((port & 0xFF) << 8) | ((port >> 8) & 0xFF)


def process_table():
    """{pid: (父进程 pid, exe 名)}"""
    if not IS_WIN:
        return {}
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE:
        return {}
    out = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            out[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return out


def pid_for_local_port(port, server_port=None):
    """哪个进程用本地端口 port 连着我们。找不到返回 None。"""
    if not IS_WIN or not port:
        return None
    try:
        size = wintypes.DWORD(0)
        iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), False, AF_INET, TCP_TABLE_OWNER_PID_ALL, 0)
        for _ in range(4):
            buf = ctypes.create_string_buffer(size.value + 8192)
            size = wintypes.DWORD(len(buf))
            ret = iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(size), False, AF_INET,
                                               TCP_TABLE_OWNER_PID_ALL, 0)
            if ret == 0:
                break
            if ret != ERROR_INSUFFICIENT_BUFFER:
                return None
        else:
            return None
        count = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0]
        rows = ctypes.cast(ctypes.addressof(buf) + 4, ctypes.POINTER(MIB_TCPROW_OWNER_PID))
        want = _swap16(port)
        remote = _swap16(server_port) if server_port else None
        for i in range(count):
            row = rows[i]
            if (row.dwLocalPort & 0xFFFF) != want:
                continue
            if remote is not None and (row.dwRemotePort & 0xFFFF) != remote:
                continue
            return int(row.dwOwningPid)
    except Exception:
        return None
    return None


def listening_ports_for_pid(pid, loopback_only=True):
    """查询指定进程正在监听的 TCP 端口（升序）。Windows 走原生 iphlpapi，其余走 psutil。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return []
    if pid <= 0:
        return []
    if IS_WIN:
        try:
            size = wintypes.DWORD(0)
            iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), False, AF_INET, TCP_TABLE_OWNER_PID_ALL, 0)
            for _ in range(4):
                buf = ctypes.create_string_buffer(size.value + 8192)
                size = wintypes.DWORD(len(buf))
                ret = iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(size), False, AF_INET,
                                                   TCP_TABLE_OWNER_PID_ALL, 0)
                if ret == 0:
                    break
                if ret != ERROR_INSUFFICIENT_BUFFER:
                    buf = None
                    break
            else:
                buf = None
            if buf is not None:
                count = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0]
                rows = ctypes.cast(ctypes.addressof(buf) + 4, ctypes.POINTER(MIB_TCPROW_OWNER_PID))
                ports = set()
                for i in range(count):
                    row = rows[i]
                    if int(row.dwOwningPid) != pid or int(row.dwState) != 2:  # 2 = MIB_TCP_STATE_LISTEN
                        continue
                    addr = int(row.dwLocalAddr) & 0xFFFFFFFF
                    if loopback_only and addr not in (0x0100007F, 0x00000000):  # 127.0.0.1 / 0.0.0.0
                        continue
                    port = _swap16(int(row.dwLocalPort) & 0xFFFF)
                    if 0 < port < 65536:
                        ports.add(port)
                if ports:
                    return sorted(ports)
        except Exception:
            pass
    try:
        import psutil
        proc = psutil.Process(pid)
        ports = set()
        for conn in proc.net_connections(kind="tcp"):
            if getattr(conn, "status", "") != "LISTEN":
                continue
            laddr = getattr(conn, "laddr", None)
            if not laddr:
                continue
            ip = getattr(laddr, "ip", "") or ""
            port = int(getattr(laddr, "port", 0) or 0)
            if loopback_only and ip not in ("127.0.0.1", "0.0.0.0", "::1", "::", ""):
                continue
            if 0 < port < 65536:
                ports.add(port)
        return sorted(ports)
    except Exception:
        return []


def ancestry(pid, table=None, limit=14):
    """[(pid, exe), ...]：从这个进程开始，一路往上到最老的祖先。"""
    if not pid:
        return []
    table = table if table is not None else process_table()
    chain, seen = [], set()
    while pid and pid in table and pid not in seen and len(chain) < limit:
        seen.add(pid)
        parent, exe = table[pid]
        chain.append((int(pid), exe))
        pid = parent
    return chain


def client_chain(client_port, server_port):
    """hook 请求是谁发来的：curl -> cmd -> claude -> 终端 / 桌面版 ……"""
    try:
        return [list(x) for x in ancestry(pid_for_local_port(client_port, server_port))]
    except Exception:
        return []


def top_windows():
    """[(hwnd, pid, 标题)]：所有看得见、有标题的顶层窗口。"""
    if not IS_WIN:
        return []
    out = []

    def cb(hwnd, _lparam):
        try:
            if user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):   # 4 = GW_OWNER
                n = user32.GetWindowTextLengthW(hwnd)
                if n > 0:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, buf, n + 1)
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    out.append((hwnd, int(pid.value), buf.value))
        except Exception:
            pass
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return out


def find_window(pids):
    """按顺序（离会话近的优先）找第一个有顶层窗口的进程。返回 (hwnd, 标题)。"""
    if not IS_WIN or not pids:
        return None, ""
    wins = top_windows()
    for pid in pids:
        for hwnd, wpid, title in wins:
            if wpid == pid:
                return hwnd, title
    return None, ""


def provider_window(provider):
    """Read-only lookup of a provider's main window, never a pet/overlay window."""
    if provider != 'codex' or not IS_WIN:
        return None, ''
    table = process_table()
    candidates = []
    for hwnd, pid, title in top_windows():
        exe = table.get(pid, (0, ''))[1].lower()
        if exe not in ('codex.exe', 'chatgpt.exe'):
            continue
        rect = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            width, height = rect.right - rect.left, rect.bottom - rect.top
            if width >= 500 and height >= 350:
                candidates.append((width * height, hwnd, title))
    if candidates:
        _, hwnd, title = max(candidates)
        return hwnd, title
    return None, ''


def session_window(chain):
    """给一条进程链，找出会话所在的窗口。跳过前两个（curl 和 cmd，早就退出了）。"""
    pids = [int(pid) for pid, _ in (chain or [])]
    return find_window(pids[2:] or pids)


def focus_window(hwnd):
    if not IS_WIN or not hwnd:
        return False
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        if user32.SetForegroundWindow(hwnd):
            return True
        # 被"前台锁"拦了：按一下 Alt 再试，这是 Windows 允许切前台的常用办法
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.BringWindowToTop(hwnd)
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception:
        return False


def wait_for_exit(pid, timeout_s=15.0):
    """等一个进程退出。重启的时候，新的一只要等旧的那只把锁和端口放掉。"""
    if not IS_WIN:
        import time
        time.sleep(1.5)
        return
    try:
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        handle = kernel32.OpenProcess(0x00100000, False, int(pid))      # SYNCHRONIZE
        if handle:
            kernel32.WaitForSingleObject(handle, int(timeout_s * 1000))
            kernel32.CloseHandle(handle)
    except Exception:
        pass


def single_instance(name="Local\\ClaudePet.SingleInstance"):
    """拿到锁返回 True；已经有一只在跑就返回 False。锁跟着进程走，退出自动释放。"""
    if not IS_WIN:
        return True
    try:
        handle = kernel32.CreateMutexW(None, False, name)
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            return False
        _KEEP.append(handle)
    except Exception:
        pass
    return True


def foreground_fullscreen():
    """前台窗口是不是全屏的（游戏、全屏视频、演示）。是就返回它占的矩形 (左, 上, 右, 下)，不是返回 None。

    桌面、任务栏、桌宠自己的窗口不算。只读，不碰别的窗口。
    """
    if not IS_WIN:
        return None
    try:
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return None
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) == kernel32.GetCurrentProcessId():
            return None
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        mon = user32.MonitorFromWindow(hwnd, 2)          # MONITOR_DEFAULTTONEAREST
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(mon, ctypes.byref(info)):
            return None
        m = info.rcMonitor
        if rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom:
            return (m.left, m.top, m.right, m.bottom)
    except Exception:
        return None
    return None


def apply_glass_effect(hwnd, mode="none", rect=None, radius=16):
    """在 Windows 10/11 上给透明窗口启用/关闭原生磨砂玻璃（Acrylic），并按圆角矩形裁切防止外框漏模糊。

    mode: "glass_dark" | "glass_light" | "none"（其它值一律关闭）
    rect: (x, y, w, h) 物理像素坐标，指定需要裁切的圆角区域；None 表示不设 region。
    非 Windows 平台静默返回 False。
    """
    if not IS_WIN or not hwnd:
        return False
    try:
        hwnd_val = int(hwnd)
        if hwnd_val <= 0:
            return False

        class ACCENT_POLICY(ctypes.Structure):
            _fields_ = [
                ("AccentState", ctypes.c_int),
                ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint),
                ("AnimationId", ctypes.c_int),
            ]

        class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
            _fields_ = [
                ("Attribute", ctypes.c_int),
                ("Data", ctypes.c_void_p),
                ("SizeOfData", ctypes.c_size_t),
            ]

        set_wca = getattr(user32, "SetWindowCompositionAttribute", None)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

        if mode in ("glass_dark", "glass_light"):
            # AABBGGRR 格式：轻透明染色随用户滑块联动，让底层桌面透出细腻真实磨砂感
            from .common import get_glass_opacity
            op = get_glass_opacity() / 100.0
            if mode == "glass_dark":
                ta = max(10, min(88, int(round(op * 58))))
                tint = (ta << 24) | 0x1C140E
            else:
                ta = max(14, min(110, int(round(op * 84))))
                tint = (ta << 24) | 0xFFF9F4
            dwm_round_ok = False
            try:
                dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
                pref = ctypes.c_int(2)  # DWMWCP_ROUND (Win11+: 8px DIP smooth hardware corner + native shadow)
                hr = dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd_val), 33, ctypes.byref(pref), ctypes.sizeof(pref))
                dwm_round_ok = (hr == 0)
                if dwm_round_ok:
                    # 去掉 Win11 DWM 自带的灰色 1px 外框，防止和 Qt 卡片高亮边叠成双边框
                    no_border = ctypes.c_uint(0xFFFFFFFE)  # DWMWA_COLOR_NONE
                    dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd_val), 34, ctypes.byref(no_border), ctypes.sizeof(no_border))
            except Exception:
                dwm_round_ok = False

            if dwm_round_ok:
                # Win11 由 DWM 硬件圆角裁切，清除旧 GDI region 避免锯齿和错位
                user32.SetWindowRgn(wintypes.HWND(hwnd_val), None, True)
            elif rect is not None:
                x, y, w, h = [int(v) for v in rect]
                r = max(2, int(radius) * 2)
                rgn = gdi32.CreateRoundRectRgn(x, y, x + w + 1, y + h + 1, r, r)
                if rgn:
                    user32.SetWindowRgn(wintypes.HWND(hwnd_val), rgn, True)

            if set_wca is not None:
                policy = ACCENT_POLICY(4, 2, tint, 0)  # ACCENT_ENABLE_ACRYLICBLURBEHIND
                data = WINDOWCOMPOSITIONATTRIBDATA(19, ctypes.addressof(policy), ctypes.sizeof(policy))
                set_wca(wintypes.HWND(hwnd_val), ctypes.byref(data))
                return True
        else:
            user32.SetWindowRgn(wintypes.HWND(hwnd_val), None, True)
            try:
                dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
                pref = ctypes.c_int(0)  # DWMWCP_DEFAULT
                dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd_val), 33, ctypes.byref(pref), ctypes.sizeof(pref))
            except Exception:
                pass
            if set_wca is not None:
                policy = ACCENT_POLICY(0, 0, 0, 0)     # ACCENT_DISABLED
                data = WINDOWCOMPOSITIONATTRIBDATA(19, ctypes.addressof(policy), ctypes.sizeof(policy))
                set_wca(wintypes.HWND(hwnd_val), ctypes.byref(data))
            return True
    except Exception:
        return False
    return False

