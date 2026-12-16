#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""图片压缩工具 · 命令行版

依赖：pip install Pillow
用法示例：
  python image_compressor.py photo.jpg
  python image_compressor.py *.png -q 60 -o out
  python image_compressor.py ./photos --format webp --max-size 1920 --zip
"""

import argparse
import io
import shutil
import sys
import zipfile
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:
    print("缺少依赖，请先安装：pip install Pillow", file=sys.stderr)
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
    """质量 -> PNG 调色板色数；100% 表示不量化。"""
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
        else:
            print(f"跳过（非支持的图片）: {raw}")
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
        was_animated = getattr(im, "n_frames", 1) > 1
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
            candidates.append((buf.getvalue(), "png"))  # 无损方案兜底
            n = color_count(quality)
            if n:
                modes = [D_FLOYD, D_NONE] if dither else [D_NONE]
                for dm in modes:
                    if has_alpha:
                        pic = work.convert("RGBA").quantize(colors=n, method=FASTOCTREE, dither=dm)
                    else:
                        pic = work.convert("RGB").quantize(colors=n, method=MEDIANCUT, dither=dm)
                    buf = io.BytesIO()
                    pic.save(buf, "PNG", optimize=True)
                    candidates.append((buf.getvalue(), "png"))

    data, ext = min(candidates, key=lambda c: len(c[0]))
    before = src.stat().st_size
    # 保持原格式且新文件更大时，直接复制原图，避免越压越大
    if auto_mode and fmt in ("jpeg", "png", "webp") and before <= len(data):
        dst = unique_path(out_dir, f"{src.stem}_compressed{src.suffix.lower()}")
        shutil.copyfile(src, dst)
    else:
        dst = unique_path(out_dir, f"{src.stem}_compressed.{ext}")
        dst.write_bytes(data)
    return dst, before, dst.stat().st_size, was_animated


def main():
    ap = argparse.ArgumentParser(description="图片压缩工具（命令行版）", formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="图片文件或文件夹")
    ap.add_argument("-q", "--quality", type=int, default=75, help="压缩质量 10-100，默认 75")
    ap.add_argument("-f", "--format", choices=["auto", "jpeg", "webp", "png"], default="auto", help="输出格式，默认保持原格式")
    ap.add_argument("--max-size", type=int, default=0, help="限制最长边像素，例如 1920")
    ap.add_argument("-o", "--output", default="compressed", help="输出目录，默认 ./compressed")
    ap.add_argument("--no-dither", action="store_true", help="关闭 PNG 抖动（体积更小但色块更明显）")
    ap.add_argument("--zip", action="store_true", help="压缩完成后额外打包为 compressed_images.zip")
    args = ap.parse_args()

    if not 10 <= args.quality <= 100:
        ap.error("质量必须在 10 到 100 之间")
    if args.max_size < 0:
        ap.error("最大边长不能为负数")

    files = collect(args.inputs)
    if not files:
        ap.error("没有找到可处理的图片")

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"共 {len(files)} 张图片，输出目录：{out_dir.resolve()}\n")

    orig_total = new_total = 0
    results = []
    for idx, src in enumerate(files, 1):
        try:
            dst, before, after, animated = compress_one(
                src, out_dir, args.format, args.quality, args.max_size,
                not args.no_dither, args.format == "auto"
            )
            orig_total += before
            new_total += after
            pct = (1 - after / before) * 100 if before else 0
            flag = f"  ↓{pct:.1f}%" if pct >= 0 else f"  ↑{abs(pct):.1f}%"
            note = "（GIF 仅处理首帧）" if animated else ""
            print(f"[{idx}/{len(files)}] {src.name}: {human(before)} -> {human(after)}{flag} {note}")
            results.append((dst, before, after))
        except Exception as exc:
            print(f"[{idx}/{len(files)}] {src.name}: 失败 - {exc}")

    if results:
        print(f"\n合计：{human(orig_total)} -> {human(new_total)}，节省 {human(max(0, orig_total - new_total))}")
        if args.zip:
            zpath = out_dir / "compressed_images.zip"
            with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
                for dst, _, _ in results:
                    zf.write(dst, dst.name)
            print(f"ZIP 已生成：{zpath.resolve()}")


if __name__ == "__main__":
    main()
