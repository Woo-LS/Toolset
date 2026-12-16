#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""图片压缩工具 · 桌面窗口版（DearPyGui）

依赖：pip install Pillow dearpygui
运行：python image_compressor_desktop.py
"""

import ctypes
import io
import os
import queue
import shutil
import sys
import threading
import zipfile
from ctypes import wintypes
from pathlib import Path

try:
    import dearpygui.dearpygui as dpg
    from PIL import Image, ImageOps
except ImportError as exc:
    print(f"缺少依赖：{exc}\n请运行：pip install Pillow dearpygui", file=sys.stderr)
    sys.exit(1)

# 打包成 exe 后 __file__ 指向临时解压目录，输出目录应放在 exe 旁边
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent

SUPPORTED = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
RESAMPLE_LANCZOS = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 3)
MEDIANCUT = getattr(getattr(Image, "Quantize", None), "MEDIANCUT", 0)
FASTOCTREE = getattr(getattr(Image, "Quantize", None), "FASTOCTREE", 2)
D_NONE = getattr(getattr(Image, "Dither", None), "NONE", 0)
D_FLOYD = getattr(getattr(Image, "Dither", None), "FLOYDSTEINBERG", 3)


# ---------- Windows 原生对话框与拖放（替代 DPG 内置对话框）----------
class _OpenFileNameW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND),
        ("hInstance", wintypes.HINSTANCE), ("lpstrFilter", wintypes.LPCWSTR),
        ("lpstrCustomFilter", wintypes.LPWSTR), ("nMaxCustFilter", wintypes.DWORD),
        ("nFilterIndex", wintypes.DWORD), ("lpstrFile", ctypes.c_void_p),
        ("nMaxFile", wintypes.DWORD), ("lpstrFileTitle", ctypes.c_void_p),
        ("nMaxFileTitle", wintypes.DWORD), ("lpstrInitialDir", wintypes.LPCWSTR),
        ("lpstrTitle", wintypes.LPCWSTR), ("Flags", wintypes.DWORD),
        ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD),
        ("lpstrDefExt", wintypes.LPCWSTR), ("lCustData", wintypes.LPARAM),
        ("lpfnHook", wintypes.LPVOID), ("lpTemplateName", wintypes.LPCWSTR),
        ("pvReserved", wintypes.LPVOID), ("dwReserved", wintypes.DWORD),
        ("FlagsEx", wintypes.DWORD),
    ]


class _BrowseInfoW(ctypes.Structure):
    _fields_ = [
        ("hwndOwner", wintypes.HWND),         ("pidlRoot", ctypes.c_void_p),
        ("pszDisplayName", ctypes.c_void_p), ("lpszTitle", wintypes.LPCWSTR),
        ("ulFlags", wintypes.UINT), ("lpfn", ctypes.c_void_p),
        ("lParam", wintypes.LPARAM), ("iImage", ctypes.c_int),
    ]


WIN = sys.platform == "win32"
if WIN:
    _u = ctypes.windll.user32
    _s = ctypes.windll.shell32
    _c = ctypes.windll.comdlg32
    _u.FindWindowW.restype = wintypes.HWND
    _u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    _u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _u.CallWindowProcW.restype = ctypes.c_ssize_t
    _u.CallWindowProcW.argtypes = [ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                   wintypes.WPARAM, wintypes.LPARAM]
    _s.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
    _s.DragQueryFileW.restype = wintypes.UINT
    _s.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    _s.DragFinish.argtypes = [wintypes.HANDLE]
    _c.GetOpenFileNameW.argtypes = [ctypes.POINTER(_OpenFileNameW)]
    _c.GetOpenFileNameW.restype = wintypes.BOOL
    _s.SHBrowseForFolderW.argtypes = [ctypes.POINTER(_BrowseInfoW)]
    _s.SHBrowseForFolderW.restype = ctypes.c_void_p
    _s.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
    _s.SHGetPathFromIDListW.restype = wintypes.BOOL
    ctypes.windll.ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]

    OFN_EXPLORER = 0x00080000
    OFN_ALLOWMULTISELECT = 0x00000200
    OFN_FILEMUSTEXIST = 0x00001000
    OFN_PATHMUSTEXIST = 0x00000800
    OFN_HIDEREADONLY = 0x00000004
    _IMG_FILTER = ("图片文件 (*.jpg;*.jpeg;*.png;*.webp;*.bmp;*.gif;*.tif;*.tiff)\0"
                   "*.jpg;*.jpeg;*.png;*.webp;*.bmp;*.gif;*.tif;*.tiff\0"
                   "所有文件 (*.*)\0*.*\0\0")

    def native_open_images(owner=0):
        """Windows 原生多选文件对话框，返回路径列表；取消返回空列表。"""
        buf = ctypes.create_unicode_buffer(65536)
        ofn = _OpenFileNameW()
        ofn.lStructSize = ctypes.sizeof(_OpenFileNameW)
        ofn.hwndOwner = owner
        ofn.lpstrFilter = _IMG_FILTER
        ofn.nFilterIndex = 1
        ofn.lpstrFile = ctypes.cast(buf, ctypes.c_void_p)
        ofn.nMaxFile = len(buf)
        ofn.lpstrTitle = "选择图片（可按住 Ctrl / Shift 多选）"
        ofn.Flags = OFN_EXPLORER | OFN_ALLOWMULTISELECT | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_HIDEREADONLY
        if not _c.GetOpenFileNameW(ctypes.byref(ofn)):
            return []
        # 注意：c_wchar_Array 的 buf[off] 只返回「单个字符」，并非从 off 起始的字符串。
        # 旧代码用 buf[off] 逐段读取，会把路径拆成一堆单字符，collect() 过滤后
        # 列表为空，表现为「点添加文件后什么都不显示」。必须用 wstring_at 按字节偏移读。
        base = ctypes.addressof(buf)
        step = ctypes.sizeof(ctypes.c_wchar)
        raw = ctypes.wstring_at(base)
        off = 0
        parts = []
        while True:
            seg = ctypes.wstring_at(base + off * step)
            if not seg:
                break
            parts.append(seg)
            off += len(seg) + 1
        if len(parts) == 1:
            return [raw]
        folder = parts[0]
        return [os.path.join(folder, p) for p in parts[1:]]

    def native_pick_folder(owner=0, title="选择文件夹"):
        """Windows 原生文件夹选择对话框，显示盘符树；取消返回空字符串。"""
        BIF_RETURNONLYFSDIRS = 0x00000001
        BIF_NEWDIALOGSTYLE = 0x00000040
        disp = ctypes.create_unicode_buffer(260)
        bi = _BrowseInfoW()
        bi.hwndOwner = owner
        bi.pszDisplayName = ctypes.cast(disp, ctypes.c_void_p)
        bi.lpszTitle = title
        bi.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE
        pidl = _s.SHBrowseForFolderW(ctypes.byref(bi))
        if not pidl:
            return ""
        path = ctypes.create_unicode_buffer(1024)
        _s.SHGetPathFromIDListW(pidl, path)
        ctypes.windll.ole32.CoTaskMemFree(pidl)
        return path.value


def human(size):
    if size < 1024:
        return f"{size} B"
    if size < 1024 ** 2:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 ** 2:.2f} MB"


def color_count(q):
    if q >= 100:
        return 0
    return max(16, round(16 + (q / 100) ** 2 * 240))


def collect(paths):
    files = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for f in sorted(p.iterdir()):
                if f.is_file() and f.suffix.lower() in SUPPORTED:
                    files.append(f)
        elif p.is_file() and p.suffix.lower() in SUPPORTED:
            files.append(p)
    return files


def resolve_format(fmt, src):
    if fmt != "auto":
        return fmt
    ext = src.suffix.lower().lstrip(".")
    return {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp"}.get(ext, "jpeg")


def unique_path(folder, name):
    out = folder / name
    if not out.exists():
        return out
    stem, ext = out.stem, out.suffix
    i = 2
    while True:
        cand = folder / f"{stem}_{i}{ext}"
        if not cand.exists():
            return cand
        i += 1


def compress_one(src, out_dir, fmt, quality, max_size, dither, auto_mode):
    fmt = resolve_format(fmt, src)
    with Image.open(src) as opened:
        im = ImageOps.exif_transpose(opened)
        im.load()
        animated = getattr(im, "n_frames", 1) > 1
        work = im.copy()

        if max_size and max(work.size) > max_size:
            work.thumbnail((max_size, max_size), RESAMPLE_LANCZOS)

        has_alpha = work.mode in ("RGBA", "LA") or (work.mode == "P" and "transparency" in work.info)
        candidates = []

        if fmt == "jpeg":
            if has_alpha:
                bg = Image.new("RGB", work.size, "white")
                rgba = work.convert("RGBA")
                bg.paste(rgba, mask=rgba.getchannel("A"))
                pic = bg
            else:
                pic = work.convert("RGB")
            buf = io.BytesIO()
            pic.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
            candidates.append((buf.getvalue(), "jpg"))

        elif fmt == "webp":
            buf = io.BytesIO()
            work.save(buf, "WEBP", quality=quality, method=6)
            candidates.append((buf.getvalue(), "webp"))

        else:
            buf = io.BytesIO()
            work.save(buf, "PNG", optimize=True)
            candidates.append((buf.getvalue(), "png"))
            n = color_count(quality)
            if n:
                for dm in ([D_FLOYD, D_NONE] if dither else [D_NONE]):
                    if has_alpha:
                        pic = work.convert("RGBA").quantize(colors=n, method=FASTOCTREE, dither=dm)
                    else:
                        pic = work.convert("RGB").quantize(colors=n, method=MEDIANCUT, dither=dm)
                    buf = io.BytesIO()
                    pic.save(buf, "PNG", optimize=True)
                    candidates.append((buf.getvalue(), "png"))

    data, ext = min(candidates, key=lambda c: len(c[0]))
    before = src.stat().st_size
    if auto_mode and fmt in ("jpeg", "png", "webp") and before <= len(data):
        dst = unique_path(out_dir, f"{src.stem}_compressed{src.suffix.lower()}")
        shutil.copyfile(src, dst)
    else:
        dst = unique_path(out_dir, f"{src.stem}_compressed.{ext}")
        dst.write_bytes(data)
    return dst, before, dst.stat().st_size, animated


class App:
    def __init__(self):
        self.files = []
        self.q = queue.Queue()
        self.drop_queue = queue.Queue()
        self.running = False
        self.logs = ["就绪。添加图片后点击「开始压缩」，或直接把图片拖进窗口。"]
        self._wndref = []
        self._old_proc = 0

        dpg.create_context()
        # 标题栏用 ASCII，避免 DPG 在部分 Windows 上标题中文显示为方块
        dpg.create_viewport(title="Image Compressor", width=1000, height=760,
                            min_width=820, min_height=600, clear_color=(245, 246, 250, 255))

        # 内置中文字体：DPG 字体路径不支持中文，exe 用临时目录(英文路径)，源码用系统字体
        if getattr(sys, "frozen", False):
            font_path = Path(getattr(sys, "_MEIPASS", "")) / "simhei.ttf"
        else:
            font_path = Path("C:/Windows/Fonts/simhei.ttf")
            if not font_path.exists():
                font_path = Path("C:/Windows/Fonts/msyh.ttc")
        self.font = None
        if font_path.exists():
            with dpg.font_registry():
                with dpg.font(str(font_path), 16) as f:
                    self.font = f
        dpg.setup_dearpygui()

        # 浅色 + 紫色主题，贴近网页版
        with dpg.theme() as theme:
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (245, 246, 250))
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (255, 255, 255))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (248, 249, 252))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered, (238, 238, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Button, (91, 91, 214))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (74, 74, 196))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (60, 60, 170))
                dpg.add_theme_color(dpg.mvThemeCol_Header, (238, 238, 255))
                dpg.add_theme_color(dpg.mvThemeCol_HeaderHovered, (222, 222, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (28, 32, 51))
                dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, (107, 114, 136))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (229, 232, 239))
                dpg.add_theme_color(dpg.mvThemeCol_Separator, (229, 232, 239))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, 6)
                dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, 8)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 8)
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1)
        dpg.bind_theme(theme)
        if self.font:
            dpg.bind_font(self.font)

        with dpg.window(tag="main", label="图片压缩工具", width=1000, height=760,
                        no_title_bar=True, no_move=True, no_resize=True, no_scrollbar=True):
            dpg.add_text("图片压缩工具", color=(91, 91, 214))
            dpg.add_text("批量压缩 · 格式转换 · 尺寸缩放 · 全程本地处理", color=(107, 114, 136))
            dpg.add_spacer(height=6)

            # 上方：设置卡片
            with dpg.child_window(height=190, border=True):
                dpg.add_text("压缩设置")
                with dpg.group(horizontal=True):
                    dpg.add_slider_int(tag="quality", label="压缩质量", min_value=10, max_value=100,
                                       default_value=75, width=240, callback=self.on_quality)
                    with dpg.group(horizontal=True):
                        for label, val in (("轻度 88%", 88), ("均衡 75%", 75), ("极限 50%", 50)):
                            dpg.add_button(label=label, width=82,
                                           callback=lambda s, a, v=val: dpg.set_value("quality", v))
                    dpg.add_combo(tag="fmt", label="输出格式",
                                  items=["保持原格式", "JPEG", "WebP", "PNG"],
                                  default_value="保持原格式", width=150)
                    dpg.add_input_text(tag="maxsize", label="最大边长", default_value="", hint="留空不限制", width=120)
                with dpg.group(horizontal=True):
                    dpg.add_checkbox(tag="dither", label="PNG 抖动优化（减少色块感）", default_value=True)
                    dpg.add_input_text(tag="outdir", label="输出目录",
                                       default_value=str(APP_DIR / "compressed"), width=330)
                    dpg.add_button(label="选择目录", callback=self.on_pick_dir, width=90)
                    dpg.add_button(label="打开输出目录", callback=self.on_open_dir, width=115)
                dpg.add_text("PNG 通过减少颜色数压缩；质量越低色数越少、体积越小", color=(107, 114, 136))

            dpg.add_spacer(height=6)

            # 中间：文件列表卡片
            with dpg.child_window(height=-1, border=True):
                dpg.add_text("图片列表")
                with dpg.group(horizontal=True):
                    dpg.add_button(label="添加文件", callback=self.on_add_files, width=105)
                    dpg.add_button(label="添加文件夹", callback=self.on_add_folder, width=105)
                    dpg.add_button(label="移除选中", callback=self.on_remove, width=100)
                    dpg.add_button(label="清空", callback=self.on_clear, width=60)
                    dpg.add_button(tag="run", label="开始压缩", callback=self.on_run, width=120)
                    dpg.add_button(label="打包为 ZIP", callback=self.on_zip, width=110)
                    dpg.add_progress_bar(tag="progress", default_value=0.0, width=120, overlay="就绪")
                dpg.add_listbox(tag="file_list", items=[], num_items=14, width=-1)
                dpg.add_text("提示：可直接把多张图片拖进窗口", color=(107, 114, 136))
                dpg.add_input_text(tag="log", multiline=True, readonly=True, width=-1, height=100,
                                   default_value="\n".join(self.logs))

        dpg.show_viewport()

        # 接管窗口的拖放消息，让多张图片可以直接拖进来
        if WIN:
            self._install_drop()

        # 只用一条轮询链：同时处理拖放与压缩消息。
        # 之前用 poll_drop / tick 两条独立的自调度链，会在公倍数帧互相覆盖，
        # 导致「完成」消息或拖入文件丢失（表现为第二次压缩失效、拖入无反应）。
        dpg.set_frame_callback(dpg.get_frame_count() + 6, self.poll)

    # ---------- 拖放 ----------
    def _install_drop(self):
        """子类化窗口过程接收 WM_DROPFILES，把拖入的文件路径放进队列。"""
        hwnd = _u.FindWindowW(None, "Image Compressor")
        if not hwnd:
            self.say("提示：未能启用拖拽，请用添加文件按钮。")
            return

        app = self

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                     wintypes.WPARAM, wintypes.LPARAM)

        @WNDPROC
        def hook(h, msg, wparam, lparam):
            if msg == 0x0233:  # WM_DROPFILES
                hd = wintypes.HANDLE(wparam)
                count = _s.DragQueryFileW(hd, 0xFFFFFFFF, None, 0)
                paths = []
                for i in range(count):
                    n = _s.DragQueryFileW(hd, i, None, 0)
                    b = ctypes.create_unicode_buffer(n + 1)
                    _s.DragQueryFileW(hd, i, b, n + 1)
                    paths.append(b.value)
                _s.DragFinish(hd)
                app.drop_queue.put(paths)
                return 0
            return _u.CallWindowProcW(app._old_proc, h, msg, wparam, lparam)

        _s.DragAcceptFiles(hwnd, True)
        self._old_proc = _u.GetWindowLongPtrW(hwnd, -4)
        ref = WNDPROC(hook)
        self._wndref.append(ref)  # 防止被垃圾回收
        _u.SetWindowLongPtrW(hwnd, -4, ctypes.cast(ref, ctypes.c_void_p).value)

    def poll(self):
        """唯一的周期性轮询：同时处理拖入文件与压缩消息。

        必须用单条链，绝不能拆成两条各自 set_frame_callback 自调度的链——
        DPG 的帧回调按帧号存槽，同帧会互相覆盖，导致消息丢失。
        """
        # 1) 拖入的图片
        try:
            while True:
                paths = self.drop_queue.get_nowait()
                if paths:
                    self.add_paths(paths)
        except queue.Empty:
            pass
        # 2) 压缩进度与结果
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                payload = msg[1] if len(msg) > 1 else None
                if kind == "log":
                    self.say(payload)
                elif kind == "progress":
                    done, total = payload
                    dpg.set_value("progress", done / max(total, 1))
                    dpg.configure_item("progress", overlay=f"{done} / {total}")
                elif kind == "done":
                    self.running = False
                    dpg.configure_item("run", enabled=True)
                    dpg.configure_item("progress", overlay="完成")
        except queue.Empty:
            pass
        dpg.set_frame_callback(dpg.get_frame_count() + 6, self.poll)

    # ---------- UI 回调 ----------
    def say(self, msg):
        self.logs.append(msg)
        if len(self.logs) > 200:
            self.logs.pop(0)
        dpg.set_value("log", "\n".join(self.logs))

    def refresh(self):
        dpg.configure_item("file_list", items=[f"{f.name}  ({human(f.stat().st_size)})" for f in self.files])

    def on_add_files(self, s, a, u=None):
        if not WIN:
            self.say("原生文件对话框仅支持 Windows。")
            return
        hwnd = _u.FindWindowW(None, "Image Compressor") or 0
        paths = native_open_images(hwnd)
        if paths:
            self.add_paths(paths)

    def on_add_folder(self, s, a, u=None):
        if not WIN:
            self.say("原生文件夹对话框仅支持 Windows。")
            return
        hwnd = _u.FindWindowW(None, "Image Compressor") or 0
        path = native_pick_folder(hwnd, "选择图片文件夹")
        if path:
            self.add_paths([path])

    def on_pick_dir(self, s, a, u=None):
        if not WIN:
            self.say("原生文件夹对话框仅支持 Windows。")
            return
        hwnd = _u.FindWindowW(None, "Image Compressor") or 0
        path = native_pick_folder(hwnd, "选择输出文件夹")
        if path:
            dpg.set_value("outdir", path)

    def add_paths(self, paths):
        new = collect(paths)
        known = {str(p) for p in self.files}
        added = 0
        for f in new:
            if str(f) not in known:
                self.files.append(f)
                known.add(str(f))
                added += 1
        self.refresh()
        self.say(f"已添加 {added} 张，共 {len(self.files)} 张。")

    def on_remove(self, s, a):
        sel = dpg.get_value("file_list")
        if not sel:
            return
        idxs = [i for i, f in enumerate(self.files)
                if f"{f.name}  ({human(f.stat().st_size)})" == sel]
        for i in reversed(idxs):
            del self.files[i]
        self.refresh()

    def on_clear(self, s, a):
        self.files = []
        self.refresh()
        self.say("列表已清空。")

    def on_open_dir(self, s, a, u=None):
        p = Path(dpg.get_value("outdir"))
        p.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(p))
        except AttributeError:
            import webbrowser
            webbrowser.open(str(p))

    def on_quality(self, s, a):
        pass  # 滑块值自动更新显示

    def on_zip(self, s, a):
        out = Path(dpg.get_value("outdir"))
        if not out.is_dir():
            self.say("输出目录不存在。")
            return
        images = [p for p in sorted(out.iterdir()) if p.is_file() and p.suffix.lower() in SUPPORTED]
        if not images:
            self.say("输出目录里没有图片。")
            return
        zpath = out / "compressed_images.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in images:
                zf.write(p, p.name)
        self.say(f"已打包 {len(images)} 张图片：{zpath}")

    def on_run(self, s, a):
        if self.running:
            return
        if not self.files:
            self.say("请先添加图片。")
            return
        raw = dpg.get_value("maxsize").strip()
        try:
            maxsize = int(raw) if raw else 0
            if maxsize < 0:
                raise ValueError
        except ValueError:
            self.say("最大边长必须是非负整数。")
            return
        fmt = ["auto", "jpeg", "webp", "png"][["保持原格式", "JPEG", "WebP", "PNG"].index(dpg.get_value("fmt"))]
        cfg = dict(files=list(self.files), fmt=fmt, quality=dpg.get_value("quality"),
                   maxsize=maxsize, dither=dpg.get_value("dither"), outdir=Path(dpg.get_value("outdir")))
        self.running = True
        dpg.configure_item("run", enabled=False)
        dpg.set_value("progress", 0.0)
        threading.Thread(target=self.worker, args=(cfg,), daemon=True).start()
        # 轮询由唯一的 poll 链负责，这里不再另起回调链

    # ---------- 后台与轮询 ----------
    def worker(self, cfg):
        out = cfg["outdir"]
        try:
            out.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            self.q.put(("log", f"无法创建输出目录：{exc}"))
            self.q.put(("done", None))
            return
        tb = ta = 0
        total = len(cfg["files"])
        for i, src in enumerate(cfg["files"], 1):
            try:
                dst, before, after, animated = compress_one(
                    src, out, cfg["fmt"], cfg["quality"], cfg["maxsize"],
                    cfg["dither"], cfg["fmt"] == "auto"
                )
                tb += before
                ta += after
                pct = (1 - after / before) * 100 if before else 0
                note = "（GIF 仅首帧）" if animated else ""
                self.q.put(("log", f"[{i}/{total}] {src.name}: {human(before)} → {human(after)} "
                                   f"{'↓' if pct >= 0 else '↑'}{abs(pct):.1f}% {note}"))
            except Exception as exc:
                self.q.put(("log", f"[{i}/{total}] {src.name}: 失败 - {exc}"))
            self.q.put(("progress", (i, total)))
        self.q.put(("log", f"\n完成：{human(tb)} → {human(ta)}，节省 {human(max(0, tb - ta))}"))
        self.q.put(("log", f"输出目录：{out}"))
        self.q.put(("done", None))

    def run(self):
        dpg.start_dearpygui()


if __name__ == "__main__":
    app = App()
    app.run()
    dpg.destroy_context()
