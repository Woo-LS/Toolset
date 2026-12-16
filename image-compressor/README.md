# 图片压缩工具

纯本地批量图片压缩，支持 JPG / PNG / WebP / BMP / GIF / TIFF。共三个版本，功能一致，按使用习惯选一个：

| 版本 | 目录 | 怎么用 | 依赖 |
|---|---|---|---|
| 网页版 | `网页版/` | 双击 `图片压缩工具.html`，浏览器打开 | 无，纯前端 |
| 命令行版 | `命令行版/` | `python image_compressor.py 图片 -q 75` | `pip install Pillow` |
| 桌面窗口版 | `桌面窗口版/` | `python image_compressor_desktop.py` | `pip install Pillow dearpygui` |

> 免安装版 exe、字体、测试输出等大文件不在仓库内。需要 exe 时，用 `桌面窗口版/图片压缩工具.spec` 执行 `pyinstaller --clean --noconfirm 图片压缩工具.spec` 自行打包（需把 `simhei.ttf` 放进同目录）。

## 功能

- 批量压缩，质量调节（10–100）与三档预设
- 输出格式：保持原格式 / JPEG / WebP / PNG / GIF
- 最大边长等比缩放
- PNG 调色板量化压缩（可关抖动），多种方案自动取体积最小者，避免“越压越大”
- 网页版 GIF 保留完整动画（内置 GIF 编解码器：多帧统一调色板 + LZW，帧延迟与循环次数保留）
- 打包 ZIP 下载 / 输出
- 网页版支持深浅主题、缩略图悬停对比

## 目录说明

- `网页版/图片压缩工具.html`：单文件网页版，双击即用，图片不上传
- `命令行版/image_compressor.py`：Pillow CLI，支持目录批量、格式转换、缩放、ZIP
- `桌面窗口版/image_compressor_desktop.py`：DearPyGui 版（推荐）
- `桌面窗口版/image_compressor_gui.py`：Tkinter 备选版
- `桌面窗口版/图片压缩工具.spec`、`debug_ic.spec`：PyInstaller 打包配置

各子目录的 `使用说明.md` 有详细用法。
