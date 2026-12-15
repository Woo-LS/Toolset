# 屏幕翻译助手

全局划词 / 屏幕框选 OCR 翻译工具。基于免费公共机翻接口，无需 API Key。详细使用说明见 使用说明.md。

## 功能
- 划词翻译：选中文字后按 Ctrl+Q
- 屏幕框选翻译：按 Ctrl+Shift+S 拖拽框选，自动 OCR 识别并翻译
- 单击悬浮窗复制，双击/右键关闭，托盘管理
- 多免费翻译引擎自动降级 + 结果缓存

## 热键设置与防冲突
- 托盘 →「热键设置」打开可视化面板：点击热键按钮后按下新组合，自动保存并即时生效（无需重启）
- 面板会提示与另一功能热键重复、或与常见软件快捷键（Ctrl+Q/Ctrl+W 等）冲突
- 内置单实例互斥锁，重复启动自动退出，避免多实例抢占热键
- 建议用带修饰键且少占用的组合，如 Alt+Q / Ctrl+Shift+Q / Alt+Shift+T

## 运行
pip install keyboard pyperclip pillow pystray
（可选）pip install rapidocr_onnxruntime
python screen_translate.py

## 文件说明
screen_translate.py 主程序 / translator_core.py 翻译引擎 / win32_layered.py 分层窗口 / ocr_engine.py OCR / 屏幕翻译助手.spec 打包配置

## 线程架构（v2 修复卡顿与崩溃）
热键回调只入队不操作窗口；翻译/OCR/截图在后台线程；窗口创建绘制收敛到主线程；窗口过程异常兜底。
