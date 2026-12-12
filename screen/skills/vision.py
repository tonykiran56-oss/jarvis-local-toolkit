"""«Прочитай экран»: снимок только в памяти, чтение сверху вниз, без секретов и окон с паролями.
Текст экрана модели не передаётся. Команда та же: vision.act_read_screen."""
import re

from jarvis_audio import say_text

BLOCK = ("keepass", "bitwarden", "1password", "lastpass", "password", "парол", "банк", "bank",
         "wallet", "кошел", "sber", "сбер", "privat", "приват", "monobank", "paypal")
SECRET = re.compile(r"парол|password|token|токен|секрет|secret|api.?key|cvv|номер карты|\b\d{12,19}\b", re.I)
MAX_LINES = 8
MIN_CONF = 0.6

import ocr_engine
engine = True


def _blocked_window():
    try:
        import uiautomation as auto
        t = (auto.GetForegroundControl().GetTopLevelControl().Name or "").lower()
        return any(b in t for b in BLOCK)
    except Exception:
        return False


def pick_lines(result, limit=MAX_LINES):
    """Сверху вниз, слева направо; без слабых и секретных строк. Чистая функция."""
    rows = []
    for box, text, conf in (result or []):
        try:
            if float(conf) < MIN_CONF:
                continue
            t = (text or "").strip()
            if len(t) < 2 or SECRET.search(t):
                continue
            rows.append((round(min(p[1] for p in box) / 20), min(p[0] for p in box), t))
        except Exception:
            continue
    rows.sort()
    return [r[2] for r in rows[:limit]]


def act_read_screen():
    if engine is None:
        say_text("Сэр, модуль зрения не инициализирован.")
        return
    if _blocked_window():
        say_text("Сэр, это окно с паролями или банком, экран не читаю.")
        return
    say_text("Смотрю на экран, сэр.")
    try:
        import numpy as np
        from PIL import ImageGrab
        img = np.array(ImageGrab.grab().convert("RGB"))
    except Exception as e:
        say_text("Не удалось сделать скриншот.")
        print("Ошибка скриншота:", e)
        return
    try:
        result = ocr_engine.recognize(img)
        lines = pick_lines(result)
        if not lines:
            say_text("Сэр, на экране нет читаемого текста.")
            return
        say_text("Сэр, я вижу: " + ". ".join(lines[:5]))
    except Exception as e:
        say_text("Ошибка распознавания текста.")
        print("Ошибка OCR:", e)
