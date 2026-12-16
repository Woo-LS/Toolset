# 屏幕翻译助手

全局划词 / 屏幕框选 OCR / 截图翻译工具。基于免费公共机翻接口，无需 API Key。详细使用说明见 使用说明.md。

## 功能
- 划词翻译：选中文字后按 Ctrl+Q，立即显示「正在翻译…」等待动画，译文返回后自动替换
- 屏幕框选翻译：按 Ctrl+Shift+S 拖拽框选，自动 OCR 识别并翻译
- 截图翻译：按 Ctrl+Shift+A 截取画面，保存 PNG 到 `截图/`，悬浮窗同时显示原图缩略图 + 识别原文 + 译文
- 启动欢迎卡片与托盘气泡提示，列出当前热键；重复启动限时提示后退出
- 单击悬浮窗复制，双击/右键关闭，托盘管理
- 多免费翻译引擎自动降级 + 结果缓存

## 热键设置与防冲突
- 托盘 →「热键设置」打开可视化面板：点击热键按钮后按下新组合，自动保存并即时生效（无需重启）
- 三个功能热键都可在面板中修改，会提示与另一功能热键重复、或与常见软件快捷键冲突
- 内置单实例互斥锁，重复启动自动退出，避免多实例抢占热键
- 建议用带修饰键且少占用的组合，如 Alt+Q / Ctrl+Shift+Q / Alt+Shift+T

## 运行
pip install keyboard pyperclip pillow pystray
（可选）pip install rapidocr_onnxruntime
python screen_translate.py

## 文件说明
screen_translate.py 主程序 / translator_core.py 翻译引擎 / win32_layered.py 分层窗口 / ocr_engine.py OCR / 屏幕翻译助手.spec 打包配置 / translate_config.example.json 配置示例

## 线程架构（v2 修复卡顿与崩溃）
热键回调只入队不操作窗口；翻译/OCR/截图在后台线程；窗口创建绘制收敛到主线程；窗口过程异常兜底。

## 提交规范
本仓库所有提交遵循约定式提交规范（Conventional Commits）：`<type>(<scope>): <subject>`。
