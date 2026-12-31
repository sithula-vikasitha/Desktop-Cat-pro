#!/usr/bin/env python3
"""
Desktop Pet  -  a little pixel cat that lives on your Windows desktop.

* always on top, transparent background, no window frame, not in the taskbar / Alt-Tab
* never steals keyboard focus; only the cat's own pixels catch mouse clicks
* walks, runs, jumps, stretches, plays with yarn, naps on the taskbar, chases your cursor
* click = happy reaction, drag = pick her up, right-click = modern menu (and Quit)
* hides itself while a full-screen app / game / video is in front
* follows / chases your mouse (any monitor), climbs onto your windows and rides them,
  naps at night, remembers its settings
* smooth motion: locked to the monitor refresh (vsync), velocity-based turning / braking,
  walk bob, landing bounce, eased breathing, fading effects

Run:  pythonw cat_pet.py        (or double-click "1. Start Cat.bat")
Needs only Python 3.8+ with Tkinter (included in the normal python.org installer).
"""
import ctypes
import gc
import json
import math
import os
import random
import sys
import tempfile
import threading
import time
import traceback
import tkinter as tk
from tkinter import messagebox

if sys.platform == "win32":
    import winreg
else:
    winreg = None

APP_NAME = "Desktop Pet"
REG_NAME = "DesktopPet"
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"

IS_WIN = sys.platform == "win32"
HERE = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))   # _MEIPASS = unpacked .exe
FRAME_DIR = os.path.join(HERE, "frames")
KEY = "#fe00fe"                      # colour-key that Windows renders as "see-through"

# ----------------------------------------------------------------- tweakables
WALK_SPEED = 52          # px / second   (at the sprite's native size)
RUN_SPEED = 205
ACCEL = 260              # px / s^2
DECEL = 380
WALK_STRIDE = 36         # px travelled per full 4-frame walk cycle
RUN_STRIDE = 80          # px travelled per full 7-frame run cycle
GRAVITY = 1700
HEADROOM = 46            # extra transparent space above the cat for hearts / zzz
TARGET_FPS = 60          # only used when vsync is off (--no-vsync); override with --fps=120
VSYNC = True             # lock movement to the monitor refresh -> no judder / tearing
CHASE_COOLDOWN = 6       # seconds between spontaneous chases
FOLLOW = False           # "best friend" mode: always stays near the cursor
PERCH = True             # sit on top of your windows

ROAM_WHOLE_SCREEN = True         # False -> cat stays on the taskbar line (menu can toggle)
CHASE_MOUSE = True               # menu can toggle
HIDE_FOR_FULLSCREEN = True
SIZES = (50, 60, 70, 80, 90, 100, 125, 150)   # cat size, percent


# ----------------------------------------------------------------- win32 bits
class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def enable_dpi_awareness():
    if not IS_WIN:
        return
    try:
        # Windows 10 1703+ / Windows 11: PER_MONITOR_AWARE_V2 (-4)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", ctypes.c_ulong)]


def setup_win32():
    """declare argument types so 64-bit window handles are never truncated"""
    if not IS_WIN:
        return
    try:
        u, d, V, I, U = ctypes.windll.user32, ctypes.windll.dwmapi, ctypes.c_void_p, ctypes.c_int, ctypes.c_uint
        u.GetAncestor.argtypes = [V, U]; u.GetAncestor.restype = V
        u.GetForegroundWindow.argtypes = []; u.GetForegroundWindow.restype = V
        u.GetClassNameW.argtypes = [V, V, I]
        u.GetWindowLongW.argtypes = [V, I]; u.GetWindowLongW.restype = ctypes.c_long
        u.SetWindowLongW.argtypes = [V, I, ctypes.c_long]
        u.GetWindowRect.argtypes = [V, V]
        u.SetWindowPos.argtypes = [V, V, I, I, I, I, U]
        u.GetMonitorInfoW.argtypes = [V, V]
        u.GetAsyncKeyState.argtypes = [I]; u.GetAsyncKeyState.restype = ctypes.c_short
        for n in ("IsWindowVisible", "IsIconic", "IsZoomed"):
            getattr(u, n).argtypes = [V]
        d.DwmGetWindowAttribute.argtypes = [V, U, V, U]; d.DwmGetWindowAttribute.restype = ctypes.c_long
        d.DwmFlush.restype = ctypes.c_long
    except Exception:
        pass


def read_monitors():
    """work areas (screen minus taskbar) of every monitor, primary first"""
    out = []
    if not IS_WIN:
        return out
    try:
        u = ctypes.windll.user32
        PROC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

        def cb(hm, hdc, rc, data):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if u.GetMonitorInfoW(hm, ctypes.byref(mi)):
                w = mi.rcWork
                out.append((w.left, w.top, w.right, w.bottom, bool(mi.dwFlags & 1)))
            return 1
        u.EnumDisplayMonitors(None, None, PROC(cb), 0)
    except Exception:
        return []
    out.sort(key=lambda m: not m[4])
    return [m[:4] for m in out]


def win_rect(h):
    """visible frame of a normal top-level window, or None if it is gone / minimised / maximised"""
    if not IS_WIN or not h:
        return None
    try:
        u, d = ctypes.windll.user32, ctypes.windll.dwmapi
        if not u.IsWindowVisible(h) or u.IsIconic(h) or u.IsZoomed(h):
            return None
        cl = ctypes.c_int(0)
        d.DwmGetWindowAttribute(h, 14, ctypes.byref(cl), 4)          # DWMWA_CLOAKED
        if cl.value:
            return None
        r = RECT()
        if d.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:   # EXTENDED_FRAME_BOUNDS
            if not u.GetWindowRect(h, ctypes.byref(r)):
                return None
        return (r.left, r.top, r.right, r.bottom)
    except Exception:
        return None


def list_windows(skip_hwnd):
    """normal app windows, top of the z-order first -> [(hwnd, l, t, r, b)]"""
    out = []
    if not IS_WIN:
        return out
    try:
        u = ctypes.windll.user32
        PROC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

        def cb(h, _):
            try:
                if h == skip_hwnd:
                    return 1
                style = u.GetWindowLongW(h, -16)
                ex = u.GetWindowLongW(h, -20)
                if not (style & 0x00C00000) or ((ex & 0x80) and not (ex & 0x40000)):
                    return 1                                         # no title bar / tool window
                r = win_rect(h)
                if r and r[2] - r[0] >= 240 and r[3] - r[1] >= 120:
                    out.append((h,) + r)
            except Exception:
                pass
            return 1
        u.EnumWindows(PROC(cb), 0)
    except Exception:
        return []
    return out


LEGACY_SETTINGS_FILE = os.path.join(os.environ.get("APPDATA") or tempfile.gettempdir(), "PurrPal", "settings.json")
SETTINGS_FILE = os.path.join(os.environ.get("APPDATA") or tempfile.gettempdir(), "DesktopPet", "settings.json")


def load_settings():
    for path in (SETTINGS_FILE, LEGACY_SETTINGS_FILE):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def store_settings(d):
    try:
        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except Exception:
        pass


def log_error():
    """pythonw has no console - keep a small log next to the settings instead"""
    try:
        path = os.path.join(os.path.dirname(SETTINGS_FILE), "error.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > 200000:
            os.remove(path)
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
    except Exception:
        pass


def _legacy_startup_links():
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return []
    startup_dir = os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")
    return [
        os.path.join(startup_dir, "Desktop Cat.lnk"),
        os.path.join(startup_dir, "Desktop Pet.lnk"),
        os.path.join(startup_dir, "PurrPal.lnk"),
    ]


def _remove_legacy_startup_links():
    for link in _legacy_startup_links():
        try:
            if os.path.exists(link):
                os.remove(link)
        except OSError:
            pass


def _startup_command():
    if getattr(sys, "frozen", False):
        return f'"{os.path.abspath(sys.executable)}"'
    exe = os.path.abspath(sys.executable)
    base, name = os.path.split(exe)
    if name.lower() == "python.exe":
        pyw = os.path.join(base, "pythonw.exe")
        if os.path.isfile(pyw):
            exe = pyw
    return f'"{exe}" "{os.path.abspath(__file__)}"'


def is_startup_enabled():
    if not IS_WIN or winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, REG_NAME)
            return bool(val)
    except OSError:
        return False


def set_startup_enabled(enabled):
    if not IS_WIN or winreg is None:
        raise OSError("Windows startup registry is unavailable")
    _remove_legacy_startup_links()
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, REG_NAME, 0, winreg.REG_SZ, _startup_command())
            for old_name in ("PurrPal", "DesktopCat"):
                try:
                    winreg.DeleteValue(key, old_name)
                except FileNotFoundError:
                    pass
        else:
            for name in (REG_NAME, "PurrPal", "DesktopCat"):
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass


def timer_resolution(on):
    """ask Windows for 1 ms timers (default is ~15.6 ms, which makes Tk animation stutter)"""
    if IS_WIN:
        try:
            (ctypes.windll.winmm.timeBeginPeriod if on else ctypes.windll.winmm.timeEndPeriod)(1)
        except Exception:
            pass


def vsync_wait():
    """block until the next screen refresh (DWM). True if it worked."""
    if not IS_WIN:
        return False
    try:
        return ctypes.windll.dwmapi.DwmFlush() == 0
    except Exception:
        return False


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


# ----------------------------------------------------------------- memory & low-end helpers
class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_memory_status():
    """Return (percent_used, available_mb, total_mb) or (0, 0, 0) on non-Windows."""
    if not IS_WIN:
        return 0, 0, 0
    try:
        ms = MEMORYSTATUSEX()
        ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            return (
                int(ms.dwMemoryLoad),
                ms.ullAvailPhys / (1024 * 1024),
                ms.ullTotalPhys / (1024 * 1024),
            )
    except Exception:
        pass
    return 0, 0, 0


def trim_own_memory():
    """Trim Desktop Pet's own Python heap and Windows working set."""
    gc.collect()
    if not IS_WIN:
        return
    try:
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
        h = k.GetCurrentProcess()
        k.SetProcessWorkingSetSize(h, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
    except Exception:
        pass


def set_low_priority(enabled):
    """Lower process priority in Low-End PC mode so apps/games always stay smooth."""
    if not IS_WIN:
        return
    try:
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        prio = 0x00004000 if enabled else 0x00000020  # BELOW_NORMAL : NORMAL
        k.SetPriorityClass(k.GetCurrentProcess(), prio)
    except Exception:
        pass


def clean_system_memory():
    """MemReduct-style user-mode RAM cleaner (no admin/UAC prompt required).
    Returns (freed_mb, after_percent)."""
    if not IS_WIN:
        gc.collect()
        return 0.0, 0
    _, avail_before, _ = get_memory_status()
    gc.collect()
    try:
        psapi = ctypes.windll.psapi
        k = ctypes.windll.kernel32
        k.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        k.OpenProcess.restype = ctypes.c_void_p
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
        k.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]

        arr_size = 2048
        pids = (ctypes.c_ulong * arr_size)()
        bytes_needed = ctypes.c_ulong()
        if psapi.EnumProcesses(ctypes.byref(pids), ctypes.sizeof(pids), ctypes.byref(bytes_needed)):
            count = min(arr_size, bytes_needed.value // ctypes.sizeof(ctypes.c_ulong))
            # PROCESS_QUERY_INFORMATION (0x0400) | PROCESS_SET_QUOTA (0x0100)
            access = 0x0400 | 0x0100
            for i in range(count):
                pid = pids[i]
                if pid <= 4:
                    continue
                h = k.OpenProcess(access, 0, pid)
                if h:
                    try:
                        if not psapi.EmptyWorkingSet(h):
                            k.SetProcessWorkingSetSize(h, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
                    except Exception:
                        pass
                    finally:
                        k.CloseHandle(h)
    except Exception:
        pass
    trim_own_memory()
    pct_after, avail_after, _ = get_memory_status()
    return max(0.0, avail_after - avail_before), pct_after


# ----------------------------------------------------------------- tiny pixel icons
HEART = [".XX.XX.", "XXXXXXX", "XXXXXXX", ".XXXXX.", "..XXX..", "...X..."]
ZZZ = ["XXXXX", "...X.", "..X..", ".X...", "XXXXX"]
BANG = ["XX", "XX", "XX", "XX", "..", "XX"]
ICONS = {
    "heart": (HEART, "#ff5c7a", "#8c1d3a"),
    "z": (ZZZ, "#ece7ff", "#4a3a8a"),
    "bang": (BANG, "#ffd23f", "#7a4b00"),
}


class Pet:
    # ------------------------------------------------------------------ setup
    def __init__(self, root, floor_only=False):
        self.root = root
        with open(os.path.join(FRAME_DIR, "meta.json")) as f:
            meta = json.load(f)
        self.counts = meta["anims"]
        self.tops = meta["tops"]
        cw, ch = meta["canvas"]

        dpi = root.winfo_fpixels("1i") if IS_WIN else 96
        self.Z = max(1, int(round(dpi / 96.0)))
        for a in sys.argv:
            if a.startswith("--zoom="):
                self.Z = max(1, int(a.split("=")[1]))
        Z = self.Z
        self.base = (cw, ch)
        st = load_settings()
        pct = st.get("size", 100)
        self.v_size = tk.IntVar(value=pct if pct in SIZES else 100)
        self.scale = self.v_size.get() / 100
        self.CW, self.CH = round(cw * Z * self.scale), round(ch * Z * self.scale)
        self.PAD = HEADROOM * Z
        self.FOOT = 4 * Z                       # spare rows under the feet for the landing squash
        self.W, self.H = max(self.CW, cw * Z), self.CH + self.PAD + self.FOOT
        fps = TARGET_FPS
        for a in sys.argv:
            if a.startswith("--fps="):
                fps = clamp(int(a.split("=")[1]), 20, 240)
        self.frame_s = 1.0 / fps
        self.vsync = VSYNC and "--no-vsync" not in sys.argv

        # settings (menu check-buttons)
        self.v_chase = tk.BooleanVar(value=bool(st.get("chase", CHASE_MOUSE)))
        self.v_roam = tk.BooleanVar(value=bool(st.get("roam", ROAM_WHOLE_SCREEN)) and not floor_only)
        self.v_follow = tk.BooleanVar(value=bool(st.get("follow", FOLLOW)))
        self.v_perch = tk.BooleanVar(value=bool(st.get("perch", PERCH)) and IS_WIN)
        self.v_talk = tk.BooleanVar(value=bool(st.get("talk", True)))
        self.v_break = tk.BooleanVar(value=bool(st.get("break", True)))
        self.v_low_end = tk.BooleanVar(value=bool(st.get("low_end", False)))
        self.v_mem_clean_min = tk.IntVar(value=int(st.get("mem_clean_min", 0)))
        self.v_sleep = tk.BooleanVar(value=False)        # "sleep until woken" mode (not saved)
        self.v_sleep_here = tk.BooleanVar(value=False)
        self.v_startup = tk.BooleanVar(value=is_startup_enabled())
        self.sleep_lock = False
        self.sleep_on_taskbar = False
        self._mem_cleaning = False
        self._menu_busy = False
        now_init = time.time()
        self.next_mem_trim = now_init + 60
        self.next_mem_clean = (
            now_init + self.v_mem_clean_min.get() * 60
            if self.v_mem_clean_min.get() > 0 else 0.0
        )
        if self.v_low_end.get():
            set_low_priority(True)
            trim_own_memory()

        self._build_window()
        self._load_images()

        self.canvas = tk.Canvas(root, width=self.W, height=self.H, bg=KEY,
                                highlightthickness=0, bd=0)
        self.canvas.pack()
        self.item = self.canvas.create_image(self.W // 2, self.H - self.FOOT, anchor="s")
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_motion)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Double-Button-1>", self.on_double)
        self.canvas.bind("<Button-3>", self.on_right_click)
        self._build_menu()

        # ---- state
        self.work = self._read_work_area()
        self.mons = read_monitors() or [self.work]
        self.work_t = 0.0
        self.x = random.uniform(self.work[0] + 200, self.work[2] - 200)
        self.y = self.work[3]
        self.face = 1
        self.posture = "sit"            # sit | stand | lie | air
        self.speed = 0.0
        self.gait = "walk"
        self.phase = 0.0
        self.frame = ("idle", 1)
        self._shown = None
        self._geo = None
        self._item_y = None
        self.fx = []
        self.dt = 0.016
        self.dt_s = 0.016                # smoothed frame time
        self.next_t = time.perf_counter()
        self.vx = self.vy = 0.0          # velocity (px/s) used by go()
        self.go_end = 0.0
        self.bob = 0.0                   # walk / run bounce (px, up)
        self.bob_target = 0.0
        self.kick = 0.0                  # landing squash spring (px, down)
        self.kick_v = 0.0
        self.t_prev = time.perf_counter()
        self.mpos = root.winfo_pointerxy()
        self.mspeed = 0.0
        self.mouse_moved_at = time.time()
        self.woke_at = time.time()
        self.last_chase = 0.0
        self.last_name = None
        self.sleeping = False
        self.hidden = False
        self.fs_check_t = 0.0
        self.menu_open = False
        self.press = None
        self.dragging = False
        self.parked = False
        self.drag_pos = (0, 0)
        self.drag_off = (0, 0)
        self.pending = None
        self.perch = None                # [hwnd, left, top] of the window she is sitting on
        self.cur_name = ""
        self.can_interrupt = False
        self.mouse_active = 0.0
        self.chase_side = 1
        self.beh = self.b_arrive()

        # ---- extras: speech bubble, reminders, timer
        now = time.time()
        self.bubble, self.say_until = (), 0.0
        self.fed_at, self.focus_end = now, 0.0
        self.next_break, self.next_chat = now + 1800, now + 240
        hr = time.localtime().tm_hour
        hello = "Good morning!" if 5 <= hr < 12 else "Good evening!" if hr >= 17 or hr < 5 else "Hello!"
        self.root.after(1500, lambda: self.say(hello))

    def _build_window(self):
        r = self.root
        r.title(APP_NAME)
        r.overrideredirect(True)
        r.configure(bg=KEY)
        try:
            r.attributes("-topmost", True)
        except tk.TclError:
            pass
        try:
            r.attributes("-transparentcolor", KEY)
        except tk.TclError:
            pass                        # non-Windows: no colour-key support
        r.geometry(f"{self.W}x{self.H}+100+100")
        r.update_idletasks()
        self.hwnd = None
        if IS_WIN:
            try:
                u = ctypes.windll.user32
                hwnd = u.GetAncestor(r.winfo_id(), 2) or r.winfo_id()
                GWL_EXSTYLE = -20
                WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_APPWINDOW = 0x80, 0x08000000, 0x40000
                st = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
                st = (st | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) & ~WS_EX_APPWINDOW
                u.SetWindowLongW(hwnd, GWL_EXSTYLE, st)
                self.hwnd = hwnd
                # Windows 11: disable rounded corners & peek border artifacts
                try:
                    d = ctypes.windll.dwmapi
                    d.DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
                    d.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(1)), 4)   # DWMWCP_DONOTROUND
                    d.DwmSetWindowAttribute(hwnd, 12, ctypes.byref(ctypes.c_int(1)), 4)   # DWMWA_EXCLUDED_FROM_PEEK
                except Exception:
                    pass
                self._topmost(frame_changed=True)
            except Exception:
                traceback.print_exc()

    def _topmost(self, frame_changed=False):
        """keep above everything (even the taskbar) without activating / stealing focus"""
        if IS_WIN and self.hwnd:
            # HWND_TOPMOST=-1; NOMOVE|NOSIZE|NOACTIVATE = 0x2|0x1|0x10 (+ FRAMECHANGED only on init)
            flags = 0x0001 | 0x0002 | 0x0010 | (0x0020 if frame_changed else 0)
            ctypes.windll.user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, flags)

    def _load_images(self):
        self.img = {}
        Z = self.Z
        for anim, n in self.counts.items():
            for i in range(1, n + 1):
                for d, suffix in (("R", ""), ("L", "_L")):
                    im = tk.PhotoImage(file=os.path.join(FRAME_DIR, f"{anim}_{i}{suffix}.png"))
                    up, down = Z * self.v_size.get(), 100
                    g = math.gcd(up, down)
                    up, down = up // g, down // g
                    if up > 1:
                        im = im.zoom(up)
                    self.img[(anim, i, d)] = im.subsample(down) if down > 1 else im
        self.fx_img = {k: self._make_icon(*v, 2 * Z) for k, v in ICONS.items()}

    @staticmethod
    def _make_icon(rows, fill, outline, z):
        h, w = len(rows), len(rows[0])
        g = [[0] * (w + 2) for _ in range(h + 2)]
        for y, row in enumerate(rows):
            for x, c in enumerate(row):
                if c == "X":
                    g[y + 1][x + 1] = 1
        for y in range(h + 2):
            for x in range(w + 2):
                if g[y][x] == 0:
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < h + 2 and 0 <= xx < w + 2 and g[yy][xx] == 1:
                            g[y][x] = 2
                            break
        im = tk.PhotoImage(width=w + 2, height=h + 2)
        for y in range(h + 2):
            for x in range(w + 2):
                if g[y][x]:
                    im.put(fill if g[y][x] == 1 else outline, to=(x, y))
        return im.zoom(z)

    def _build_menu(self):
        # Modern custom popup menu is built on demand in on_right_click()
        self.menu = None
        self._menu_win = None
        self._menu_opened_at = 0.0
        self._menu_btn_down = False

    def _close_menu(self):
        win = getattr(self, "_menu_win", None)
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass
        self._menu_win = None
        self.menu_open = False

    def _poll_menu_outside_click(self):
        win = self._menu_win
        if win is None:
            return
        try:
            if not win.winfo_exists():
                self._menu_win = None
                self.menu_open = False
                return
        except tk.TclError:
            self._menu_win = None
            self.menu_open = False
            return
        if not IS_WIN:
            return
        if time.time() - self._menu_opened_at < 0.2:
            return
        try:
            u = ctypes.windll.user32
            l_down = bool(u.GetAsyncKeyState(0x01) & 0x8000)
            r_down = bool(u.GetAsyncKeyState(0x02) & 0x8000)
            any_down = l_down or r_down
            if any_down and not self._menu_btn_down:
                px, py = self.root.winfo_pointerxy()
                mx, my = win.winfo_rootx(), win.winfo_rooty()
                mw, mh = win.winfo_width(), win.winfo_height()
                if not (mx <= px <= mx + mw and my <= py <= my + mh):
                    self._close_menu()
            self._menu_btn_down = any_down
        except Exception:
            pass

    def _status_text(self):
        if self.sleep_lock:
            return "Sleeping"
        if self.sleeping:
            return "Napping"
        if self.v_follow.get():
            return "Following"
        if self.perch:
            return "Perched"
        if self.dragging:
            return "Held"
        return "Awake"

    def _make_menu_row(self, parent, icon, text, command, bg, hover_bg, fg, accent_fg, right_text="", close=True):
        row = tk.Frame(parent, bg=bg, cursor="hand2")
        row.pack(fill="x", padx=6, pady=1)
        lbl_icon = tk.Label(row, text=icon, bg=bg, fg=accent_fg, font=("Segoe UI Emoji", 9), width=2, anchor="center")
        lbl_icon.pack(side="left", padx=(6, 2), pady=4)
        lbl_txt = tk.Label(row, text=text, bg=bg, fg=fg, font=("Segoe UI", 9), anchor="w")
        lbl_txt.pack(side="left", fill="x", expand=True, pady=4)
        lbl_right = None
        if right_text:
            lbl_right = tk.Label(row, text=right_text, bg=bg, fg="#9C887E", font=("Segoe UI", 8), anchor="e")
            lbl_right.pack(side="right", padx=(4, 8), pady=4)
        widgets = (row, lbl_icon, lbl_txt) + ((lbl_right,) if lbl_right else ())

        def on_enter(_e):
            for w in widgets:
                w.configure(bg=hover_bg)

        def on_leave(_e):
            for w in widgets:
                w.configure(bg=bg)

        def on_click(_e):
            if close:
                self._close_menu()
            command()

        for w in widgets:
            w.bind("<Enter>", on_enter)
            w.bind("<Leave>", on_leave)
            w.bind("<ButtonRelease-1>", on_click)
        return row

    def _make_toggle_row(self, parent, text, var, command, bg, hover_bg, fg):
        row = tk.Frame(parent, bg=bg, cursor="hand2")
        row.pack(fill="x", padx=6, pady=1)
        lbl = tk.Label(row, text=text, bg=bg, fg=fg, font=("Segoe UI", 9), anchor="w")
        lbl.pack(side="left", fill="x", expand=True, padx=(10, 4), pady=2)
        sw = tk.Canvas(row, width=32, height=16, bg=bg, highlightthickness=0, bd=0)
        sw.pack(side="right", padx=(4, 8), pady=2)

        def draw_switch():
            sw.delete("all")
            on = bool(var.get())
            track = "#FF7A59" if on else "#D8CCC3"
            knob_x = 18 if on else 2
            sw.create_oval(1, 1, 15, 15, fill=track, outline="")
            sw.create_oval(17, 1, 31, 15, fill=track, outline="")
            sw.create_rectangle(8, 1, 24, 15, fill=track, outline="")
            sw.create_oval(knob_x, 2, knob_x + 12, 14, fill="#FFFFFF", outline="")

        draw_switch()
        widgets = (row, lbl, sw)

        def on_enter(_e):
            for w in widgets:
                w.configure(bg=hover_bg)

        def on_leave(_e):
            for w in widgets:
                w.configure(bg=bg)

        def on_click(_e):
            var.set(not var.get())
            command()
            try:
                if sw.winfo_exists():
                    draw_switch()
            except tk.TclError:
                pass

        for w in widgets:
            w.bind("<Enter>", on_enter)
            w.bind("<Leave>", on_leave)
            w.bind("<ButtonRelease-1>", on_click)
        return row, draw_switch

    # ------------------------------------------------------------------ environment
    def _read_work_area(self):
        """usable desktop rectangle (screen minus taskbar)"""
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if IS_WIN:
            try:
                r = RECT()
                if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
                    return (r.left, r.top, r.right, r.bottom)
            except Exception:
                pass
        return (0, 0, sw, sh - (40 if IS_WIN else 0))

    def mon_at(self, x, y=None):
        """work area of the monitor closest to the cat (or to a point)"""
        if y is None:
            y = self.y
        py = y - self.CH * 0.5
        best, bd = self.mons[0], 1e18
        for m in self.mons:
            dx = max(m[0] - x, 0, x - m[2])
            dy = max(m[1] - py, 0, py - m[3])
            d = dx * dx + dy * dy
            if d < bd:
                best, bd = m, d
        return best

    def _xrange(self):
        half = self.W * 0.42
        return min(m[0] for m in self.mons) + half, max(m[2] for m in self.mons) - half

    def bounds(self):
        m = self.mon_at(self.x, self.y)
        floor = m[3] + 2 * self.Z          # feet slightly overlap the taskbar edge -> "standing on it"
        ymin = m[1] + self.CH if self.v_roam.get() else floor
        xl, xr = self._xrange()
        return xl, ymin, xr, floor

    def clamp_pos(self, x, y, allow_screen=False):
        xl, xr = self._xrange()
        x = clamp(x, xl, xr)
        m = self.mon_at(x, y)
        floor = m[3] + 2 * self.Z
        ymin = m[1] + self.CH if self.v_roam.get() or allow_screen else floor
        return x, clamp(y, ymin, floor)

    def fullscreen_app_active(self):
        if not (IS_WIN and self.hwnd):
            return False
        try:
            u = ctypes.windll.user32
            h = u.GetForegroundWindow()
            if not h or h == self.hwnd:
                return False
            buf = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(h, buf, 128)
            if buf.value in (
                "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                "SysListView32", "Windows.UI.Core.CoreWindow", "TopLevelWindowForOverflowXamlIsland",
            ):
                return False
            style = u.GetWindowLongW(h, -16)
            if style & 0x00C00000:       # has a caption -> normal window, even if maximised
                return False
            r = RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            return (r.right - r.left) >= u.GetSystemMetrics(0) and (r.bottom - r.top) >= u.GetSystemMetrics(1)
        except Exception:
            return False

    def distance_to_cursor(self):
        return math.hypot(self.mpos[0] - self.x, self.mpos[1] - (self.y - self.CH * 0.4))

    # ------------------------------------------------------------------ main loop
    def run(self):
        timer_resolution(True)
        self.root.after(16, self.tick)
        try:
            self.root.mainloop()
        finally:
            timer_resolution(False)

    def quit(self):
        self.root.destroy()

    def _next_frame(self):
        """Non-blocking steady timer loop (never blocks the GUI thread with DwmFlush)."""
        low = self.v_low_end.get()
        if self.dragging:
            delay = 14 if not low else 22
        elif self.menu_open:
            delay = 20 if not low else 35
        elif self.sleeping and not self.fx:
            delay = 180 if low else 90
        elif low:
            delay = 80                                    # ~12 FPS for ultra-low CPU on low-end PCs
        else:
            delay = max(16, int(self.frame_s * 1000))     # smooth non-blocking timer (~60 FPS max)
        self.root.after(delay, self.tick)

    def update_springs(self):
        dt = self.dt
        self.bob += (self.bob_target - self.bob) * min(1.0, 22 * dt)
        a = -500.0 * self.kick - 14.0 * self.kick_v          # under-damped -> a little bounce
        self.kick_v += a * dt
        self.kick += self.kick_v * dt
        if abs(self.kick) < 0.02 and abs(self.kick_v) < 0.5:
            self.kick = self.kick_v = 0.0

    def tick(self):
        try:
            self._tick()
        except Exception:                      # never let one bad frame kill the cat
            log_error()
            self.speed = 0.0
            self.perch = None
            self.beh = self.b_idle()
            self.root.after(50, self.tick)

    def _tick(self):
        now = time.perf_counter()
        raw = clamp(now - self.t_prev, 0.001, 0.05)
        self.t_prev = now
        self.dt_s += (raw - self.dt_s) * 0.3                 # smooth out timer jitter
        self.dt = raw if raw > 2.5 * self.dt_s else self.dt_s
        wall = time.time()

        # cursor tracking
        p = self.root.winfo_pointerxy()
        if p != self.mpos:
            d = math.hypot(p[0] - self.mpos[0], p[1] - self.mpos[1])
            self.mspeed = 0.7 * self.mspeed + 0.3 * (d / self.dt)
            self.mouse_moved_at = wall
            self.mpos = p
        else:
            self.mspeed *= 0.9

        work_interval = 10.0 if self.v_low_end.get() else 3.0
        if not self.dragging and not self.menu_open and wall - self.work_t > work_interval:
            self.work, self.work_t = self._read_work_area(), wall
            self.mons = read_monitors() or [self.work]
            self._topmost()

        fs_interval = 3.0 if self.v_low_end.get() else 1.0
        if HIDE_FOR_FULLSCREEN and wall - self.fs_check_t > fs_interval:
            self.fs_check_t = wall
            fs = self.fullscreen_app_active()
            if fs and not self.hidden:
                self.root.withdraw()
                self.hidden = True
            elif not fs and self.hidden:
                self.root.deiconify()
                self._topmost()
                self._geo = None
                self.hidden = False
        if self.hidden:
            self.root.after(250, self.tick)
            return

        self.extras(wall)
        self.watch_mouse(wall)
        self.carry_perch()
        self._poll_menu_outside_click()
        if self.pending is not None:
            f, self.pending = self.pending, None
            self.can_interrupt = False                     # the new behaviour decides if it can be interrupted
            self.beh = f()
        try:
            next(self.beh)
        except StopIteration:
            self.beh = self.think()
        except Exception:
            traceback.print_exc()
            self.beh = self.b_idle()

        self.update_fx()
        self.update_springs()
        self.render()
        self._next_frame()

    def render(self):
        key = (self.frame[0], self.frame[1], "R" if self.face > 0 else "L")
        if key != self._shown:
            self.canvas.itemconfig(self.item, image=self.img[key])
            self._shown = key
        off = clamp(self.kick, -self.PAD, self.FOOT) - self.bob     # >0 = lower
        iy = self.H - self.FOOT + int(round(off))
        if iy != self._item_y:
            self.canvas.coords(self.item, self.W // 2, iy)
            self._item_y = iy
        geo = (int(round(self.x - self.W / 2)), int(round(self.y - (self.H - self.FOOT))))
        if geo != self._geo:
            self._move_window(*geo)
            self._geo = geo

    def _move_window(self, x, y):
        """SetWindowPos with SWP_NOCOPYBITS is smoother and avoids DWM stalls on Windows 11."""
        if IS_WIN and self.hwnd:
            try:
                # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOCOPYBITS
                ctypes.windll.user32.SetWindowPos(self.hwnd, 0, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010 | 0x0100)
                return
            except Exception:
                pass
        self.root.geometry(f"+{x}+{y}")

    def set_frame(self, anim, idx):
        self.frame = (anim, idx)

    # ------------------------------------------------------------------ effects (hearts, z, !)
    def spawn_fx(self, kind, dx=0, life=1.4):
        if self.v_low_end.get():
            return                                        # skip particles in Low-End PC mode
        anim, idx = self.frame
        top = self.PAD + int(self.tops[anim][idx - 1] * self.Z * self.scale) - 4 * self.Z
        top = max(top, 16 * self.Z)
        x = self.W // 2 + dx * self.Z * self.face
        item = self.canvas.create_image(x, top, image=self.fx_img[kind], anchor="s")
        self.fx.append([item, x, top, 0.0, life, random.uniform(-7, 7) * self.Z])

    def update_fx(self):
        for f in list(self.fx):
            f[3] += self.dt
            p = f[3] / f[4]
            if p >= 1:
                self.canvas.delete(f[0])
                self.fx.remove(f)
                continue
            ease = 1.0 - (1.0 - p) ** 2                                  # rises fast, then drifts
            wob = math.sin(f[3] * 5) * f[5] * (0.4 + 0.6 * p)
            self.canvas.coords(f[0], f[1] + wob, f[2] - 34 * self.Z * ease)
            vis = "hidden" if (p > 0.78 and int(f[3] * 16) % 2) else "normal"   # blink out instead of popping
            self.canvas.itemconfigure(f[0], state=vis)

    # ------------------------------------------------------------------ input
    def go_do(self, factory):
        """run an action from the menu (wakes the cat first if she is asleep)"""
        self.parked = False
        if factory != self.b_sleep_here:
            self.sleep_lock = False                       # any other action ends "sleep until woken"
            self.v_sleep.set(False)
            self.v_sleep_here.set(False)
            self.sleep_on_taskbar = False
        if factory == self.r_click and self.sleeping:
            factory = self.r_wake_and_greet
        elif self.sleeping and factory not in (self.b_nap, self.b_come_here):
            inner = factory

            def factory():
                yield from self.wake_up()
                yield from inner()
        self.pending = factory

    def on_press(self, e):
        self._close_menu()
        self.press = (e.x_root, e.y_root)
        self.dragging = False

    def on_motion(self, e):
        if self.press is None:
            return
        if not self.dragging:
            if math.hypot(e.x_root - self.press[0], e.y_root - self.press[1]) > 6 * self.Z:
                self.dragging = True
                self.parked = False
                self.drag_off = (self.x - e.x_root, self.y - e.y_root)
                self.sleeping = False
                self.pending = self.b_grabbed
        self.drag_pos = (e.x_root, e.y_root)

    def on_release(self, e):
        was_drag = self.dragging
        if was_drag:
            self.parked = True
        self.dragging = False
        self.press = None
        if not was_drag:
            self.pending = self.r_wake_and_greet if self.sleeping else self.r_click

    def on_double(self, e):
        if not self.sleeping and not self.dragging:
            self.pending = self.b_play

    def on_right_click(self, e):
        if self._menu_busy:
            return
        self._menu_busy = True
        try:
            self._open_menu(e)
        finally:
            self._menu_busy = False

    def _open_menu(self, e):
        self._close_menu()
        self.menu_open = True

        BG = "#FFFBF5"
        CARD_BG = "#F6ECE2"
        HOVER = "#FFE7DC"
        HEADER_BG = "#2D2336"
        BORDER = "#DFCFC2"
        DIV = "#EFE3D8"
        FG = "#3A2D34"
        MUTED = "#8A766E"
        ACCENT = "#FF7A59"
        ACCENT_DARK = "#C94B2B"

        win = tk.Toplevel(self.root)
        win.withdraw()                                    # build hidden so layout never stalls visibly
        self._menu_win = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=BORDER)

        inner = tk.Frame(win, bg=BG)
        inner.pack(padx=1, pady=1, fill="both", expand=True)

        # ---- Header banner
        hdr = tk.Frame(inner, bg=HEADER_BG)
        hdr.pack(fill="x")
        tk.Frame(hdr, bg=ACCENT, height=2).pack(fill="x", side="bottom")
        hdr_row = tk.Frame(hdr, bg=HEADER_BG)
        hdr_row.pack(fill="x", padx=12, pady=6)
        tk.Label(hdr_row, text=f"\U0001F431  {APP_NAME}", bg=HEADER_BG, fg="#FFFFFF",
                 font=("Segoe UI", 10, "bold")).pack(side="left")
        status_pill = tk.Label(hdr_row, text=self._status_text(), bg="#433550", fg="#FFE0D6",
                               font=("Segoe UI", 7, "bold"), padx=7, pady=2)
        status_pill.pack(side="right")

        # ---- Quick actions (2-column pill grid)
        tk.Label(inner, text="QUICK ACTIONS", bg=BG, fg=MUTED,
                 font=("Segoe UI", 7, "bold"), anchor="w").pack(fill="x", padx=12, pady=(8, 4))
        grid = tk.Frame(inner, bg=BG)
        grid.pack(fill="x", padx=8, pady=(0, 6))
        grid.columnconfigure(0, weight=1, uniform="act")
        grid.columnconfigure(1, weight=1, uniform="act")

        actions = [
            ("\u2665  Pet", lambda: self.go_do(self.r_click)),
            ("\U0001F41F  Give fish", lambda: self.go_do(self.b_eat)),
            ("\U0001F9F6  Play", lambda: self.go_do(self.b_play)),
            ("\U0001F483  Dance", lambda: self.go_do(self.b_dance)),
            ("\U0001F43E  Come here", lambda: self.go_do(self.b_come_here)),
            ("\u2728  Stretch", lambda: self.go_do(self.b_stretch)),
            ("\u26A1  Zoomies", lambda: self.go_do(self.b_zoomies)),
            ("\U0001F4A4  Nap", lambda: self.go_do(self.b_nap)),
        ]
        for idx, (label, fn) in enumerate(actions):
            r_idx, c_idx = divmod(idx, 2)
            btn = tk.Label(grid, text=label, bg=CARD_BG, fg=FG, font=("Segoe UI", 8, "bold"),
                           cursor="hand2", padx=8, pady=4, anchor="w")
            btn.grid(row=r_idx, column=c_idx, sticky="ew", padx=2, pady=2)
            btn.bind("<Enter>", lambda _e, b=btn: b.configure(bg=HOVER, fg=ACCENT_DARK))
            btn.bind("<Leave>", lambda _e, b=btn: b.configure(bg=CARD_BG, fg=FG))
            btn.bind("<ButtonRelease-1>", lambda _e, f=fn: (self._close_menu(), f()))

        # ---- Sleep options
        tk.Frame(inner, bg=DIV, height=1).pack(fill="x", padx=10, pady=(4, 4))
        sleep_drawers = []

        def sync_sleep_switches():
            for fn in sleep_drawers:
                try:
                    fn()
                except tk.TclError:
                    pass
            try:
                status_pill.configure(text=self._status_text())
            except tk.TclError:
                pass

        _, d1 = self._make_toggle_row(
            inner, "Sleep here (until woken)", self.v_sleep_here,
            lambda: (self.on_sleep_toggle(on_taskbar=False), sync_sleep_switches()),
            BG, HOVER, FG,
        )
        _, d2 = self._make_toggle_row(
            inner, "Sleep on taskbar", self.v_sleep,
            lambda: (self.on_sleep_toggle(on_taskbar=True), sync_sleep_switches()),
            BG, HOVER, FG,
        )
        sleep_drawers.extend([d1, d2])

        # ---- Focus timer inline pills
        tk.Frame(inner, bg=DIV, height=1).pack(fill="x", padx=10, pady=(4, 4))
        tk.Label(inner, text="FOCUS TIMER", bg=BG, fg=MUTED,
                 font=("Segoe UI", 7, "bold"), anchor="w").pack(fill="x", padx=12, pady=(2, 3))
        t_row = tk.Frame(inner, bg=BG)
        t_row.pack(fill="x", padx=10, pady=(0, 4))
        for mins in (5, 15, 25, 45, 0):
            txt = f"{mins}m" if mins else "Off"
            pill = tk.Label(t_row, text=txt, bg=CARD_BG, fg=FG, font=("Segoe UI", 8, "bold"),
                            cursor="hand2", padx=7, pady=3)
            pill.pack(side="left", expand=True, fill="x", padx=1)
            pill.bind("<Enter>", lambda _e, b=pill: b.configure(bg=HOVER, fg=ACCENT_DARK))
            pill.bind("<Leave>", lambda _e, b=pill: b.configure(bg=CARD_BG, fg=FG))
            pill.bind("<ButtonRelease-1>", lambda _e, m=mins: (self._close_menu(), self.start_focus(m)))

        # ---- Cat size inline pills
        tk.Label(inner, text="CAT SIZE", bg=BG, fg=MUTED,
                 font=("Segoe UI", 7, "bold"), anchor="w").pack(fill="x", padx=12, pady=(4, 3))
        s_row = tk.Frame(inner, bg=BG)
        s_row.pack(fill="x", padx=10, pady=(0, 4))
        size_pills = {}

        def pick_size(p):
            self.v_size.set(p)
            self.resize()
            for sp, b in size_pills.items():
                sel = (sp == p)
                b.configure(bg=ACCENT if sel else CARD_BG, fg="#FFFFFF" if sel else FG)

        for pct in SIZES:
            sel = (pct == self.v_size.get())
            pill = tk.Label(s_row, text=f"{pct}", bg=ACCENT if sel else CARD_BG,
                            fg="#FFFFFF" if sel else FG, font=("Segoe UI", 7, "bold"),
                            cursor="hand2", padx=4, pady=3)
            pill.pack(side="left", expand=True, fill="x", padx=1)
            size_pills[pct] = pill
            pill.bind("<Enter>", lambda _e, b=pill, p=pct: b.configure(
                bg=ACCENT if p == self.v_size.get() else HOVER))
            pill.bind("<Leave>", lambda _e, b=pill, p=pct: b.configure(
                bg=ACCENT if p == self.v_size.get() else CARD_BG,
                fg="#FFFFFF" if p == self.v_size.get() else FG))
            pill.bind("<ButtonRelease-1>", lambda _e, p=pct: pick_size(p))

        # ---- Time shortcut
        self._make_menu_row(
            inner, "\U0001F552", "What time is it?",
            lambda: self.say(time.strftime("%I:%M %p")),
            BG, HOVER, FG, ACCENT_DARK, right_text=time.strftime("%I:%M %p"),
        )

        # ---- Memory Cleaner (MemReduct-style)
        tk.Frame(inner, bg=DIV, height=1).pack(fill="x", padx=10, pady=(4, 3))
        tk.Label(inner, text="MEMORY CLEANER", bg=BG, fg=MUTED,
                 font=("Segoe UI", 7, "bold"), anchor="w").pack(fill="x", padx=12, pady=(1, 2))
        ram_pct, _, _ = get_memory_status()
        ram_badge = f"{ram_pct}% used" if ram_pct else ""
        self._make_menu_row(
            inner, "\U0001F9F9", "Clear Memory Now",
            lambda: self.trigger_memory_clean(manual=True),
            BG, HOVER, FG, "#2E9E6B", right_text=ram_badge,
        )
        m_row = tk.Frame(inner, bg=BG)
        m_row.pack(fill="x", padx=10, pady=(1, 3))
        tk.Label(m_row, text="Auto:", bg=BG, fg=MUTED, font=("Segoe UI", 7, "bold")).pack(side="left", padx=(2, 4))
        mem_pills = {}

        def pick_mem_interval(mins):
            self.v_mem_clean_min.set(mins)
            self.next_mem_clean = time.time() + mins * 60 if mins > 0 else 0.0
            self.save_settings()
            for mp, b in mem_pills.items():
                sel = (mp == mins)
                b.configure(bg=ACCENT if sel else CARD_BG, fg="#FFFFFF" if sel else FG)

        for mins in (15, 30, 60, 0):
            txt = f"{mins}m" if mins in (15, 30) else ("1h" if mins == 60 else "Off")
            sel = (mins == self.v_mem_clean_min.get())
            pill = tk.Label(m_row, text=txt, bg=ACCENT if sel else CARD_BG,
                            fg="#FFFFFF" if sel else FG, font=("Segoe UI", 7, "bold"),
                            cursor="hand2", padx=6, pady=2)
            pill.pack(side="left", expand=True, fill="x", padx=1)
            mem_pills[mins] = pill
            pill.bind("<ButtonRelease-1>", lambda _e, m=mins: pick_mem_interval(m))

        # ---- Preferences toggles
        tk.Frame(inner, bg=DIV, height=1).pack(fill="x", padx=10, pady=(3, 3))
        tk.Label(inner, text="PREFERENCES", bg=BG, fg=MUTED,
                 font=("Segoe UI", 7, "bold"), anchor="w").pack(fill="x", padx=12, pady=(1, 2))
        self._make_toggle_row(inner, "Low-End PC Mode (Low CPU/RAM)", self.v_low_end, self.on_low_end_toggle, BG, HOVER, FG)
        self._make_toggle_row(inner, "Cat talks", self.v_talk, self.save_settings, BG, HOVER, FG)
        self._make_toggle_row(inner, "Break reminder (30 min)", self.v_break, self.on_break_toggle, BG, HOVER, FG)
        self._make_toggle_row(inner, "Follow my mouse", self.v_follow, self.on_follow_toggle, BG, HOVER, FG)
        self._make_toggle_row(inner, "Chase my mouse", self.v_chase, self.save_settings, BG, HOVER, FG)
        self._make_toggle_row(inner, "Climb on windows", self.v_perch, self.save_settings, BG, HOVER, FG)
        self._make_toggle_row(inner, "Roam the whole screen", self.v_roam, self.save_settings, BG, HOVER, FG)

        # ---- System & Quit
        tk.Frame(inner, bg=DIV, height=1).pack(fill="x", padx=10, pady=(3, 3))
        if IS_WIN:
            self._make_toggle_row(inner, "Start with Windows", self.v_startup,
                                  self.on_startup_toggle, BG, HOVER, FG)
        self._make_menu_row(inner, "\u2715", "Quit Desktop Pet", self.quit,
                            BG, "#FDECEA", "#B03A2E", "#C0392B")
        tk.Frame(inner, bg=BG, height=4).pack(fill="x")

        # ---- Position cleanly beside the cat (so cat never overlaps the menu)
        win.update_idletasks()
        mw, mh = max(260, win.winfo_reqwidth()), win.winfo_reqheight()
        m = self.mon_at(e.x_root, e.y_root)
        # Prefer right of click, fall back to left if near right screen edge
        if e.x_root + mw + 28 <= m[2]:
            px = e.x_root + 20
        else:
            px = e.x_root - mw - 20
        px = int(clamp(px, m[0] + 8, max(m[0] + 8, m[2] - mw - 8)))
        py = int(clamp(e.y_root - mh + 12, m[1] + 8, max(m[1] + 8, m[3] - mh - 8)))
        win.geometry(f"{mw}x{mh}+{px}+{py}")

        if IS_WIN:
            try:
                u = ctypes.windll.user32
                mhwnd = u.GetAncestor(win.winfo_id(), 2) or win.winfo_id()
                st = u.GetWindowLongW(mhwnd, -20)
                u.SetWindowLongW(mhwnd, -20, (st | 0x80) & ~0x40000)   # tool window, no taskbar button
            except Exception:
                pass

        win.deiconify()
        win.lift()
        self._menu_opened_at = time.time()
        self._menu_btn_down = True
        win.bind("<Escape>", lambda _e: self._close_menu())

    # ------------------------------------------------------------------ generator helpers
    def wait(self, ms):
        t = 0.0
        while t < ms:
            t += self.dt * 1000.0
            yield

    def hold(self, anim, idx, ms):
        self.set_frame(anim, idx)
        yield from self.wait(ms)

    def seq(self, anim, idxs, ms):
        for i in idxs:
            yield from self.hold(anim, i, ms)

    def turn_to(self, tx):
        if abs(tx - self.x) > 4 * self.Z:
            self.face = 1 if tx > self.x else -1

    # ---- posture transitions
    def stand_up(self):
        if self.posture == "stand":
            return
        for i, ms in ((7, 90), (6, 80), (5, 80)):
            yield from self.hold("walk", i, ms)
        self.posture = "stand"
        self.speed = 0.0

    def sit_down(self):
        if self.posture == "sit":
            return
        for i, ms in ((5, 90), (6, 110), (7, 170)):
            yield from self.hold("walk", i, ms)
        self.posture = "sit"
        self.speed = 0.0
        self.set_frame("idle", 1)

    # ---- locomotion with smooth acceleration / braking, gait chosen from speed
    def go(self, target, speed, tol=3, until=None, allow_screen=False):
        """move towards target with real velocity steering: smooth start, smooth braking,
        and turning around slows her down first instead of snapping the other way"""
        Z = self.Z
        if time.time() - self.go_end > 0.15 or self.speed < 1.0:
            self.vx = self.vy = 0.0
        stopped_by_until = False
        while True:
            tx, ty = target() if callable(target) else target
            tx, ty = self.clamp_pos(tx, ty, allow_screen=allow_screen)
            dx, dy = tx - self.x, ty - self.y
            dist = math.hypot(dx, dy)
            if dist <= tol * Z:
                break
            if until is not None and until():
                stopped_by_until = True
                break
            top = (speed() if callable(speed) else speed) * Z
            allowed = max(14 * Z, math.sqrt(2 * DECEL * Z * dist))
            want = min(top, allowed)
            wx, wy = dx / dist * want, dy / dist * want
            ex, ey = wx - self.vx, wy - self.vy
            err = math.hypot(ex, ey)
            braking = (ex * self.vx + ey * self.vy) < 0
            rate = (DECEL if braking else ACCEL) * Z * self.dt
            if err <= rate:
                self.vx, self.vy = wx, wy
            else:
                self.vx += ex / err * rate
                self.vy += ey / err * rate
            self.speed = math.hypot(self.vx, self.vy)
            step = self.speed * self.dt
            if step >= dist:
                self.x, self.y = tx, ty
            else:
                self.x += self.vx * self.dt
                self.y += self.vy * self.dt
            self._gait_frame(step)
            yield
        if stopped_by_until:
            yield from self.coast(allow_screen)
        self.speed = 0.0
        self.vx = self.vy = 0.0
        self.bob_target = 0.0
        self.go_end = time.time()

    def _gait_frame(self, step):
        """pick walk / run frame from distance travelled, face the way she is actually moving"""
        Z = self.Z
        if abs(self.vx) > 10 * Z:
            self.face = 1 if self.vx > 0 else -1
        if self.gait == "walk" and self.speed > 120 * Z:
            self.gait = "run"
        elif self.gait == "run" and self.speed < 95 * Z:
            self.gait = "walk"
        if self.gait == "run":
            self.phase += step / (RUN_STRIDE * Z)
            self.set_frame("run", int(self.phase * 7) % 7 + 1)
            amp = 2.0
        else:
            self.phase += step / (WALK_STRIDE * Z)
            self.set_frame("walk", int(self.phase * 4) % 4 + 1)
            amp = 1.0
        s = math.sin(self.phase * 2 * math.pi)
        self.bob_target = amp * Z * s * s * min(1.0, self.speed / (50.0 * Z))

    def coast(self, allow_screen=False):
        """skid to a halt instead of stopping dead"""
        Z = self.Z
        while self.speed > 8 * Z:
            s1 = max(0.0, self.speed - DECEL * 1.2 * Z * self.dt)
            f = s1 / self.speed
            self.vx *= f
            self.vy *= f
            self.speed = s1
            step = s1 * self.dt
            self.x, self.y = self.clamp_pos(self.x + self.vx * self.dt, self.y + self.vy * self.dt,
                                            allow_screen=allow_screen)
            self._gait_frame(step)
            yield
        self.speed = 0.0
        self.vx = self.vy = 0.0

    def travel(self, tx, ty, speed=WALK_SPEED, sit_after=True):
        tx, ty = self.clamp_pos(tx, ty)
        self.turn_to(tx)
        yield from self.stand_up()
        yield from self.go((tx, ty), speed)
        if sit_after:
            yield from self.sit_down()

    # ---- jumping / falling
    def land(self):
        self.kick_v += 70 * self.Z                            # squash into the ground, springs back
        yield from self.hold("jump", 5, 90)
        yield from self.hold("jump", 1, 150)
        self.posture = "stand"
        self.speed = 0.0

    def jump_to(self, tx, ty, height=None, crouch_ms=160, allow_screen=False):
        Z = self.Z
        tx, ty = self.clamp_pos(tx, ty, allow_screen=allow_screen)
        self.turn_to(tx)
        self.kick_v += 45 * Z                                 # dip before take-off
        yield from self.hold("jump", 1, crouch_ms)
        self.kick_v -= 70 * Z                                 # spring up
        x0, y0 = self.x, self.y
        dist = math.hypot(tx - x0, ty - y0)
        h = (height * Z) if height else min(120 * Z, 34 * Z + 0.22 * dist)
        T = clamp(0.40 + dist / (950.0 * Z), 0.40, 0.85)
        t = 0.0
        self.posture = "air"
        while t < T:
            t += self.dt
            s = min(1.0, t / T)
            self.x = x0 + (tx - x0) * s
            self.y = y0 + (ty - y0) * s - 4 * h * s * (1 - s)
            u = ((ty - y0) - 4 * h * (1 - 2 * s)) / (4 * h)       # <0 rising, >0 falling
            self.set_frame("jump", 2 if (u < -0.45 or s < 0.1) else 3 if u < 0.45 else 4)
            yield
        self.x, self.y = tx, ty
        yield from self.land()

    def fall_to_floor(self):
        floor = self.bounds()[3]
        vy = 0.0
        self.posture = "air"
        self.speed = 0.0
        if self.y < floor - 2:
            while self.y < floor:
                vy += GRAVITY * self.Z * self.dt
                self.y = min(floor, self.y + vy * self.dt)
                self.set_frame("jump", 4)
                yield
            yield from self.land()
        else:
            self.y = floor
            yield from self.land()

    # ------------------------------------------------------------------ sitting around
    def blink(self):
        yield from self.hold("idle", 5, 100)
        yield from self.hold("idle", 6, 70)

    def sit_idle(self, ms):
        if self.posture != "sit":
            yield from self.sit_down()
        t, blink_in, base = 0.0, random.uniform(1500, 4200), 1
        look_until = 0.0
        while t < ms:
            dtm = self.dt * 1000.0
            t += dtm
            blink_in -= dtm
            dx = self.mpos[0] - self.x
            dy = (self.y - self.CH) - self.mpos[1]
            curious = abs(dx) < 500 * self.Z and dy > 60 * self.Z and self.mspeed > 40 * self.Z
            if self.mspeed > 40 * self.Z and abs(dx) > 40 * self.Z:
                self.face = 1 if dx > 0 else -1                  # turn to watch the cursor
            if curious:
                look_until = t + 1200
            if t < look_until:
                self.set_frame("sit", 4)               # looking up at the cursor
            elif blink_in < 0:
                yield from self.blink()
                blink_in = random.uniform(2200, 6000)
                continue
            else:
                if random.random() < 0.004:
                    base = random.choice([1, 2, 3, 4])
                self.set_frame("idle", base)
            yield

    # ------------------------------------------------------------------ behaviours
    def pick_target(self, dmin, dmax):
        x0, ymin, x1, floor = self.bounds()
        ang_x = random.choice([-1, 1])
        if self.x - dmax < x0:
            ang_x = 1
        elif self.x + dmax > x1:
            ang_x = -1
        tx = self.x + ang_x * random.uniform(dmin, dmax)
        if self.v_roam.get() and random.random() < 0.5:
            ty = random.uniform(ymin + 20 * self.Z, floor)
        else:
            ty = floor if random.random() < 0.8 else self.y
        return self.clamp_pos(tx, ty)

    def b_arrive(self):
        yield from self.sit_idle(1200)

    def b_idle(self):
        yield from self.sit_idle(random.uniform(3500, 9500))

    def b_wander(self):
        yield from self.leave_perch()
        legs = 2 if random.random() < 0.3 else 1
        for i in range(legs):
            tx, ty = self.pick_target(120 * self.Z, 520 * self.Z)
            yield from self.travel(tx, ty, WALK_SPEED, sit_after=(i == legs - 1))
        if random.random() < 0.4:
            yield from self.sit_idle(1500)

    def b_zoomies(self):
        yield from self.leave_perch()
        yield from self.hold("sit", 4, 350)          # wide-eyed "wait for it..."
        self.spawn_fx("bang")
        self.turn_to(self.x + random.choice([-1, 1]))
        yield from self.stand_up()
        for _ in range(random.randint(2, 4)):
            x0, ymin, x1, floor = self.bounds()
            far = x1 if self.x < (x0 + x1) / 2 else x0
            tx = clamp(far + random.uniform(-250, 250) * self.Z, x0, x1)
            ty = floor if random.random() < 0.6 else random.uniform(ymin, floor)
            yield from self.go((tx, ty), RUN_SPEED)
            if random.random() < 0.35:
                yield from self.jump_to(self.x + random.uniform(-90, 90) * self.Z, self.y, height=45)
        yield from self.sit_down()
        yield from self.sit_idle(1200)

    def b_hop(self):
        yield from self.leave_perch()
        tx, ty = self.pick_target(50 * self.Z, 220 * self.Z)
        yield from self.jump_to(tx, ty)
        yield from self.sit_down()

    def b_stretch(self):
        self.face = random.choice([-1, 1])
        yield from self.hold("stretch", 2, 350)
        yield from self.hold("stretch", 1, 900)
        yield from self.hold("stretch", 4, 900)
        self.posture = "sit"
        self.set_frame("idle", 1)
        yield from self.wait(300)

    def b_play(self):
        self.sleeping = False
        self.face = random.choice([-1, 1])
        self.posture = "lie"
        yield from self.hold("play", 1, 260)
        cur, total, t = 1, random.uniform(5000, 10000), 0.0
        while t < total:
            nxt = clamp(cur + random.choice([-1, 1, 1]), 1, 7)
            if cur == 7:
                nxt = 6
            if cur == 1:
                nxt = 2
            cur = nxt
            ms = random.uniform(170, 330)
            t += ms
            yield from self.hold("play", cur, ms)
        while cur > 1:
            cur -= 1
            yield from self.hold("play", cur, 160)
        self.posture = "stand"
        yield from self.sit_down()

    def b_nap(self):
        yield from self.leave_perch()
        x0, ymin, x1, floor = self.bounds()
        tx = clamp(self.x + random.uniform(-500, 500) * self.Z, x0, x1)
        if self.y < floor - 40 * self.Z:                     # hop down to the taskbar
            yield from self.jump_to(tx, floor)
            yield from self.sit_down()
        elif abs(tx - self.x) > 40 * self.Z or self.y < floor - 3 * self.Z:
            yield from self.travel(tx, floor, WALK_SPEED)
        elif self.posture != "sit":
            yield from self.sit_down()
        yield from self.sit_idle(random.uniform(800, 1800))
        # get comfy
        self.turn_to(self.x + random.choice([-1, 1]) * 10 * self.Z)
        yield from self.hold("stretch", 4, 1000)             # yawn
        yield from self.hold("stretch", 3, 600)              # lie down
        self.posture, self.sleeping = "lie", True
        self.can_interrupt = True                            # a very close, busy cursor can wake her
        cycle = [1, 2, 3, 4, 5, 6, 5, 4, 3, 2]
        total, t, zt, i = random.uniform(25000, 80000), 0.0, 0.0, 0
        while t < total:
            fr = cycle[i % len(cycle)]
            self.set_frame("sleep", fr)
            i += 1
            dwell, d = (950 if fr in (1, 6) else 520), 0.0      # linger at breath in / out
            while d < dwell:
                d += self.dt * 1000
                t += self.dt * 1000
                zt += self.dt * 1000
                if zt > 1900:
                    zt = 0
                    self.spawn_fx("z", dx=26, life=1.6)
                yield
        yield from self.wake_up()

    def b_sleep_here(self):
        """sleep at the current position or on the taskbar until woken"""
        self.sleep_lock = True
        self.v_sleep.set(self.sleep_on_taskbar)
        self.v_sleep_here.set(not self.sleep_on_taskbar)
        self.can_interrupt = False
        if self.sleep_on_taskbar:
            yield from self.leave_perch()
            x0, ymin, x1, floor = self.bounds()
            if self.y < floor - 40 * self.Z:                 # hop down onto the taskbar
                yield from self.jump_to(clamp(self.x, x0, x1), floor)
                yield from self.sit_down()
            elif self.y < floor - 3 * self.Z:
                yield from self.travel(self.x, floor, WALK_SPEED)
            elif self.posture != "sit":
                yield from self.sit_down()
        elif self.posture != "sit":
            yield from self.sit_down()
        yield from self.sit_idle(500)
        self.turn_to(self.x + random.choice([-1, 1]) * 10 * self.Z)
        yield from self.hold("stretch", 4, 1000)             # yawn
        yield from self.hold("stretch", 3, 600)              # lie down
        self.posture, self.sleeping = "lie", True
        cycle = [1, 2, 3, 4, 5, 6, 5, 4, 3, 2]
        zt, i = 0.0, 0
        while self.sleep_lock:
            fr = cycle[i % len(cycle)]
            self.set_frame("sleep", fr)
            i += 1
            dwell, d = (950 if fr in (1, 6) else 520), 0.0
            while d < dwell and self.sleep_lock:
                d += self.dt * 1000
                zt += self.dt * 1000
                if zt > 1900:
                    zt = 0
                    self.spawn_fx("z", dx=26, life=1.6)
                yield
        yield from self.wake_up()

    def wake_up(self):
        self.sleeping = False
        self.woke_at = time.time()
        yield from self.hold("stretch", 3, 450)
        yield from self.hold("stretch", 2, 450)
        yield from self.hold("stretch", 1, 800)
        yield from self.hold("stretch", 4, 900)
        self.posture = "sit"
        self.set_frame("idle", 1)
        yield from self.sit_idle(600)

    def b_come_here(self):
        yield from self.b_chase(max_s=10, force=True)

    def b_chase(self, max_s=18.0, force=False):
        """run after the mouse cursor (any monitor), stalk it, pounce near it - never sit on top of it"""
        Z = self.Z
        self.last_chase = time.time()
        yield from self.leave_perch()
        if self.sleeping:
            yield from self.wake_up()
        self.spawn_fx("bang")
        yield from self.hold("sit", 4, 350)
        self.turn_to(self.mpos[0])
        yield from self.stand_up()

        def tgt():
            return self.mpos[0] - self.chase_side * 75 * Z, self.mpos[1] + 38 * Z

        def near():
            return self.distance_to_cursor() < 120 * Z

        def spd():
            return RUN_SPEED if self.distance_to_cursor() > 320 * Z else 125

        t0, stuck = time.time(), 0
        while time.time() - t0 < max_s:
            yield                                           # always yield at least once per loop
            if not force and not self.v_chase.get():
                break
            if not force and time.time() - self.mouse_moved_at > 6.0:
                break                                       # cursor stopped: lose interest
            if abs(self.mpos[0] - self.x) > 90 * Z:         # which side she approaches from (with hysteresis)
                self.chase_side = 1 if self.x < self.mpos[0] else -1
            if not near():
                yield from self.go(tgt, spd, until=near, allow_screen=True)
                if not near():
                    stuck += 1                              # cursor somewhere she cannot stand
                    if stuck > 20:
                        break
                continue
            stuck = 0
            # stalk: crouch + wiggle, then maybe pounce
            self.turn_to(self.mpos[0])
            self.posture = "lie"
            yield from self.hold("play", 1, random.uniform(450, 1100))
            if self.distance_to_cursor() > 200 * Z:
                self.posture = "stand"
                continue
            if random.random() < 0.75:
                self.posture = "stand"
                yield from self.jump_to(
                    self.mpos[0] - self.chase_side * 55 * Z,
                    self.mpos[1] + 38 * Z,
                    height=48,
                    allow_screen=True,
                )
            else:
                self.posture = "stand"
                yield from self.sit_idle(900)
                yield from self.stand_up()
        self.last_chase = time.time()
        if not self.v_roam.get():
            self.parked = True
        yield from self.sit_down()
        yield from self.sit_idle(1000)

    def b_follow(self):
        """best-friend mode: she stays close to the cursor and sits to watch when you stop"""
        Z = self.Z
        yield from self.leave_perch()
        if self.sleeping:
            yield from self.wake_up()

        def near():
            return self.distance_to_cursor() < 150 * Z

        def tgt():
            return self.mpos[0] - self.chase_side * 90 * Z, self.mpos[1] + 38 * Z

        def spd():
            d = self.distance_to_cursor()
            return RUN_SPEED if d > 380 * Z else (135 if d > 230 * Z else 90)

        while self.v_follow.get():
            yield
            if abs(self.mpos[0] - self.x) > 110 * Z:
                self.chase_side = 1 if self.x < self.mpos[0] else -1
            if self.distance_to_cursor() > 230 * Z:
                self.turn_to(self.mpos[0])
                yield from self.stand_up()
                yield from self.go(tgt, spd, until=near, allow_screen=True)
                if self.distance_to_cursor() > 230 * Z:
                    yield from self.sit_idle(300)
            else:
                yield from self.sit_idle(350)

    # ------------------------------------------------------------------ windows (perching)
    def perch_rect(self):
        return win_rect(self.perch[0]) if self.perch else None

    def perch_candidates(self):
        Z, out = self.Z, []
        wins = list_windows(self.hwnd)
        for i, (h, l, t, r, b) in enumerate(wins):
            m = self.mon_at((l + r) / 2, t)
            if t - self.CH < m[1] + 4 * Z or t > m[3] - 70 * Z or r - l < 260 * Z:
                continue                                    # no head-room / too low / too narrow
            cx = (l + r) // 2
            if any(l2 <= cx <= r2 and t2 <= t + 3 <= b2 for (_, l2, t2, r2, b2) in wins[:i]):
                continue                                    # top edge hidden behind another window
            out.append((h, l, t, r, b))
        return out

    def carry_perch(self):
        """ride the window she is sitting on; fall if it closes / minimises / maximises"""
        p = self.perch
        if not p:
            return
        rc = win_rect(p[0])
        if rc is None or not self.v_roam.get() or not self.v_perch.get() or self.dragging:
            self.perch = None
            if not self.dragging:
                self.pending = self.b_fall
            return
        self.x += rc[0] - p[1]
        p[1], p[2] = rc[0], rc[1]
        if self.posture != "air":
            self.y = rc[1] + 2 * self.Z
            self.x = clamp(self.x, rc[0] + 25 * self.Z, rc[2] - 25 * self.Z)

    def leave_perch(self):
        if not self.perch:
            return
        Z = self.Z
        self.perch = None
        x0, ymin, x1, floor = self.bounds()
        d = random.choice([-1, 1])
        yield from self.jump_to(clamp(self.x + d * random.uniform(60, 200) * Z, x0, x1), floor, height=28)

    def b_fall(self):
        self.perch = None
        self.can_interrupt = False
        self.spawn_fx("bang")
        yield from self.fall_to_floor()
        yield from self.sit_down()
        yield from self.sit_idle(1200)

    def b_perch(self):
        """walk to a window, jump onto its title bar and hang out up there"""
        Z = self.Z
        cands = self.perch_candidates()
        if not cands:
            yield from self.b_wander()
            return
        yield from self.leave_perch()
        h, l, t, r, b = random.choice(cands)
        margin = min(70 * Z, (r - l) / 4)
        tx = random.uniform(l + margin, r - margin)
        x0, ymin, x1, floor = self.bounds()
        near_x, _ = self.clamp_pos(tx + random.choice([-1, 1]) * random.uniform(40, 110) * Z, self.y)
        if abs(near_x - self.x) > 30 * Z:
            yield from self.travel(near_x, self.y, WALK_SPEED, sit_after=False)
        rc = win_rect(h)
        if rc is None:
            return
        l, t, r, b = rc
        tx = clamp(tx, l + margin, r - margin)
        ty = t + 2 * Z
        self.can_interrupt = False
        yield from self.jump_to(tx, ty, height=max(50, (self.y - ty) / Z + 45))
        rc = win_rect(h)
        if rc is None or abs(self.y - (rc[1] + 2 * Z)) > 12 * Z or not (rc[0] - 20 * Z <= self.x <= rc[2] + 20 * Z):
            yield from self.fall_to_floor()                # window moved while she was in the air
            return
        self.perch = [h, rc[0], rc[1]]
        yield from self.sit_down()
        yield from self.b_perch_stay()

    def b_perch_stay(self):
        Z = self.Z
        self.can_interrupt = True
        total, t = random.uniform(6000, 16000), 0.0
        while self.perch and t < total:
            roll = random.random()
            if roll < 0.55:
                ms = random.uniform(2000, 5000)
                yield from self.sit_idle(ms)
                t += ms
            elif roll < 0.85:
                rc = self.perch_rect()
                if rc is None:
                    break
                off = random.uniform(40 * Z, max(41 * Z, (rc[2] - rc[0]) - 40 * Z))

                def tgt(off=off):
                    q = self.perch_rect()
                    return (q[0] + off, q[1] + 2 * Z) if q else (self.x, self.y)
                self.turn_to(tgt()[0])
                yield from self.stand_up()
                yield from self.go(tgt, WALK_SPEED)
                yield from self.sit_down()
                t += 3500
            else:
                yield from self.b_stretch()
                t += 3500

    def b_perch_leave(self):
        self.can_interrupt = False
        yield from self.leave_perch()
        yield from self.sit_down()
        yield from self.sit_idle(800)

    # ------------------------------------------------------------------ mouse attention
    def watch_mouse(self, wall):
        """notice a busy cursor and react right away (not only when the current activity ends)"""
        Z = self.Z
        if self.mspeed > 140 * Z:
            self.mouse_active += self.dt
        else:
            self.mouse_active = max(0.0, self.mouse_active - 2 * self.dt)
        if (not self.v_chase.get() or self.v_follow.get()
                or self.pending is not None or self.dragging
                or self.hidden or not self.can_interrupt or self.mouse_active < 0.35):
            return
        if wall - self.last_chase < CHASE_COOLDOWN:
            return
        if self.sleeping and (self.distance_to_cursor() > 260 * Z or self.mouse_active < 0.7):
            return                                           # a napping cat only wakes for a very close cursor
        self.mouse_active = 0.0
        self.pending = self.b_chase

    def on_sleep_toggle(self, on_taskbar=True):
        selected = self.v_sleep if on_taskbar else self.v_sleep_here
        other = self.v_sleep_here if on_taskbar else self.v_sleep
        if selected.get():
            other.set(False)
            self.sleep_on_taskbar = on_taskbar
            self.go_do(self.b_sleep_here)
        else:
            if not other.get():
                self.sleep_lock = False
                self.sleep_on_taskbar = False
                self.go_do(self.r_wake_and_greet if self.sleeping else self.b_idle)

    def on_follow_toggle(self):
        self.save_settings()
        if self.v_follow.get():
            self.parked = False
            self.go_do(self.b_follow)
        else:
            self.parked = True

    def on_startup_toggle(self):
        enabled = self.v_startup.get()
        try:
            set_startup_enabled(enabled)
        except OSError as exc:
            self.v_startup.set(not enabled)
            log_error()
            messagebox.showerror("Startup setting failed", str(exc), parent=self.root)

    def on_low_end_toggle(self):
        enabled = self.v_low_end.get()
        set_low_priority(enabled)
        if enabled:
            self.perch = None
            trim_own_memory()
            self.say("Low-End Mode ON!", 2.5)
        else:
            self.say("Normal Mode ON!", 2.5)
        self.save_settings()

    def trigger_memory_clean(self, manual=False):
        if self._mem_cleaning:
            return
        self._mem_cleaning = True
        if manual:
            self.say("Cleaning RAM...", 2.0)

        def worker():
            freed_mb, after_pct = clean_system_memory()
            def done():
                self._mem_cleaning = False
                if manual or self.v_talk.get():
                    if freed_mb >= 10:
                        self.say(f"Cleared {int(round(freed_mb))} MB!\nRAM: {after_pct}%", 4.0)
                    else:
                        self.say(f"RAM clean!\n({after_pct}% used)", 3.5)
            try:
                self.root.after(0, done)
            except tk.TclError:
                self._mem_cleaning = False

        threading.Thread(target=worker, daemon=True).start()

    def save_settings(self):
        store_settings({"chase": bool(self.v_chase.get()), "roam": bool(self.v_roam.get()),
                        "follow": bool(self.v_follow.get()), "perch": bool(self.v_perch.get()),
                        "talk": bool(self.v_talk.get()), "break": bool(self.v_break.get()),
                        "low_end": bool(self.v_low_end.get()),
                        "mem_clean_min": int(self.v_mem_clean_min.get()),
                        "size": int(self.v_size.get())})

    # ------------------------------------------------------------------ extras
    def say(self, text, secs=4.0):
        for i in self.bubble:
            self.canvas.delete(i)
        Z = self.Z
        label = self.canvas.create_text(self.W // 2, 4 * Z, anchor="n", text=text, fill="#3a2a1a",
                                        font=("Segoe UI", -11 * Z, "bold"), width=self.W - 12 * Z,
                                        justify="center")
        bbox = self.canvas.bbox(label)
        if not bbox:
            self.canvas.delete(label)
            self.bubble, self.say_until = (), 0.0
            return
        l, t, r, b = bbox
        box = self.canvas.create_rectangle(l - 4 * Z, t - 2 * Z, r + 4 * Z, b + 2 * Z,
                                           fill="#fff8dc", outline="#3a2a1a", width=Z)
        self.canvas.tag_raise(label, box)
        self.bubble, self.say_until = (box, label), time.time() + secs

    def extras(self, now):
        if self.bubble and now > self.say_until:
            for i in self.bubble:
                self.canvas.delete(i)
            self.bubble = ()
        if self.v_low_end.get() and now > self.next_mem_trim:
            self.next_mem_trim = now + 60
            trim_own_memory()
        if self.v_mem_clean_min.get() > 0 and self.next_mem_clean and now > self.next_mem_clean:
            self.next_mem_clean = now + self.v_mem_clean_min.get() * 60
            self.trigger_memory_clean(manual=False)
        if self.focus_end and now > self.focus_end:
            self.focus_end = 0.0
            self.say("Time's up!", 15)
            self.root.bell()
            if not self.sleep_lock:
                self.go_do(self.b_dance)
        elif self.v_break.get() and now > self.next_break:
            self.next_break = now + 1800
            self.say("Watura bonna!\nNagitinna", 12)
        elif self.v_talk.get() and now > self.next_chat and not self.bubble:
            self.next_chat = now + random.uniform(180, 420)
            if self.sleeping:
                return
            hungry = now - self.fed_at > 5400
            self.say("Badagini... fish?" if hungry else
                     random.choice(["Meow!", "Purr...", "Mata adarei da?", "Lassana davasak!"]))

    def start_focus(self, mins):
        self.focus_end = time.time() + mins * 60 if mins else 0.0
        self.say(f"{mins} min. Wada karamu!" if mins else "Timer off")

    def on_break_toggle(self):
        self.next_break = time.time() + 1800
        self.save_settings()

    def resize(self):
        cw, ch = self.base
        Z, self.scale = self.Z, self.v_size.get() / 100
        self.CW, self.CH = round(cw * Z * self.scale), round(ch * Z * self.scale)
        self.W, self.H = max(self.CW, cw * Z), self.CH + self.PAD + self.FOOT
        self._load_images()
        self.canvas.config(width=self.W, height=self.H)
        self.root.geometry(f"{self.W}x{self.H}")
        self._shown = self._item_y = self._geo = None
        self.save_settings()

    def b_eat(self):
        self.fed_at = time.time()
        yield from self.sit_down()
        for _ in range(3):
            self.say("Nyam nyam!", 1.2)
            yield from self.hold("play", 1, 300)
            yield from self.hold("sit", 4, 300)
        self.say("Thank you!")
        for dx in (-14, 0, 14):
            self.spawn_fx("heart", dx=dx)
            yield from self.wait(250)
        yield from self.sit_idle(1000)

    def b_dance(self):
        yield from self.stand_up()
        x0 = self.x
        for i in range(6):
            self.face = 1 if i % 2 else -1
            self.spawn_fx("heart", dx=random.randint(-14, 14))
            yield from self.jump_to(x0 + self.face * 25 * self.Z, self.y, height=30,
                                    crouch_ms=80, allow_screen=True)
        yield from self.sit_down()

    # ------------------------------------------------------------------ reactions
    def r_click(self):
        """happy reaction to a click"""
        if self.posture == "lie":
            self.posture = "stand"
        roll = random.random()
        if roll < 0.45:                                       # purr
            yield from self.sit_down()
            self.set_frame("idle", 7)
            for k in range(3):
                self.spawn_fx("heart", dx=random.randint(-14, 14))
                yield from self.wait(520)
            yield from self.sit_idle(500)
        elif roll < 0.72:                                     # happy hop
            self.spawn_fx("heart")
            yield from self.jump_to(self.x, self.y, height=34, crouch_ms=120)
            yield from self.sit_down()
            self.set_frame("idle", 7)
            yield from self.wait(700)
        elif roll < 0.86:                                     # startled dash away
            self.spawn_fx("bang")
            yield from self.hold("sit", 4, 250)
            d = random.choice([-1, 1])
            self.turn_to(self.x + d * 10 * self.Z)
            yield from self.stand_up()
            x0, ymin, x1, floor = self.bounds()
            yield from self.go((clamp(self.x + d * 320 * self.Z, x0, x1), self.y), RUN_SPEED)
            yield from self.sit_down()
            self.face = -d
            yield from self.sit_idle(1500)
        else:
            yield from self.b_play()

    def r_wake_and_greet(self):
        self.sleep_lock = False
        self.v_sleep.set(False)
        self.v_sleep_here.set(False)
        self.sleep_on_taskbar = False
        self.spawn_fx("bang")
        yield from self.wake_up()
        self.spawn_fx("heart")
        yield from self.sit_idle(1200)

    def b_grabbed(self):
        """picked up by the scruff"""
        self.perch = None
        self.posture = "air"
        self.speed = 0.0
        self.set_frame("jump", 2)
        while self.dragging:
            if IS_WIN:
                try:
                    # Safety: if Windows dropped the mouse-up event, end drag cleanly
                    if not (ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000):
                        self.dragging = False
                        self.press = None
                        self.parked = True
                        break
                    px, py = self.root.winfo_pointerxy()
                except Exception:
                    px, py = self.drag_pos
            else:
                px, py = self.drag_pos
            tx, ty = px + self.drag_off[0], py + self.drag_off[1]
            ox = self.x
            # Direct 1:1 follow so dragging never lags or feels stuck on Windows 10/11
            self.x, self.y = tx, ty
            vxd = (self.x - ox) / max(self.dt, 0.001)
            if abs(self.x - ox) > 0.6 * self.Z:
                self.face = 1 if self.x > ox else -1
            self.set_frame("jump", 3 if abs(vxd) > 180 * self.Z else 2)    # swings when moved fast
            yield
        l, t, r, b = self.bounds()
        self.x = clamp(self.x, l, r)
        self.y = clamp(self.y, t, b)
        yield from self.sit_down()
        if self.sleep_lock:                                  # dropped her somewhere: she just goes back to sleep there
            yield from self.b_sleep_here()
            return
        self.spawn_fx("bang")
        yield from self.sit_idle(1500)

    # ------------------------------------------------------------------ the cat's "brain"
    def _pick(self, name, factory):
        self.cur_name = name
        self.can_interrupt = name in ("idle", "wander", "play", "parked")
        return factory()

    def think(self):
        now = time.time()
        if self.sleep_lock:
            return self._pick("sleep", self.b_sleep_here)
        if self.perch:                                       # already up on a window
            if random.random() < 0.7:
                return self._pick("perch_stay", self.b_perch_stay)
            return self._pick("perch_leave", self.b_perch_leave)
        if self.v_follow.get():
            return self._pick("follow", self.b_follow)
        if self.parked:
            return self._pick("parked", self.b_idle)
        awake = now - self.woke_at
        sleepy = clamp((awake - 150) / 360.0, 0.0, 1.0)
        if now - self.mouse_moved_at > 90:                    # you left -> she dozes off
            sleepy = max(sleepy, 0.7)
        hr = time.localtime().tm_hour
        if hr >= 23 or hr < 6:                                # night owl? no - sleepy cat
            sleepy = max(sleepy, 0.3)
        near_active = self.mspeed > 150 * self.Z and self.distance_to_cursor() < 1800 * self.Z
        chase_w = 0
        if self.v_chase.get() and now - self.last_chase > CHASE_COOLDOWN:
            chase_w = 16 if near_active else (2.5 if now - self.mouse_moved_at < 10 else 0)
        perch_w = 7 if (self.v_perch.get() and self.v_roam.get() and IS_WIN and not self.v_low_end.get()) else 0
        opts = [("idle", self.b_idle, 20), ("wander", self.b_wander, 26), ("zoomies", self.b_zoomies, 4),
                ("hop", self.b_hop, 6), ("stretch", self.b_stretch, 6), ("play", self.b_play, 8),
                ("nap", self.b_nap, 2 + 45 * sleepy), ("chase", self.b_chase, chase_w),
                ("perch", self.b_perch, perch_w)]
        opts = [(n, f, w * (0.35 if n == self.last_name else 1.0)) for n, f, w in opts if w > 0]
        pick = random.uniform(0, sum(w for _, _, w in opts))
        for n, f, w in opts:
            pick -= w
            if pick <= 0:
                self.last_name = n
                return self._pick(n, f)
        self.last_name = "idle"
        return self._pick("idle", self.b_idle)


_MUTEX = None


def already_running():
    """single-instance guard: a second launch quietly exits instead of adding a second cat"""
    global _MUTEX
    if not IS_WIN:
        return False
    try:
        k = ctypes.windll.kernel32
        _MUTEX = k.CreateMutexW(None, False, "Local\\DesktopPet_v1")
        return k.GetLastError() == 183          # ERROR_ALREADY_EXISTS
    except Exception:
        return False


def main():
    if already_running():
        return
    enable_dpi_awareness()
    setup_win32()
    floor_only = "--floor-only" in sys.argv
    root = tk.Tk()
    pet = Pet(root, floor_only=floor_only)
    pet.run()


if __name__ == "__main__":
    main()
