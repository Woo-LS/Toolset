# -*- coding: utf-8 -*-
"""屏幕翻译助手 —— 全局划词 / 屏幕框选 OCR，悬浮显示译文。
免费公共机翻（MyMemory 等），无需 API Key。"""
import ctypes
import json
import os
import queue
import sys
import threading
import time
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageFont, ImageGrab

import win32_layered as W
import ocr_engine
# translator_core 依赖 urllib/email 等较重标准库，延迟到首次翻译时导入，
# 加快程序启动（托盘与热键可更快就绪）。
Translator = None  # 首次翻译时加载


def _get_translator():
    global Translator, translator
    if Translator is None:
        from translator_core import Translator as _T
        Translator = _T
        translator = _T()
    return translator

# 单实例检测专用（带 last_error 支持）
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "translate_config.json")
SHOT_DIR = os.path.join(APP_DIR, "截图")

# ---------- 配置 ----------
DEFAULT_CONFIG = {
    "target": "中文",
    "hotkey_select": "ctrl+q",
    "hotkey_area": "ctrl+shift+s",
    "hotkey_shot": "ctrl+shift+a",
    "show_seconds": 12,
    "font_size": 20,
    "engines": ["mymemory", "bing", "youdao", "google"],
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


CFG = load_config()
translator = None  # 惰性初始化，首次翻译时由 _get_translator() 创建

# ---------- 线程模型 ----------
# 关键：所有窗口创建/绘制必须在主线程执行。keyboard 全局热键回调运行在
# keyboard 自己的回调线程里，若在该线程直接创建/操作 Win32 窗口，消息循环
# （主线程）无法处理其消息，会造成点击无响应、界面卡死乃至崩溃退出。
# 因此：热键回调只做取词/轻量操作并投递任务；网络翻译、OCR 在工作线程执行；
# 结果通过 ui_queue 交回主线程统一创建窗口与刷新画面。
ui_queue = queue.Queue()          # 工作线程 -> 主线程：UI 更新任务
work_queue = queue.Queue()        # 主线程 -> 工作线程：轻量后台任务
WORKER_COUNT = 2
translator_lock = threading.Lock()   # Translator 缓存非线程安全
ocr_lock = threading.Lock()          # OCR 引擎实例非线程安全

# ---------- 字体 ----------
FONT_PATH = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD_PATH = "C:/Windows/Fonts/msyhbd.ttc"


def font(size, bold=False):
    path = FONT_BOLD_PATH if bold else FONT_PATH
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


# ---------- 状态 ----------
state = {
    "popup_hwnd": None,
    "popup_img": None,
    "popup_pos": (0, 0),
    "popup_until": 0,
    "popup_locked": False,
    "selecting": False,
    "sel_start": None,
    "sel_end": None,
    "overlay_hwnd": None,
    "base_shot": None,
    "dimmed_base": None,
    "running": True,
    "busy": False,
    # 等待动画（翻译中 / 识别中）
    "loading": None,
    # 启动欢迎提示
    "toast_hwnd": None,
    "toast_until": 0,
    # 框选模式：ocr=框选翻译 / shot=截图翻译
    "select_mode": "ocr",
    # 热键设置面板
    "settings_hwnd": None,
    "settings_open": False,
    "recording": None,          # 正在录制的热键项
    "settings_msg": "",         # 面板上的提示信息
}

# 热键显示名
HOTKEY_LABELS = {
    "hotkey_select": ("划词翻译", "ctrl+q", "选中文字后按热键翻译"),
    "hotkey_area": ("屏幕框选", "ctrl+shift+s", "框选区域 OCR 翻译"),
    "hotkey_shot": ("截图翻译", "ctrl+shift+a", "截图保存并翻译图中文字"),
}
# 容易与其他软件冲突的组合，设置时给出提醒
COMMON_CONFLICTS = {
    "ctrl+q": "浏览器关闭窗口", "ctrl+w": "浏览器关闭标签",
    "ctrl+t": "浏览器新标签", "ctrl+n": "新建窗口",
    "ctrl+r": "浏览器刷新", "ctrl+p": "打印",
    "ctrl+s": "保存", "ctrl+shift+t": "浏览器重开标签",
    "alt+f4": "关闭窗口", "ctrl+shift+w": "关闭全部标签",
    "ctrl+shift+a": "部分软件的全选/截图快捷键",
}


# ---------- 悬浮窗绘制 ----------
def clean_text(text):
    """清洗 OCR/翻译文本：统一换行符、去除控制字符与零宽字符，避免乱码方块。"""
    s = str(text or "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    # 去掉会导致字体渲染成方块/错位的不可见控制字符（换行符除外）
    out = []
    for ch in s:
        o = ord(ch)
        if ch == "\n" or ch == "\t":
            out.append(ch)
        elif o < 32 or o == 127 or 0x200B <= o <= 0x200F or o == 0xFEFF:
            continue  # \x00 \x0b \x1b 零宽空格/BOM 等
        else:
            out.append(ch)
    return "".join(out)


def wrap_text(draw, text, fnt, max_width):
    """智能换行：英文/数字按单词边界断行，中文按字符断行，避免把英文单词劈开。"""
    import re
    lines = []
    for para in clean_text(text).split("\n"):
        if not para:
            lines.append("")
            continue
        # 切成"单词/标点块"与空白，英文按空格断词，中文逐字
        tokens = re.findall(r"[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*|\s+|[^\sA-Za-z0-9]", para)
        cur = ""
        for tok in tokens:
            if tok.isspace():
                # 空格：先暂存，只有当后面还能接上内容时才保留
                if cur and draw.textlength(cur + tok, font=fnt) <= max_width:
                    cur += tok
                continue
            trial = cur + tok
            if draw.textlength(trial, font=fnt) <= max_width or not cur:
                cur = trial
            else:
                lines.append(cur.rstrip())
                cur = tok
        if cur:
            lines.append(cur.rstrip())
    return lines


def render_popup(original, translated, engine_name="", error=None,
                 thumbnail=None, footer=None, waiting=False, phase=0):
    max_w = 520
    pad = 22
    fs = int(CFG.get("font_size", 20))
    f_orig = font(max(13, fs - 5))
    f_big = font(fs, bold=True)
    f_small = font(12)

    tmp = Image.new("RGBA", (10, 10))
    d = ImageDraw.Draw(tmp)
    orig_lines = wrap_text(d, "原文  " + (original or ""), f_orig, max_w - pad * 2)
    if error:
        trans_lines = wrap_text(d, "翻译失败：" + error, f_big, max_w - pad * 2)
    else:
        trans_lines = wrap_text(d, translated or "", f_big, max_w - pad * 2)

    # 缩略图等比缩放
    thumb = None
    if thumbnail is not None:
        try:
            tw, th = thumbnail.size
            ratio = min(1.0, (max_w - pad * 2) / tw, 150.0 / th)
            thumb = thumbnail.convert("RGBA").resize(
                (max(1, int(tw * ratio)), max(1, int(th * ratio))), Image.LANCZOS)
        except Exception:
            thumb = None
    thumb_h = thumb.height + 12 if thumb else 0

    line_h_orig = 22
    line_h_big = int(fs * 1.45)
    h = pad * 2 + 26 + len(orig_lines) * line_h_orig + 14 + \
        len(trans_lines) * line_h_big + thumb_h + (18 if waiting else 0) + 24
    h = max(120, h)
    w = max_w

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    # 卡片背景（圆角 + 阴影）
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ds = ImageDraw.Draw(shadow)
    ds.rounded_rectangle([4, 6, w - 4, h - 2], radius=18, fill=(20, 20, 50, 40))
    img.alpha_composite(shadow)
    dr.rounded_rectangle([2, 2, w - 4, h - 6], radius=18,
                         fill=(255, 255, 255, 250))
    dr.rounded_rectangle([2, 2, w - 4, h - 6], radius=18,
                         outline=(107, 91, 255, 255), width=2)
    # 顶部小标题栏
    dr.rounded_rectangle([2, 2, w - 4, 34], radius=16, fill=(238, 236, 255, 255))
    dr.rectangle([2, 20, w - 4, 34], fill=(238, 236, 255, 255))
    dr.text((pad, 9), "屏幕翻译", font=font(14, True), fill=(91, 91, 214, 255))
    tip = "处理中，请稍候…" if waiting else (
        "点击复制 · Esc 关闭" if not state["popup_locked"] else "已锁定 · 双击关闭")
    tw = dr.textlength(tip, font=f_small)
    dr.text((w - pad - tw, 11), tip, font=f_small, fill=(130, 132, 155, 255))

    y = 42
    for line in orig_lines:
        dr.text((pad, y), line, font=f_orig, fill=(110, 114, 140, 255))
        y += line_h_orig
    y += 8
    for line in trans_lines:
        if error:
            color = (214, 72, 62, 255)
        elif waiting:
            color = (107, 91, 255, 255)
        else:
            color = (28, 32, 51, 255)
        dr.text((pad, y), line, font=f_big, fill=color)
        y += line_h_big

    if waiting:
        # 简单的循环进度条，明确告诉用户"在干活"
        bar_x1, bar_x2 = pad, w - pad
        bar_y = y + 2
        dr.rounded_rectangle([bar_x1, bar_y, bar_x2, bar_y + 6], radius=3,
                             fill=(232, 229, 255, 255))
        seg = (bar_x2 - bar_x1) // 5
        pos = (phase % 8)
        start = bar_x1 + int((bar_x2 - bar_x1 - seg) * (pos / 7))
        dr.rounded_rectangle([start, bar_y, start + seg, bar_y + 6], radius=3,
                             fill=(107, 91, 255, 255))
        y += 18

    if thumb:
        y += 6
        dr.rounded_rectangle([pad - 2, y - 2, pad + thumb.width + 2,
                              y + thumb.height + 2], radius=6,
                             fill=(238, 236, 255, 255))
        img.alpha_composite(thumb, (pad, y))
        dr = ImageDraw.Draw(img)
        y += thumb.height + 6

    bottom = footer or (("由 " + engine_name + " 提供翻译")
                        if engine_name and not error else "")
    if bottom:
        dr.text((pad, h - 26), bottom, font=f_small, fill=(150, 152, 175, 255))
    return img


# ---------- 热键设置面板 ----------
def render_settings():
    """绘制热键设置面板，返回 (图片, 按钮区域字典)。
    按钮坐标是相对图片左上角的 (x1,y1,x2,y2)。"""
    w, h = 460, 360
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    # 阴影 + 卡片
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([4, 6, w - 4, h - 2], radius=18,
                                         fill=(20, 20, 50, 45))
    img.alpha_composite(sh)
    dr = ImageDraw.Draw(img)
    dr.rounded_rectangle([2, 2, w - 4, h - 6], radius=18,
                         fill=(255, 255, 255, 252), outline=(107, 91, 255, 255), width=2)
    # 标题栏
    dr.rounded_rectangle([2, 2, w - 4, 46], radius=16, fill=(107, 91, 255, 255))
    dr.rectangle([2, 30, w - 4, 46], fill=(107, 91, 255, 255))
    dr.text((20, 12), "热键设置", font=font(18, True), fill=(255, 255, 255, 255))
    tip = "Esc 关闭"
    tw = dr.textlength(tip, font=font(13))
    dr.text((w - 20 - tw, 15), tip, font=font(13), fill=(235, 232, 255, 255))

    pad = 20
    buttons = {}
    y = 66
    for key, (label, _default, desc) in HOTKEY_LABELS.items():
        # 行标签
        dr.text((pad, y + 8), label, font=font(16, True), fill=(40, 44, 70, 255))
        dr.text((pad, y + 32), desc, font=font(12), fill=(140, 144, 165, 255))
        # 热键按钮
        bx1, bx2 = 250, w - pad
        by1, by2 = y + 6, y + 44
        recording = state.get("recording") == key
        if recording:
            dr.rounded_rectangle([bx1, by1, bx2, by2], radius=10,
                                 fill=(107, 91, 255, 235))
            btext = "按下组合键…"
            bcolor = (255, 255, 255, 255)
        else:
            dr.rounded_rectangle([bx1, by1, bx2, by2], radius=10,
                                 fill=(240, 238, 255, 255), outline=(160, 150, 240, 255), width=1)
            btext = hotkey_display(CFG.get(key, ""))
            bcolor = (80, 72, 170, 255)
        bfont = font(15, True)
        btw = dr.textlength(btext, font=bfont)
        dr.text(((bx1 + bx2 - btw) / 2, by1 + 8), btext, font=bfont, fill=bcolor)
        buttons[key] = (bx1, by1, bx2, by2)
        y += 62

    # 分隔线
    dr.line([pad, y, w - pad, y], fill=(230, 228, 245, 255), width=1)
    y += 12
    # 提示信息（冲突警告 / 成功）
    msg = state.get("settings_msg", "")
    if msg:
        color = (200, 70, 60, 255) if ("冲突" in msg or "重复" in msg or "误触" in msg) else (60, 130, 95, 255)
        lines = wrap_text(dr, msg, font(13), w - pad * 2)
        for line in lines[:2]:
            dr.text((pad, y), line, font=font(13), fill=color)
            y += 18
    else:
        dr.text((pad, y), "点击热键按钮后按下新组合（含 Ctrl/Shift/Alt）", font=font(13),
                fill=(130, 132, 155, 255))
        y += 18
        dr.text((pad, y), "设置即时生效，无需重启", font=font(12),
                fill=(160, 162, 180, 255))
    # 恢复默认按钮
    rx1, ry1, rx2, ry2 = pad, h - 40, pad + 110, h - 14
    dr.rounded_rectangle([rx1, ry1, rx2, ry2], radius=8,
                         fill=(248, 247, 252, 255), outline=(200, 196, 225, 255), width=1)
    dr.text((rx1 + 18, ry1 + 5), "恢复默认", font=font(13), fill=(110, 108, 135, 255))
    buttons["reset"] = (rx1, ry1, rx2, ry2)
    return img, buttons


def place_settings():
    """主线程：创建/刷新热键设置面板，居中显示。"""
    img, buttons = render_settings()
    state["settings_buttons"] = buttons
    sw = W.user32.GetSystemMetrics(0)
    sh = W.user32.GetSystemMetrics(1)
    x = max(10, (sw - img.width) // 2)
    y = max(10, (sh - img.height) // 2)
    hwnd = state.get("settings_hwnd")
    if not hwnd:
        hwnd = W.create_layered_window("TransSettingsWin", "settings",
                                       wndproc=settings_wndproc)
        state["settings_hwnd"] = hwnd
    W.show_pil(hwnd, img, x, y)
    state["settings_pos"] = (x, y)
    state["settings_open"] = True


def settings_wndproc(hwnd, msg, wp, lp):
    if msg == W.WM_LBUTTONDOWN:
        # lParam 的 lp 不是可靠的客户区坐标：早期代码误把它当屏幕坐标
        # 又减了一次窗口位置，导致坐标变负、按钮永远点不中。
        # 直接用实时鼠标屏幕坐标减去面板位置，得到相对面板的客户区坐标。
        mx, my = get_cursor()
        ox, oy = state.get("settings_pos", (0, 0))
        cx, cy = mx - ox, my - oy
        for key, (x1, y1, x2, y2) in state.get("settings_buttons", {}).items():
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                ui_queue.put(("settings_click", key))
                return 0
        return 0
    if msg == W.WM_RBUTTONDOWN or msg == W.WM_KEYDOWN:
        ui_queue.put(("settings_close",))
        return 0
    return W.user32.DefWindowProcW(hwnd, msg, wp, lp)


def place_popup(original, translated, engine_name="", error=None, mouse=None,
                thumbnail=None, footer=None, waiting=False, phase=0):
    img = render_popup(original, translated, engine_name, error,
                       thumbnail=thumbnail, footer=footer,
                       waiting=waiting, phase=phase)
    sw = W.user32.GetSystemMetrics(0)
    sh = W.user32.GetSystemMetrics(1)
    if mouse is None:
        mouse = get_cursor()
    mx, my = mouse
    x = mx + 18
    y = my + 18
    if x + img.width > sw - 10:
        x = max(10, mx - img.width - 18)
    if y + img.height > sh - 10:
        y = max(10, sh - img.height - 12)
    state["popup_img"] = img
    state["popup_pos"] = (x, y)
    state["popup_until"] = time.time() + int(CFG.get("show_seconds", 12))
    hwnd = state.get("popup_hwnd")
    if not hwnd:
        hwnd = W.create_layered_window("TransPopupWin", "translation",
                                       wndproc=popup_wndproc)
        state["popup_hwnd"] = hwnd
    W.show_pil(hwnd, img, x, y)


def popup_wndproc(hwnd, msg, wp, lp):
    if msg == W.WM_LBUTTONDOWN:
        copy_result()
        return 0
    if msg == W.WM_LBUTTONDBLCLK:
        state["popup_locked"] = False
        W.hide_window(hwnd)
        return 0
    if msg == W.WM_RBUTTONDOWN:
        W.hide_window(hwnd)
        return 0
    return W.user32.DefWindowProcW(hwnd, msg, wp, lp)


def copy_result():
    txt = state.get("popup_text", "")
    if txt:
        try:
            import pyperclip
            pyperclip.copy(txt)
            flash_popup("已复制到剪贴板")
        except Exception:
            pass


def flash_popup(message):
    img = state.get("popup_img")
    if img is None:
        return
    hwnd = state.get("popup_hwnd")
    if not hwnd:
        return
    tmp = img.copy()
    d = ImageDraw.Draw(tmp)
    d.rounded_rectangle([10, tmp.height - 30, tmp.width - 10, tmp.height - 10],
                        radius=8, fill=(47, 158, 111, 230))
    tw = d.textlength(message, font=font(13))
    d.text(((tmp.width - tw) / 2, tmp.height - 28), message,
           font=font(13), fill=(255, 255, 255, 255))
    W.show_pil(hwnd, tmp, *state["popup_pos"])


def get_cursor():
    p = wintypes.POINT()
    W.user32.GetCursorPos(ctypes.byref(p))
    return (p.x, p.y)


# ---------- 取词翻译 ----------
def translate_and_show(text, source=None):
    """投递翻译任务到工作线程，绝不阻塞调用方（键盘回调/主线程）。"""
    text = (text or "").strip()
    if not text:
        return
    state["busy"] = True
    mouse = get_cursor()
    # 先给用户一个即时反馈，再投递后台任务（翻译最长可达数十秒）
    start_loading(text, "正在翻译", mouse)
    work_queue.put(("translate", text, source, mouse))


def _do_translate(text, source, mouse):
    """工作线程：执行网络翻译，完成后把显示任务投递回主线程。"""
    target = CFG.get("target", "中文")
    try:
        with translator_lock:
            out, engine = _get_translator().translate(
                text, target=target, source=source, engines=CFG.get("engines"))
    except Exception as e:
        out, engine = None, str(e)[:60]
    ui_queue.put(("popup", text, out or "", engine, None, mouse))
    state["busy"] = False


def hotkey_copy_selection():
    """全局热键：模拟 Ctrl+C 取选中文字，翻译后恢复剪贴板。"""
    if state.get("recording") or state.get("busy"):
        return
    try:
        import pyperclip
        import keyboard
        old = None
        try:
            old = pyperclip.paste()
        except Exception:
            pass
        # 先释放修饰键，避免热键组合干扰模拟按键
        for k in ("ctrl", "shift", "alt"):
            try:
                keyboard.release(k)
            except Exception:
                pass
        keyboard.press("ctrl")
        keyboard.press("c")
        time.sleep(0.08)
        keyboard.release("c")
        keyboard.release("ctrl")
        time.sleep(0.25)
        text = pyperclip.paste()
        # 恢复原剪贴板
        if old is not None:
            try:
                pyperclip.copy(old)
            except Exception:
                pass
        if text and text.strip():
            translate_and_show(text)
        else:
            flash_hint("请先选中文字，再按热键")
    except Exception as e:
        flash_hint("取词失败：" + str(e)[:40])


def flash_hint(msg):
    # 键盘回调线程不能直接操作窗口，投递到主线程 UI 队列
    ui_queue.put(("popup", "操作提示", msg, "", None, get_cursor()))


# ---------- 等待动画（翻译中 / 识别中） ----------
def start_loading(original, message, mouse=None):
    """任意线程调用：立刻显示"正在…"等待卡片，避免用户以为按了没反应。"""
    ui_queue.put(("loading", original, message, mouse if mouse else get_cursor()))


def _ui_start_loading(original, message, mouse):
    state["loading"] = {"original": original, "message": message,
                        "mouse": mouse, "phase": 0, "next": 0}
    _render_loading()


def _render_loading():
    ld = state.get("loading")
    if not ld:
        return
    phase = ld["phase"]
    place_popup(ld["original"], ld["message"] + "." * (phase % 4), "", None,
                ld["mouse"], waiting=True, phase=phase)
    ld["next"] = time.time() + 0.28


# ---------- 启动欢迎提示 ----------
def render_toast():
    """启动后显示一张可见的欢迎卡片，列出当前热键，几秒后自动消失。"""
    w, h = 430, 200
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([4, 6, w - 4, h - 2], radius=18,
                                         fill=(20, 20, 50, 45))
    img.alpha_composite(sh)
    dr = ImageDraw.Draw(img)
    dr.rounded_rectangle([2, 2, w - 4, h - 6], radius=18,
                         fill=(255, 255, 255, 252), outline=(107, 91, 255, 255), width=2)
    dr.rounded_rectangle([2, 2, w - 4, 46], radius=16, fill=(107, 91, 255, 255))
    dr.rectangle([2, 30, w - 4, 46], fill=(107, 91, 255, 255))
    dr.text((20, 12), "屏幕翻译助手已启动", font=font(18, True),
            fill=(255, 255, 255, 255))
    tw = dr.textlength("点击关闭", font=font(12))
    dr.text((w - 20 - tw, 16), "点击关闭", font=font(12), fill=(230, 227, 255, 255))

    rows = [
        ("划词翻译", hotkey_display(CFG.get("hotkey_select", "ctrl+q"))),
        ("屏幕框选", hotkey_display(CFG.get("hotkey_area", "ctrl+shift+s"))),
        ("截图翻译", hotkey_display(CFG.get("hotkey_shot", "ctrl+shift+a"))),
    ]
    y = 60
    for label, key in rows:
        dr.rounded_rectangle([20, y + 2, 24, y + 20], radius=4,
                             fill=(107, 91, 255, 255))
        dr.text((34, y), label, font=font(14), fill=(60, 64, 90, 255))
        kw = dr.textlength(key, font=font(14, True))
        dr.rounded_rectangle([w - 20 - kw - 16, y - 2, w - 20, y + 22], radius=6,
                             fill=(240, 238, 255, 255))
        dr.text((w - 20 - kw - 8, y), key, font=font(14, True),
                fill=(80, 72, 170, 255))
        y += 32
    dr.text((20, h - 30), "常驻系统托盘，右键图标可改热键 / 退出",
            font=font(12), fill=(140, 144, 165, 255))
    return img


def place_toast(seconds=7):
    """主线程：右下角显示欢迎卡片，到时自动隐藏。"""
    img = render_toast()
    sw = W.user32.GetSystemMetrics(0)
    sh = W.user32.GetSystemMetrics(1)
    x = max(10, sw - img.width - 24)
    y = max(10, sh - img.height - 72)
    hwnd = state.get("toast_hwnd")
    if not hwnd:
        hwnd = W.create_layered_window("TransToastWin", "toast",
                                       wndproc=toast_wndproc)
        state["toast_hwnd"] = hwnd
    W.show_pil(hwnd, img, x, y)
    state["toast_until"] = time.time() + seconds


def toast_wndproc(hwnd, msg, wp, lp):
    if msg in (W.WM_LBUTTONDOWN, W.WM_RBUTTONDOWN):
        W.hide_window(hwnd)
        state["toast_until"] = 0
        return 0
    return W.user32.DefWindowProcW(hwnd, msg, wp, lp)


# ---------- 屏幕框选 ----------
def begin_selection(mode="ocr"):
    # 键盘回调线程调用：只切换到"准备框选"状态，实际截图/建窗/绘制
    # 在后台线程完成截图，再由主线程 UI 队列执行建窗（窗口线程亲和）。
    # mode: ocr=框选翻译（不保存图片）, shot=截图翻译（保存图片+翻译）
    if state.get("recording") or state.get("selecting") or state.get("busy"):
        return
    state["selecting"] = True
    state["select_mode"] = mode
    state["sel_start"] = None
    state["sel_end"] = None
    work_queue.put(("begin_select",))


def _do_begin_select():
    """工作线程：全屏截图（较慢），完成后交主线程建窗绘制。"""
    try:
        shot = ImageGrab.grab().convert("RGB")
        # 不做暗化覆盖：遮罩窗口显示原始画面，框内文字清晰可见。
        base_rgba = shot.convert("RGBA")
        # 预生成 BGRA 字节底图：鼠标移动时直接复用，省掉每帧 split/merge/tobytes
        r, g, b, a = base_rgba.split()
        bgra = Image.merge("RGBA", (b, g, r, a)).tobytes()
        ui_queue.put(("begin_select_done", shot, base_rgba, bgra))
    except Exception as e:
        state["selecting"] = False
        ui_queue.put(("popup", "屏幕框选", "截图失败：" + str(e)[:40], "", "error", get_cursor()))


def _ui_begin_select_done(shot, dimmed, bgra=None):
    """主线程：接收截图结果，创建遮罩窗口并首次绘制。"""
    state["base_shot"] = shot
    state["dimmed_base"] = dimmed
    state["bgra_base"] = bgra
    state["_last_sel"] = None
    hwnd = state.get("overlay_hwnd")
    if not hwnd:
        hwnd = W.create_layered_window("TransSelectWin", "select",
                                       wndproc=select_wndproc)
        state["overlay_hwnd"] = hwnd
    draw_overlay()


def _do_record_hotkey(which):
    """工作线程：等待用户按下组合键，结果投递回主线程。
    录制期间热键回调通过 state['recording'] 标志自动忽略，不会误触发。"""
    import keyboard
    try:
        combo = keyboard.read_hotkey(suppress=True)
        combo = (combo or "").strip().lower()
        if combo in ("esc", "escape"):
            ui_queue.put(("hotkey_cancel",))
            return
        # 规范化组合键顺序与命名
        parts = [p for p in combo.split("+") if p]
        order = {"ctrl": 0, "shift": 1, "alt": 2, "win": 3, "windows": 3}
        parts.sort(key=lambda p: order.get(p, 9))
        parts = [("win" if p == "windows" else p) for p in parts]
        combo = "+".join(parts)
        ui_queue.put(("hotkey_captured", which, combo))
    except Exception:
        ui_queue.put(("hotkey_cancel",))


def _apply_hotkey(which, combo):
    """主线程：应用新热键，保存配置并即时重新注册。"""
    CFG[which] = combo
    save_config(CFG)
    setup_hotkeys()
    state["recording"] = None
    conflict = check_hotkey_conflict(combo, ignore_key=which)
    label = HOTKEY_LABELS[which][0]
    if conflict:
        state["settings_msg"] = "%s 已设为 %s（%s）" % (
            label, hotkey_display(combo), conflict)
    else:
        state["settings_msg"] = "%s 已设为 %s，即时生效" % (
            label, hotkey_display(combo))
    place_settings()


def _on_settings_click(key):
    """主线程：处理设置面板按钮点击。"""
    if key == "reset":
        for k, (_label, default, _desc) in HOTKEY_LABELS.items():
            CFG[k] = default.lower()
        save_config(CFG)
        setup_hotkeys()
        state["recording"] = None
        state["settings_msg"] = "已恢复默认：Ctrl+Q / Ctrl+Shift+S / Ctrl+Shift+A"
        place_settings()
        return
    if key in HOTKEY_LABELS and not state.get("recording"):
        state["recording"] = key
        state["settings_msg"] = "正在录制「%s」热键，请按下组合键…" % HOTKEY_LABELS[key][0]
        place_settings()
        work_queue.put(("record", key))
    return


def _draw_bgra_rect(buf, w, h, x1, y1, x2, y2, color, width=1):
    """在 BGRA bytearray 上画矩形边框（只改边框像素，极快）。color=(B,G,R,A)。"""
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w - 1, x2), min(h - 1, y2)
    if x2 < x1 or y2 < y1:
        return
    px = bytes(color)
    for t in range(width):
        top, bottom, left, right = y1 + t, y2 - t, x1 + t, x2 - t
        if top > bottom or left > right:
            break
        row_len = (right - left + 1) * 4
        # 上下边
        if 0 <= top < h:
            off = (top * w + left) * 4
            buf[off:off + row_len] = px * (right - left + 1)
        if 0 <= bottom < h and bottom != top:
            off = (bottom * w + left) * 4
            buf[off:off + row_len] = px * (right - left + 1)
        # 左右边
        for yy in range(top, bottom + 1):
            for xx, yy_edge in ((left, left), (right, right)):
                if 0 <= xx < w:
                    off = (yy * w + xx) * 4
                    buf[off:off + 4] = px


def draw_overlay():
    # 高性能框选：底图 BGRA 字节预先生成，每帧只在其副本上画边框，
    # 不做全屏 PIL copy / split / merge，配合 show_bgra 直接更新 DIB。
    bgra = state.get("bgra_base")
    base = state.get("dimmed_base")
    if (bgra is None or base is None or not state.get("overlay_hwnd")):
        return
    w, h = base.size
    buf = bytearray(bgra)  # 复制一份底图字节（约 8MB，单次 memcpy）
    a = state.get("sel_start")
    b = state.get("sel_end")
    if a and b:
        x1, y1 = min(a[0], b[0]), min(a[1], b[1])
        x2, y2 = max(a[0], b[0]), max(a[1], b[1])
        # 紫色边框（BGRA: B=255,G=91,R=107）+ 白色内框，框内保持原图清晰
        _draw_bgra_rect(buf, w, h, x1, y1, x2, y2, (255, 91, 107, 255), 2)
        _draw_bgra_rect(buf, w, h, x1 + 2, y1 + 2, x2 - 2, y2 - 2,
                        (255, 255, 255, 180), 1)
        # 尺寸标签用 PIL 画在小图上，再贴回字节缓冲（区域小，开销可忽略）
        label = "%d x %d" % (x2 - x1, y2 - y1)
        lf = font(14, True)
        tmp = Image.new("RGBA", (120, 28), (0, 0, 0, 0))
        td = ImageDraw.Draw(tmp)
        td.rounded_rectangle([0, 0, 118, 26], radius=6, fill=(107, 91, 255, 230))
        td.text((8, 4), label, font=lf, fill=(255, 255, 255, 255))
        r, g, bl, al = tmp.split()
        label_bgra = Image.merge("RGBA", (bl, g, r, al)).tobytes()
        lx, ly = max(0, x1), max(0, y1 - 30)
        for row in range(28):
            sy = ly + row
            if 0 <= sy < h:
                off = (sy * w + lx) * 4
                seg = label_bgra[row * 120 * 4:(row + 1) * 120 * 4]
                end = min(off + len(seg), len(buf))
                buf[off:end] = seg[:end - off]
    else:
        mx, my = get_cursor()
        hint = ("拖拽截取要翻译的画面（自动保存截图）"
                if state.get("select_mode") == "shot"
                else "拖拽框选要翻译的文字区域")
        f = font(16, True)
        tmp = Image.new("RGBA", (600, 32), (0, 0, 0, 0))
        td = ImageDraw.Draw(tmp)
        tw = td.textlength(hint, font=f)
        td.rounded_rectangle([0, 0, int(tw) + 20, 30], radius=6,
                             fill=(20, 20, 50, 200))
        td.text((8, 6), hint, font=f, fill=(255, 255, 255, 255))
        r, g, bl, al = tmp.split()
        hint_bgra = Image.merge("RGBA", (bl, g, r, al)).tobytes()
        bw = min(tmp.width, w - mx - 10)
        bh = min(32, h - my - 12)
        for row in range(max(0, bh)):
            off = ((my + 12 + row) * w + mx + 10) * 4
            seg = hint_bgra[row * tmp.width * 4:row * tmp.width * 4 + bw * 4]
            buf[off:off + bw * 4] = seg
    W.show_bgra(state["overlay_hwnd"], bytes(buf), w, h, 0, 0, alpha=255)


def select_wndproc(hwnd, msg, wp, lp):
    if msg == W.WM_LBUTTONDOWN:
        state["sel_start"] = get_cursor()
        state["sel_end"] = state["sel_start"]
        draw_overlay()
        return 0
    if msg == W.WM_MOUSEMOVE and state.get("selecting"):
        if state.get("sel_start"):
            state["sel_end"] = get_cursor()
            draw_overlay()
        return 0
    if msg == W.WM_LBUTTONUP:
        a, b = state.get("sel_start"), state.get("sel_end")
        if a and b:
            x1, y1 = min(a[0], b[0]), min(a[1], b[1])
            x2, y2 = max(a[0], b[0]), max(a[1], b[1])
            if x2 - x1 > 8 and y2 - y1 > 8:
                finish_selection((x1, y1, x2, y2))
                return 0
        cancel_selection()
        return 0
    if msg == W.WM_RBUTTONDOWN or msg == W.WM_KEYDOWN:
        cancel_selection()
        return 0
    return W.user32.DefWindowProcW(hwnd, msg, wp, lp)


def cancel_selection():
    state["selecting"] = False
    state["sel_start"] = None
    state["sel_end"] = None
    if state.get("overlay_hwnd"):
        W.hide_window(state["overlay_hwnd"])


def finish_selection(rect):
    # 运行在窗口消息过程（主线程）：只取裁剪图并投递后台任务，不阻塞消息循环
    cancel_selection()
    x1, y1, x2, y2 = rect
    base = state.get("base_shot")
    if base is None:
        return
    crop = base.crop((x1, y1, x2, y2))
    mode = state.get("select_mode", "ocr")
    state["busy"] = True
    mouse = (x2, y2)
    if mode == "shot":
        start_loading("截图翻译", "正在识别并翻译截图", mouse)
        work_queue.put(("shot", crop, mouse))
    else:
        start_loading("屏幕框选", "正在识别文字", mouse)
        work_queue.put(("ocr", crop, mouse))


def _recognize_translate(crop):
    """工作线程：OCR 识别 + 翻译，返回 (原文, 译文, 引擎名, 错误)。"""
    try:
        with ocr_lock:
            text, _eng = ocr_engine.recognize(crop)
    except Exception:
        text = ""
    if not text:
        return "", "", "", "OCR 未就绪或画面模糊"
    target = CFG.get("target", "中文")
    try:
        with translator_lock:
            out, engine = _get_translator().translate(
                text, target=target, engines=CFG.get("engines"))
    except Exception as e:
        return text, "", str(e)[:60], None
    return text, out or "", engine, None


def _do_ocr(crop, mouse):
    """工作线程：框选 OCR 翻译，结果交主线程显示。"""
    text, out, engine, err = _recognize_translate(crop)
    if err:
        ui_queue.put(("popup", "屏幕框选", "未识别到文字，请框选更清晰的区域",
                      "", err, mouse))
    else:
        ui_queue.put(("popup", text, out, engine, None, mouse))
    state["busy"] = False


def _do_shot(crop, mouse):
    """工作线程：保存截图 + OCR 识别 + 翻译，悬浮窗附带缩略图。"""
    # 1) 保存截图（无论 OCR 是否成功都保留图片）
    saved = ""
    try:
        if not os.path.isdir(SHOT_DIR):
            os.makedirs(SHOT_DIR, exist_ok=True)
        name = "截图_" + time.strftime("%Y%m%d_%H%M%S") + ".png"
        path = os.path.join(SHOT_DIR, name)
        crop.convert("RGB").save(path, "PNG")
        saved = name
    except Exception:
        pass

    # 2) 缩略图（限制大小，避免悬浮窗过大）
    try:
        thumb = crop.copy()
        thumb.thumbnail((480, 150), Image.LANCZOS)
    except Exception:
        thumb = None

    # 3) 识别 + 翻译
    text, out, engine, err = _recognize_translate(crop)
    footer = ("截图已保存：截图/" + saved) if saved else "截图保存失败"
    if err:
        # 没识别到文字，也要把图片和保存结果反馈给用户
        ui_queue.put(("popup", "截图翻译  %d×%d" % crop.size,
                      "截图已保存，未识别到可翻译文字", "", None, mouse,
                      thumb, footer))
    else:
        ui_queue.put(("popup", text, out, engine, None, mouse, thumb, footer))
    state["busy"] = False


# ---------- 热键 ----------
def _esc_handler():
    if state.get("selecting"):
        cancel_selection()
        return
    # 录制热键时按 Esc 由 read_hotkey 捕获并投递取消，这里不重复处理
    if state.get("recording"):
        return
    # 设置面板打开时按 Esc 关闭（分层窗口无键盘焦点，靠全局热键兜底）
    if state.get("settings_open"):
        ui_queue.put(("settings_close",))


def setup_hotkeys():
    """注册热键。重复调用时先移除旧热键，实现设置后即时生效。"""
    import keyboard
    try:
        keyboard.remove_all_hotkeys()
    except Exception:
        pass
    keyboard.add_hotkey(CFG.get("hotkey_select", "ctrl+q"),
                        hotkey_copy_selection, suppress=False)
    keyboard.add_hotkey(CFG.get("hotkey_area", "ctrl+shift+s"),
                        lambda: begin_selection("ocr"), suppress=False)
    keyboard.add_hotkey(CFG.get("hotkey_shot", "ctrl+shift+a"),
                        lambda: begin_selection("shot"), suppress=False)
    # Esc 全局取消框选（不依赖窗口焦点）
    keyboard.add_hotkey("esc", _esc_handler, suppress=False)


def hotkey_display(combo):
    """把 keyboard 组合串转成好看的显示形式：ctrl+q -> Ctrl+Q。"""
    parts = [p.strip() for p in str(combo).lower().split("+") if p.strip()]
    rename = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "win": "Win",
              "windows": "Win", "space": "Space", "enter": "Enter",
              "esc": "Esc", "escape": "Esc"}
    return "+".join(rename.get(p, p.upper() if len(p) == 1 else p.capitalize())
                    for p in parts)


def check_hotkey_conflict(combo, ignore_key=None):
    """检测新热键是否与其他功能热键或常见软件冲突。返回提示串或 None。"""
    combo = str(combo).lower().replace(" ", "")
    # 与另一功能热键重复
    for key, (_label, _default, _desc) in HOTKEY_LABELS.items():
        if key == ignore_key:
            continue
        if str(CFG.get(key, "")).lower().replace(" ", "") == combo:
            return "与「%s」的热键重复" % HOTKEY_LABELS[key][0]
    # 单独按键（无修饰键）容易误触
    if "+" not in combo:
        return "建议包含 Ctrl / Shift / Alt 等修饰键，避免误触"
    # 常见软件冲突
    if combo in COMMON_CONFLICTS:
        return "可能与其他软件冲突：%s（仍可使用）" % COMMON_CONFLICTS[combo]
    return None


# ---------- 托盘 ----------
def make_icon():
    # 优先使用打包进去的原创图标文件；失败时回退到代码绘制，保证 never None
    try:
        base = getattr(sys, "_MEIPASS", APP_DIR)
        path = os.path.join(base, "_icon_transparent.png")
        if os.path.exists(path):
            return Image.open(path).convert("RGBA")
    except Exception:
        pass
    img = Image.new("RGBA", (64, 64), (107, 91, 255, 255))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(107, 91, 255, 255))
    d.text((14, 10), "译", font=font(38, True), fill=(255, 255, 255, 255))
    return img


def setup_tray():
    try:
        import pystray
        from pystray import MenuItem as item

        def on_exit(icon, _):
            state["running"] = False
            icon.stop()

        def on_hotkey_settings(icon, _):
            ui_queue.put(("open_settings",))

        def on_settings(icon, _):
            open_settings()

        def on_shot(icon, _):
            ui_queue.put(("begin_shot",))

        def on_shot_dir(icon, _):
            open_shot_dir()

        menu = pystray.Menu(
            item("取词翻译 (" + hotkey_display(CFG.get("hotkey_select", "ctrl+q")) + ")",
                 lambda i, _: hotkey_copy_selection()),
            item("屏幕框选 (" + hotkey_display(CFG.get("hotkey_area", "ctrl+shift+s")) + ")",
                 lambda i, _: begin_selection("ocr")),
            item("截图翻译 (" + hotkey_display(CFG.get("hotkey_shot", "ctrl+shift+a")) + ")",
                 on_shot),
            pystray.Menu.SEPARATOR,
            item("热键设置", on_hotkey_settings),
            item("打开截图文件夹", on_shot_dir),
            item("高级设置（配置文件夹）", on_settings),
            item("退出", on_exit),
        )
        icon = pystray.Icon("screen_translate", make_icon(),
                            "屏幕翻译助手", menu)
        threading.Thread(target=icon.run, daemon=True).start()
        return icon
    except Exception as e:
        print("tray failed:", e)
        return None


def open_settings():
    """用记事本打开配置文件，简单可靠。"""
    if not os.path.exists(CONFIG_PATH):
        save_config(CFG)
    try:
        os.startfile(CONFIG_PATH)
    except Exception:
        pass


def open_shot_dir():
    """打开截图保存目录。"""
    try:
        if not os.path.isdir(SHOT_DIR):
            os.makedirs(SHOT_DIR, exist_ok=True)
        os.startfile(SHOT_DIR)
    except Exception:
        pass


# ---------- 后台工作线程 ----------
def _worker_loop():
    while state["running"]:
        try:
            task = work_queue.get(timeout=0.2)
        except queue.Empty:
            continue
        try:
            kind = task[0]
            if kind == "translate":
                _do_translate(task[1], task[2], task[3])
            elif kind == "ocr":
                _do_ocr(task[1], task[2])
            elif kind == "shot":
                _do_shot(task[1], task[2])
            elif kind == "begin_select":
                _do_begin_select()
            elif kind == "record":
                _do_record_hotkey(task[1])
        except Exception:
            import traceback
            traceback.print_exc()
            state["busy"] = False
            state["loading"] = None
            ui_queue.put(("popup", "处理失败", "任务执行出错，请重试", "",
                          "后台任务异常", get_cursor()))
        finally:
            work_queue.task_done()


def _drain_ui_queue():
    """主线程集中处理所有 UI 操作：创建窗口、绘制、显示译文。"""
    while True:
        try:
            task = ui_queue.get_nowait()
        except queue.Empty:
            break
        try:
            kind = task[0]
            if kind == "popup":
                # (popup, original, translated, engine, error, mouse[, thumb[, footer]])
                state["loading"] = None     # 结果到达，结束等待动画
                state["popup_text"] = task[2] or ""
                place_popup(task[1], task[2], task[3],
                            error=task[4], mouse=task[5],
                            thumbnail=task[6] if len(task) > 6 else None,
                            footer=task[7] if len(task) > 7 else None)
            elif kind == "loading":
                # (loading, original, message, mouse)
                _ui_start_loading(task[1], task[2], task[3])
            elif kind == "begin_shot":
                begin_selection("shot")
            elif kind == "show_toast":
                place_toast()
            elif kind == "begin_select_done":
                # (begin_select_done, shot, dimmed, bgra)
                _ui_begin_select_done(task[1], task[2],
                                      task[3] if len(task) > 3 else None)
            elif kind == "open_settings":
                # 打开热键设置面板
                state["settings_msg"] = ""
                place_settings()
            elif kind == "settings_click":
                # 点击面板按钮
                _on_settings_click(task[1])
            elif kind == "settings_close":
                # 关闭面板
                if state.get("recording"):
                    ui_queue.put(("hotkey_cancel",))
                else:
                    hwnd = state.get("settings_hwnd")
                    if hwnd:
                        W.hide_window(hwnd)
                    state["settings_open"] = False
            elif kind == "hotkey_captured":
                # (hotkey_captured, which, combo)
                _apply_hotkey(task[1], task[2])
            elif kind == "hotkey_cancel":
                # 取消录制，恢复旧热键
                setup_hotkeys()
                state["recording"] = None
                state["settings_msg"] = "已取消录制"
                place_settings()
        except Exception:
            import traceback
            traceback.print_exc()
        finally:
            ui_queue.task_done()


# ---------- 主循环 ----------
def _single_instance_lock():
    """命名互斥体：拒绝多开，避免多个实例抢占同一热键导致冲突/失灵。"""
    try:
        mutex = _kernel32.CreateMutexW(None, True, "ScreenTranslateAssistant_SingleInstance")
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return mutex  # 保持引用，防止被 GC 释放
    except Exception:
        return True  # 检测失败时不阻断运行


def main():
    global _INSTANCE_LOCK
    _INSTANCE_LOCK = _single_instance_lock()
    if _INSTANCE_LOCK is None:
        # 已有实例在运行：给一次限时提示后退出，避免多开抢占热键。
        # 用 MessageBoxTimeoutW（限时自动关闭），不会像模态对话框那样挂住进程。
        print("屏幕翻译助手已在运行，本次启动已退出（避免热键冲突）。")
        try:
            ctypes.windll.user32.MessageBoxTimeoutW(
                0, "屏幕翻译助手已在运行，无需重复启动。\n"
                   "如需修改热键，请右键托盘图标选择「热键设置」。",
                "屏幕翻译助手", 0x40, 0, 3000)
        except Exception:
            pass
        try:
            with open(os.path.join(APP_DIR, "translate_instance.log"), "a",
                      encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") +
                        " 检测到重复启动，已退出（避免热键冲突）\n")
        except Exception:
            pass
        return
    print("屏幕翻译助手已启动")
    print("  划词翻译: " + CFG.get("hotkey_select"))
    print("  屏幕框选: " + CFG.get("hotkey_area"))
    print("  截图翻译: " + CFG.get("hotkey_shot", "ctrl+shift+a"))
    # 后台线程处理网络翻译/OCR/截图，主线程只做窗口与消息循环
    for _ in range(WORKER_COUNT):
        threading.Thread(target=_worker_loop, daemon=True).start()
    setup_hotkeys()
    icon = setup_tray()
    # 启动可见提示：欢迎卡片（一定显示）+ 托盘气泡（尽力而为）
    ui_queue.put(("show_toast",))
    if icon is not None:
        try:
            icon.notify("屏幕翻译助手已启动",
                        "划词 %s · 框选 %s · 截图 %s" % (
                            hotkey_display(CFG.get("hotkey_select", "ctrl+q")),
                            hotkey_display(CFG.get("hotkey_area", "ctrl+shift+s")),
                            hotkey_display(CFG.get("hotkey_shot", "ctrl+shift+a"))))
        except Exception:
            pass
    while state["running"]:
        W.pump_messages()
        _drain_ui_queue()
        now = time.time()
        # 等待动画推进
        ld = state.get("loading")
        if ld and now >= ld["next"]:
            ld["phase"] += 1
            _render_loading()
        # 欢迎卡片自动隐藏
        if state.get("toast_until") and now > state["toast_until"]:
            if state.get("toast_hwnd"):
                W.hide_window(state["toast_hwnd"])
            state["toast_until"] = 0
        hwnd = state.get("popup_hwnd")
        if (hwnd and not state.get("popup_locked") and not ld and
                state.get("popup_until") and now > state["popup_until"]):
            W.hide_window(hwnd)
            state["popup_until"] = 0
        time.sleep(0.01)


if __name__ == "__main__":
    main()
