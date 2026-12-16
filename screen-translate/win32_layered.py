# -*- coding: utf-8 -*-
"""Win32 分层窗口封装：用 PIL 渲染图片，以 UpdateLayeredWindow 显示。
零 GUI 框架依赖，适合做无边框置顶的悬浮窗与全屏选区遮罩。"""
import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ---- 常量 ----
WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_TIMER = 0x0113
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_MBUTTONDOWN = 0x0207
WM_MOUSEMOVE = 0x0200
WM_KEYDOWN = 0x0100
WM_NCHITTEST = 0x0084

HTCLIENT = 1
HTTRANSPARENT = -1

AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
DIB_RGB_COLORS = 0
BI_RGB = 0
ULW_ALPHA = 0x00000002
PM_REMOVE = 0x0001

SW_SHOW = 5
SW_HIDE = 0
HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_SHOWWINDOW = 0x0040

# ---- 结构 ----
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                             ctypes.c_size_t, ctypes.c_ssize_t)


class WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", ctypes.c_void_p),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER),
                ("bmiColors", wintypes.DWORD * 3)]


# ---- 函数原型 ----
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                  ctypes.c_size_t, ctypes.c_ssize_t]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.UINT]
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
    ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
    wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND,
                                wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.UINT, wintypes.LPVOID]
user32.SetTimer.restype = ctypes.c_uint
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP

kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
kernel32.RtlMoveMemory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]

_class_counter = [0]
# 必须持有 WNDPROC 回调引用，否则被 GC 回收会导致访问冲突崩溃
_callbacks = []


def _loword(v):
    return v & 0xFFFF


def _hiword(v):
    return (v >> 16) & 0xFFFF


def make_class_name(prefix="Layered"):
    _class_counter[0] += 1
    return "%s_%d_%d" % (prefix, kernel32.GetCurrentProcessId(), _class_counter[0])


def _safe_wndproc(wndproc):
    """包裹窗口过程：任何 Python 异常都不得穿透到 Win32 回调边界。
    异常穿透 ctypes 回调会导致整个进程崩溃退出，这是最常见的崩溃根因。"""
    def wrapper(hwnd, msg, wp, lp):
        try:
            return wndproc(hwnd, msg, wp, lp)
        except Exception:
            try:
                import traceback
                traceback.print_exc()
            except Exception:
                pass
            # 交还给系统默认处理，返回合法 LRESULT，绝不让异常越过回调边界
            try:
                return user32.DefWindowProcW(hwnd, msg, wp, lp)
            except Exception:
                return 0
    return wrapper


def register_class(name, wndproc, cursor=None):
    wc = WNDCLASS()
    wc.style = 0
    cb = WNDPROC(_safe_wndproc(wndproc))
    _callbacks.append(cb)
    wc.lpfnWndProc = cb
    wc.cbClsExtra = 0
    wc.cbWndExtra = 0
    wc.hInstance = kernel32.GetModuleHandleW(None)
    wc.hIcon = None
    wc.hCursor = cursor
    wc.hbrBackground = None
    wc.lpszMenuName = None
    wc.lpszClassName = name
    atom = user32.RegisterClassW(ctypes.byref(wc))
    if not atom:
        err = ctypes.get_last_error()
        # 类已存在时忽略
        if err != 1410:
            raise ctypes.WinError(err)
    return atom


def create_layered_window(class_name, title="", ex_style=WS_EX_LAYERED,
                          x=0, y=0, w=1, h=1, wndproc=None):
    if wndproc is None:
        def wndproc_default(hwnd, msg, wp, lp):
            return user32.DefWindowProcW(hwnd, msg, wp, lp)
        wndproc = wndproc_default
    register_class(class_name, wndproc)
    hwnd = user32.CreateWindowExW(
        ex_style | WS_EX_TOPMOST, class_name, title, WS_POPUP,
        x, y, w, h, None, None, kernel32.GetModuleHandleW(None), None,
    )
    if not hwnd:
        raise ctypes.WinError(ctypes.get_last_error())
    return hwnd


# 每个窗口缓存一套 DC/DIB，高频刷新（框选拖拽）时避免反复创建销毁 GDI 对象
_dc_cache = {}   # hwnd -> dict(mem_dc, hbmp, old, pbits, w, h, buf)


def _release_dc_cache(hwnd):
    entry = _dc_cache.pop(hwnd, None)
    if not entry:
        return
    try:
        if entry["old"]:
            gdi32.SelectObject(entry["mem_dc"], entry["old"])
        if entry["hbmp"]:
            gdi32.DeleteObject(entry["hbmp"])
        if entry["mem_dc"]:
            gdi32.DeleteObject(entry["mem_dc"])
    except Exception:
        pass


def show_pil(hwnd, img, x, y, alpha=255, activate=False):
    """把 PIL.Image(RGBA) 显示到分层窗口的 (x,y) 屏幕位置。
    同一 hwnd+尺寸复用 DC/DIB，只在像素变化时更新，显著降低高频刷新开销。"""
    img = img.convert("RGBA")
    w, h = img.size
    # RGBA -> BGRA：用 split/merge；随后写入复用的缓冲区
    r, g, b, a = img.split()
    bgra = Image.merge("RGBA", (b, g, r, a))
    data = bgra.tobytes()

    entry = _dc_cache.get(hwnd)
    if entry is None or entry["w"] != w or entry["h"] != h:
        _release_dc_cache(hwnd)
        screen_dc = user32.GetDC(0)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bi = BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = w
        bi.bmiHeader.biHeight = -h  # top-down
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = BI_RGB
        pbits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(screen_dc, ctypes.byref(bi), DIB_RGB_COLORS,
                                      ctypes.byref(pbits), None, 0)
        old = gdi32.SelectObject(mem_dc, hbmp) if hbmp else None
        user32.ReleaseDC(0, screen_dc)
        entry = {"mem_dc": mem_dc, "hbmp": hbmp, "old": old,
                 "pbits": pbits, "w": w, "h": h, "buf": None}
        _dc_cache[hwnd] = entry

    # 复用 ctypes 缓冲区，避免每帧 create_string_buffer 分配内存
    buf = entry["buf"]
    if buf is None or len(buf) != len(data):
        buf = ctypes.create_string_buffer(len(data))
        entry["buf"] = buf
    buf.raw = data
    kernel32.RtlMoveMemory(entry["pbits"], buf, len(data))

    screen_dc = user32.GetDC(0)
    try:
        pt = wintypes.POINT(x, y)
        size = wintypes.SIZE(w, h)
        src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, alpha, AC_SRC_ALPHA)
        ok = user32.UpdateLayeredWindow(hwnd, screen_dc, ctypes.byref(pt),
                                        ctypes.byref(size), entry["mem_dc"],
                                        ctypes.byref(src), 0, ctypes.byref(blend),
                                        ULW_ALPHA)
    finally:
        user32.ReleaseDC(0, screen_dc)
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    user32.ShowWindow(hwnd, SW_SHOW)
    if activate:
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)


def show_bgra(hwnd, data, w, h, x, y, alpha=255, activate=False):
    """快速通道：直接显示 BGRA 字节数据，跳过 PIL 转换（供高频框选使用）。
    同样复用 hwnd 缓存的 DC/DIB。data 必须是长度为 w*h*4 的 bytes。"""
    entry = _dc_cache.get(hwnd)
    if entry is None or entry["w"] != w or entry["h"] != h:
        _release_dc_cache(hwnd)
        screen_dc = user32.GetDC(0)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bi = BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = w
        bi.bmiHeader.biHeight = -h
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = BI_RGB
        pbits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(screen_dc, ctypes.byref(bi), DIB_RGB_COLORS,
                                      ctypes.byref(pbits), None, 0)
        old = gdi32.SelectObject(mem_dc, hbmp) if hbmp else None
        user32.ReleaseDC(0, screen_dc)
        entry = {"mem_dc": mem_dc, "hbmp": hbmp, "old": old,
                 "pbits": pbits, "w": w, "h": h, "buf": None}
        _dc_cache[hwnd] = entry
    buf = entry["buf"]
    if buf is None or len(buf) < len(data):
        buf = ctypes.create_string_buffer(len(data))
        entry["buf"] = buf
    ctypes.memmove(buf, data, len(data))
    kernel32.RtlMoveMemory(entry["pbits"], buf, len(data))
    screen_dc = user32.GetDC(0)
    try:
        pt = wintypes.POINT(x, y)
        size = wintypes.SIZE(w, h)
        src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, alpha, AC_SRC_ALPHA)
        ok = user32.UpdateLayeredWindow(hwnd, screen_dc, ctypes.byref(pt),
                                        ctypes.byref(size), entry["mem_dc"],
                                        ctypes.byref(src), 0, ctypes.byref(blend),
                                        ULW_ALPHA)
    finally:
        user32.ReleaseDC(0, screen_dc)
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    user32.ShowWindow(hwnd, SW_SHOW)
    if activate:
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)


def hide_window(hwnd):
    user32.ShowWindow(hwnd, SW_HIDE)


def destroy_window(hwnd):
    user32.DestroyWindow(hwnd)


def pump_messages(interval=0.008):
    """处理一轮消息，返回是否有消息。"""
    msg = MSG()
    got = False
    while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
        got = True
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    return got


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


# PIL 延迟导入（show_pil 内部需要）
from PIL import Image  # noqa: E402
