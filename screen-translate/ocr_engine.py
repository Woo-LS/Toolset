# -*- coding: utf-8 -*-
"""OCR 引擎：优先 RapidOCR（离线，中英通吃），失败时降级 Windows OCR。"""
import io
import os
import platform
import subprocess
import tempfile

_engine = None
_engine_kind = None


def _rapid_ocr():
    global _engine, _engine_kind
    if _engine is not None:
        return _engine
    from rapidocr_onnxruntime import RapidOCR
    _engine = RapidOCR()
    _engine_kind = "rapidocr"
    return _engine


def recognize(image):
    """识别 PIL.Image，返回 (文本, 引擎名)。"""
    global _engine_kind
    # 方案一：RapidOCR
    try:
        engine = _rapid_ocr()
        result, _ = engine(image)
        if result:
            lines = []
            for item in result:
                text = item[1] if isinstance(item, (list, tuple)) else str(item)
                if text and text.strip():
                    lines.append(text.strip())
            if lines:
                return "\n".join(lines), "RapidOCR"
    except Exception:
        pass

    # 方案二：Windows OCR（通过 PowerShell 调用 WinRT）
    try:
        text = _windows_ocr(image)
        if text and text.strip():
            return text.strip(), "Windows OCR"
    except Exception:
        pass
    return "", "OCR 未就绪"


def _windows_ocr(image):
    """用 Windows 内置 OCR，通过 PowerShell 调 WinRT。"""
    tmp = os.path.join(tempfile.gettempdir(), "_ocr_input.png")
    image.convert("RGB").save(tmp, "PNG")
    ps_script = r'''
param($path)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Media.Ocr,ContentType=WindowsRuntime] | Out-Null
$asTaskGeneric = $null
foreach ($m in [System.WindowsRuntimeSystemExtensions].GetMethods()) {
  if ($m.Name -eq 'AsTask' -and $m.GetGenericArguments().Count -eq 1) {
    $ps = $m.GetParameters()
    if ($ps.Count -eq 1 -and $ps[0].ParameterType.Name -like 'IAsyncOperation*') {
      $asTaskGeneric = $m
      break
    }
  }
}
if ($null -eq $asTaskGeneric) { throw 'AsTask not found' }
function Await($task, $type) {
  $m = $asTaskGeneric.MakeGenericMethod($type)
  $t = $m.Invoke($null, @($task))
  $t.Wait(-1) | Out-Null
  $t.Result
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage('zh-CN') }
if ($null -eq $engine) { throw 'no ocr engine' }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
Write-Output $result.Text
'''
    script_path = os.path.join(tempfile.gettempdir(), "_ocr_win.ps1")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(ps_script)
    # 隐藏 PowerShell 控制台窗口：否则每次 OCR 都会闪出一个黑框，体验很差。
    # CREATE_NO_WINDOW + STARTUPINFO(SW_HIDE) 双保险，兼容不同 Python 版本。
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
        kwargs["startupinfo"] = si
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", script_path, "-path", tmp],
        capture_output=True, timeout=30, **kwargs,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("gbk", "replace")[:200])
    # PowerShell 5.1 重定向输出是 GBK/CP936；统一换行符并剔除控制字符
    out = r.stdout.decode("gbk", "replace")
    out = out.replace("\r\n", "\n").replace("\r", "\n")
    out = "".join(ch for ch in out
                  if ch == "\n" or ch == "\t" or ord(ch) >= 32)
    return out.strip()
