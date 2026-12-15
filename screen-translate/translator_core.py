# -*- coding: utf-8 -*-
"""翻译核心：多免费引擎降级 + 语言检测 + 结果缓存。免 API Key。"""
import json
import re
import ssl
import time
import urllib.parse
import urllib.request
from collections import OrderedDict

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")
CTX = ssl._create_unverified_context()

# 目标语言 -> MyMemory 语言码
LANG = {
    "中文": "zh-CN", "英文": "en", "日文": "ja", "韩文": "ko",
    "法文": "fr", "德文": "de", "西班牙文": "es", "俄文": "ru",
}
# 简写 -> 完整码
CODE = {
    "zh": "zh-CN", "zh-cn": "zh-CN", "zh-CN": "zh-CN", "en": "en",
    "ja": "ja", "ko": "ko", "fr": "fr", "de": "de", "es": "es", "ru": "ru",
}


def _http(url, data=None, headers=None, timeout=10):
    h = {"User-Agent": UA}
    h.update(headers or {})
    body = None
    if data is not None:
        if isinstance(data, dict):
            body = urllib.parse.urlencode(data).encode("utf-8")
            h.setdefault("Content-Type", "application/x-www-form-urlencoded")
        else:
            body = data
    req = urllib.request.Request(url, data=body, headers=h)
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        return r.read().decode("utf-8", "replace")


def detect(text):
    """粗略语言检测：中文字符占比高则判定中文。"""
    if re.search(r"[\u4e00-\u9fff]", text):
        cn = len(re.findall(r"[\u4e00-\u9fff]", text))
        if cn / max(len(text), 1) > 0.12:
            return "zh-CN"
    return "en"


def auto_target(src):
    return "en" if src.lower().startswith("zh") else "zh-CN"


class Translator:
    def __init__(self, timeout=10):
        self.timeout = timeout
        self.cache = OrderedDict()
        self.max_cache = 300
        self.last_engine = ""

    def _cached(self, text, src, dst):
        key = (text, src, dst)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        return None

    def _store(self, text, src, dst, result):
        key = (text, src, dst)
        self.cache[key] = result
        if len(self.cache) > self.max_cache:
            self.cache.popitem(last=False)

    # ---------- 引擎实现 ----------
    def _mymemory(self, text, src, dst):
        pair = "%s|%s" % (src, dst)
        url = "https://api.mymemory.translated.net/get?" + urllib.parse.urlencode(
            {"q": text, "langpair": pair}
        )
        raw = _http(url, timeout=self.timeout)
        obj = json.loads(raw)
        out = obj.get("responseData", {}).get("translatedText", "")
        if not out or out.upper().startswith("MYMEMORY WARNING"):
            raise RuntimeError("empty")
        return out

    def _youdao(self, text, src, dst):
        # 网页版接口，部分网络可用作为备选
        raw = _http("https://fanyi.youdao.com/translate",
                    {"doctype": "json", "type": "AUTO", "i": text}, timeout=self.timeout)
        obj = json.loads(raw)
        return obj["translateResult"][0][0]["tgt"]

    def _google(self, text, src, dst):
        url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode(
            {"client": "gtx", "sl": src, "tl": dst, "dt": "t", "q": text}
        )
        raw = _http(url, timeout=self.timeout)
        parts = json.loads(raw)[0]
        return "".join(p[0] for p in parts if p and p[0])

    def _bing(self, text, src, dst):
        import http.cookiejar
        cj = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj),
                                         urllib.request.HTTPSHandler(context=CTX))
        html = op.open(urllib.request.Request("https://www.bing.com/translator",
                       headers={"User-Agent": UA}), timeout=self.timeout).read().decode("utf-8", "replace")
        ig = re.search(r'IG:"([^"]+)"', html)
        iid = re.search(r'data-iid="([^"]+)"', html)
        key = re.search(r'params_AbusePreventionHelper\s*=\s*\[(\d+),"([^"]+)"', html)
        if not (ig and iid and key):
            raise RuntimeError("no token")
        data = urllib.parse.urlencode({
            "fromLang": "auto-detect", "text": text,
            "to": "zh-Hans" if dst.startswith("zh") else dst,
            "token": key.group(2), "key": key.group(1),
        }).encode()
        url = "https://www.bing.com/ttranslatev3?isVertical=1&&IG=%s&IID=%s" % (
            ig.group(1), iid.group(1))
        req = urllib.request.Request(url, data=data, headers={
            "User-Agent": UA,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": "https://www.bing.com/translator",
            "Origin": "https://www.bing.com",
            "X-Requested-With": "XMLHttpRequest",
        })
        raw = op.open(req, timeout=self.timeout).read().decode("utf-8", "replace")
        obj = json.loads(raw)
        return obj[0]["translations"][0]["text"]

    ENGINES = {
        "mymemory": ("MyMemory", _mymemory),
        "bing": ("Bing", _bing),
        "youdao": ("有道", _youdao),
        "google": ("Google", _google),
    }

    def translate(self, text, target=None, source=None, engines=None):
        """翻译文本。返回 (译文, 使用引擎名) 或 (None, 错误信息)。"""
        text = (text or "").strip()
        if not text:
            return None, "空文本"
        src = CODE.get((source or "").lower(), detect(text))
        # target 可能是显示名（中文/英文）或语言码（zh-CN/en）
        tgt = LANG.get(target or "", None)
        if tgt is None:
            tgt = target or auto_target(src)
        dst = CODE.get(str(tgt).lower(), tgt)
        if src == dst:
            dst = auto_target(src)
        hit = self._cached(text, src, dst)
        if hit:
            return hit, "缓存"

        order = engines or ["mymemory", "bing", "youdao", "google"]
        errors = []
        for eng in order:
            if eng not in self.ENGINES:
                continue
            label, fn = self.ENGINES[eng]
            try:
                out = fn(self, text, src, dst)
                if out and out.strip():
                    out = re.sub(r"&quot;", '"', out)
                    out = re.sub(r"&#39;", "'", out)
                    out = re.sub(r"&amp;", "&", out)
                    self.last_engine = label
                    self._store(text, src, dst, out)
                    return out, label
                errors.append(label + ":空结果")
            except Exception as e:
                errors.append("%s:%s" % (label, type(e).__name__))
        return None, " / ".join(errors) or "全部引擎失败"


if __name__ == "__main__":
    t = Translator()
    for s in ["Hello, world! 这是一个测试。", "Good morning, have a nice day.", "你好，世界"]:
        print("IN :", s)
        print("OUT:", t.translate(s))
