"""Единый OCR: сначала встроенный в Windows (русский, офлайн, пакет winsdk), иначе RapidOCR.
recognize(rgb_array) -> [(box4, text, conf)] как у RapidOCR. name() — какой движок работает."""
import asyncio

_win = None      # (engine, modules) или False
_rapid = None
_last = "нет"


def _mods():
    """Пакеты winrt-* (есть колёса для новых Python) или winsdk."""
    try:
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
        from winrt.windows.storage.streams import DataWriter
    except ImportError:
        from winsdk.windows.media.ocr import OcrEngine
        from winsdk.windows.globalization import Language
        from winsdk.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
        from winsdk.windows.storage.streams import DataWriter
    return OcrEngine, Language, SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode, DataWriter


def _init_win():
    global _win
    if _win is not None:
        return _win
    try:
        OcrEngine, Language = _mods()[:2]
        eng = OcrEngine.try_create_from_language(Language("ru"))
        if eng is None:
            print("[ocr] в Windows нет русского распознавания текста: Параметры > Время и язык > Язык > Русский > "
                  "Параметры языка > Распознавание текста")
            _win = False
        else:
            _win = eng
    except Exception as e:
        print("[ocr] Windows OCR недоступен:", repr(e))
        _win = False
    return _win


async def _win_run(eng, arr):
    _, _, SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode, DataWriter = _mods()
    h, w = arr.shape[:2]
    bgra = arr[:, :, ::-1]
    import numpy as np
    bgra = np.dstack([bgra, np.full((h, w, 1), 255, dtype=np.uint8)])
    dw = DataWriter()
    dw.write_bytes(bytearray(bgra.tobytes()))
    bmp = SoftwareBitmap(BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.PREMULTIPLIED)
    bmp.copy_from_buffer(dw.detach_buffer())
    res = await eng.recognize_async(bmp)
    out = []
    for line in res.lines:
        words = list(line.words)
        if not words:
            continue
        l = min(x.bounding_rect.x for x in words)
        t = min(x.bounding_rect.y for x in words)
        r = max(x.bounding_rect.x + x.bounding_rect.width for x in words)
        b = max(x.bounding_rect.y + x.bounding_rect.height for x in words)
        out.append(([[l, t], [r, t], [r, b], [l, b]], line.text, 0.9))
    return out


def recognize(arr):
    global _rapid, _last
    eng = _init_win()
    if eng:
        try:
            res = asyncio.run(_win_run(eng, arr))
            _last = "Windows OCR"
            return res
        except Exception as e:
            print("[ocr] Windows OCR сбой, перехожу на RapidOCR:", repr(e))
    if _rapid is None:
        from rapidocr_onnxruntime import RapidOCR
        _rapid = RapidOCR()
    res, _ = _rapid(arr)
    _last = "RapidOCR"
    return res or []


def name():
    return _last
