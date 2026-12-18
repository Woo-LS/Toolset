# -*- coding: utf-8 -*-
"""把生成的图标抠掉外围白底，导出透明 PNG 与多尺寸 ICO。仅构建期使用。"""
from PIL import Image, ImageDraw

SRC = "translate_icon.png"
TMP = "_icon_transparent.png"
ICO = "app_icon.ico"

im = Image.open(SRC).convert("RGB")
im = im.resize((512, 512), Image.LANCZOS)

# 从四角泛洪填充：把与边角连通的白色背景标记为洋红，白色气泡因紫色描边不连通而保留
MARK = (255, 0, 255)
w, h = im.size
for xy in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
    ImageDraw.floodfill(im, xy, MARK, thresh=28)

rgba = im.convert("RGBA")
px = rgba.load()
for y in range(h):
    for x in range(w):
        r, g, b, a = px[x, y]
        if (r, g, b) == MARK:
            px[x, y] = (r, g, b, 0)

rgba.save(TMP)
base = rgba.resize((256, 256), Image.LANCZOS)
base.save(ICO, format="ICO", sizes=[(16, 16), (24, 24), (32, 32),
                                    (48, 48), (64, 64), (128, 128), (256, 256)])
print("corner:", rgba.getpixel((1, 1)), "center:", rgba.getpixel((256, 256)))
print("saved", TMP, ICO)
