#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""图片压缩工具 · 桌面窗口版（Tkinter）

依赖：pip install Pillow
运行：python image_compressor_gui.py
"""

import io
import os
import queue
import shutil
import sys
import threading
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

try:
    from PIL import Image, ImageOps
except ImportError:
    import tkinter.messagebox as mb
    mb.showerror("缺少依赖", "请先安装 Pillow：\n\npip install Pillow")
    sys.exit(1)

SUPPORTED = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
RESAMPLE_LANCZOS = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 3)
MEDIANCUT = getattr(getattr(Image, "Quantize", None), "MEDIANCUT", 0)
FASTOCTREE = getattr(getattr(Image, "Quantize", None), "FASTOCTREE", 2)
D_NONE = getattr(getattr(Image, "Dither", None), "NONE", 0)
D_FLOYD = getattr(getattr(Image, "Dither", None), "FLOYDSTEINBERG", 3)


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
    def __init__(self, root):
        self.root = root
        self.files = []
        self.q = queue.Queue()
        self.running = False
        root.title("图片压缩工具 · 桌面版")
        root.geometry("940x640")
        root.minsize(820, 560)

        main = ttk.Frame(root, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        # 左侧：文件列表
        left = ttk.LabelFrame(main, text="图片列表", padding=8)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))
        btnrow = ttk.Frame(left)
        btnrow.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(btnrow, text="添加文件", command=self.add_files).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(btnrow, text="添加文件夹", command=self.add_folder).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(btnrow, text="移除选中", command=self.remove_selected).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(btnrow, text="清空", command=self.clear_files).pack(side=tk.LEFT)

        listframe = ttk.Frame(left)
        listframe.pack(fill=tk.BOTH, expand=True)
        self.listbox = tk.Listbox(listframe, selectmode=tk.EXTENDED, activestyle="none")
        sb = ttk.Scrollbar(listframe, orient=tk.VERTICAL, command=self.listbox.yview)
        self.listbox.config(yscrollcommand=sb.set)
        self.listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.listbox.bind("<Delete>", lambda e: self.remove_selected())

        # 右侧：设置
        right = ttk.LabelFrame(main, text="压缩设置", padding=12)
        right.pack(side=tk.RIGHT, fill=tk.Y, width=310)

        ttk.Label(right, text="压缩质量").pack(anchor=tk.W)
        self.quality = tk.IntVar(value=75)
        tk.Scale(right, from_=10, to=100, orient=tk.HORIZONTAL, variable=self.quality,
                 command=lambda v: self.lbl_quality.config(text=f"{v}%")).pack(fill=tk.X)
        self.lbl_quality = ttk.Label(right, text="75%", foreground="#5b5bd6")
        self.lbl_quality.pack(anchor=tk.E)

        presets = ttk.Frame(right)
        presets.pack(fill=tk.X, pady=4)
        for text, val in (("轻度 88%", 88), ("均衡 75%", 75), ("极限 50%", 50)):
            ttk.Button(presets, text=text, width=10,
                       command=lambda v=val: self.quality.set(v)).pack(side=tk.LEFT, padx=2)

        ttk.Label(right, text="输出格式").pack(anchor=tk.W, pady=(12, 2))
        self.fmt = ttk.Combobox(right, state="readonly",
                                values=["保持原格式", "JPEG", "WebP", "PNG"])
        self.fmt.current(0)
        self.fmt.pack(fill=tk.X)

        ttk.Label(right, text="最大边长（px，留空不限制）").pack(anchor=tk.W, pady=(12, 2))
        self.maxsize = ttk.Entry(right)
        self.maxsize.pack(fill=tk.X)

        self.dither = tk.BooleanVar(value=True)
        ttk.Checkbutton(right, text="PNG 抖动优化（减少色块感）",
                        variable=self.dither).pack(anchor=tk.W, pady=(12, 2))

        ttk.Label(right, text="输出目录").pack(anchor=tk.W, pady=(12, 2))
        outrow = ttk.Frame(right)
        outrow.pack(fill=tk.X)
        self.outdir = ttk.Entry(outrow)
        self.outdir.insert(0, str(Path(__file__).resolve().parent / "compressed"))
        self.outdir.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        ttk.Button(outrow, text="浏览", command=self.pick_outdir).pack(side=tk.RIGHT)

        ttk.Label(right, text="PNG 采用调色板量化压缩；GIF 仅处理首帧。",
                  foreground="#777", wraplength=280).pack(anchor=tk.W, pady=(10, 0))

        # 底部：进度与日志
        bottom = ttk.Frame(main, padding=(0, 10, 0, 0))
        bottom.pack(fill=tk.BOTH, expand=True)
        ctrl = ttk.Frame(bottom)
        ctrl.pack(fill=tk.X)
        self.btn_run = ttk.Button(ctrl, text="开始压缩", command=self.start, width=14)
        self.btn_run.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(ctrl, text="打开输出目录", command=self.open_outdir).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(ctrl, text="打包为 ZIP", command=self.make_zip).pack(side=tk.LEFT)

        self.pb = ttk.Progressbar(bottom, orient=tk.HORIZONTAL, mode="determinate")
        self.pb.pack(fill=tk.X, pady=(10, 6))
        self.logbox = tk.Text(bottom, height=8)
        self.logbox.pack(fill=tk.BOTH, expand=True)
        self.log("就绪。添加图片后点击「开始压缩」。")

    def log(self, msg):
        self.logbox.insert(tk.END, msg + "\n")
        self.logbox.see(tk.END)

    def refresh_list(self):
        self.listbox.delete(0, tk.END)
        for f in self.files:
            self.listbox.insert(tk.END, f"{f.name}  ({human(f.stat().st_size)})")

    def add_files(self):
        picked = filedialog.askopenfilenames(
            title="选择图片",
            filetypes=[("图片文件", "*.jpg *.jpeg *.png *.webp *.bmp *.gif *.tif *.tiff"), ("所有文件", "*.*")],
        )
        self.add_paths(picked)

    def add_folder(self):
        folder = filedialog.askdirectory(title="选择文件夹")
        if folder:
            self.add_paths([folder])

    def add_paths(self, paths):
        new = collect(paths)
        known = {str(p) for p in self.files}
        added = 0
        for f in new:
            if str(f) not in known:
                self.files.append(f)
                known.add(str(f))
                added += 1
        self.refresh_list()
        if added:
            self.log(f"已添加 {added} 张图片，共 {len(self.files)} 张。")
        elif new:
            self.log("这些图片已在列表中。")

    def remove_selected(self):
        idx = list(self.listbox.curselection())
        for i in reversed(idx):
            del self.files[i]
        self.refresh_list()

    def clear_files(self):
        self.files = []
        self.refresh_list()
        self.log("列表已清空。")

    def pick_outdir(self):
        d = filedialog.askdirectory(title="选择输出目录")
        if d:
            self.outdir.delete(0, tk.END)
            self.outdir.insert(0, d)

    def open_outdir(self):
        p = Path(self.outdir.get())
        p.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(p))
        except AttributeError:
            import webbrowser
            webbrowser.open(str(p))

    def start(self):
        if self.running:
            return
        if not self.files:
            messagebox.showinfo("提示", "请先添加图片。")
            return
        try:
            maxsize = int(self.maxsize.get().strip()) if self.maxsize.get().strip() else 0
            if maxsize < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("输入错误", "最大边长必须是非负整数。")
            return

        fmt_key = ["auto", "jpeg", "webp", "png"][self.fmt.current()]
        settings = dict(
            files=list(self.files),
            fmt=fmt_key,
            quality=self.quality.get(),
            maxsize=maxsize,
            dither=self.dither.get(),
            outdir=Path(self.outdir.get()),
        )
        self.running = True
        self.btn_run.config(state="disabled")
        self.pb["maximum"] = len(settings["files"])
        self.pb["value"] = 0
        threading.Thread(target=self.worker, args=(settings,), daemon=True).start()
        self.root.after(80, self.poll)

    def worker(self, cfg):
        out = cfg["outdir"]
        try:
            out.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            self.q.put(("error", f"无法创建输出目录：{exc}"))
            return
        tb = ta = 0
        done = 0
        for i, src in enumerate(cfg["files"], 1):
            try:
                dst, before, after, animated = compress_one(
                    src, out, cfg["fmt"], cfg["quality"], cfg["maxsize"],
                    cfg["dither"], cfg["fmt"] == "auto"
                )
                tb += before
                ta += after
                pct = (1 - after / before) * 100 if before else 0
                sign = "↓" if pct >= 0 else "↑"
                note = "（GIF 仅首帧）" if animated else ""
                self.q.put(("log", f"[{i}/{len(cfg['files'])}] {src.name}: "
                                   f"{human(before)} → {human(after)} {sign}{abs(pct):.1f}% {note}"))
            except Exception as exc:
                self.q.put(("log", f"[{i}/{len(cfg['files'])}] {src.name}: 失败 - {exc}"))
            self.q.put(("progress", i))
            done = i
        self.q.put(("done", (done, tb, ta, str(out))))

    def poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.log(payload)
                elif kind == "progress":
                    self.pb["value"] = payload
                elif kind == "error":
                    self.log("错误：" + payload)
                    self.running = False
                    self.btn_run.config(state="normal")
                    return
                elif kind == "done":
                    done, tb, ta, out = payload
                    self.log(f"\n完成 {done} 张：{human(tb)} → {human(ta)}，"
                             f"节省 {human(max(0, tb - ta))}")
                    self.log(f"输出目录：{out}")
                    self.running = False
                    self.btn_run.config(state="normal")
                    return
        except queue.Empty:
            pass
        if self.running:
            self.root.after(80, self.poll)

    def make_zip(self):
        out = Path(self.outdir.get())
        if not out.is_dir():
            messagebox.showinfo("提示", "输出目录还不存在。")
            return
        images = [p for p in sorted(out.iterdir()) if p.is_file() and p.suffix.lower() in SUPPORTED]
        if not images:
            messagebox.showinfo("提示", "输出目录里没有压缩后的图片。")
            return
        zpath = out / "compressed_images.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in images:
                zf.write(p, p.name)
        self.log(f"已打包 {len(images)} 张图片：{zpath}")


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
