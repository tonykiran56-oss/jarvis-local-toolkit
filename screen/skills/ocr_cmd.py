"""Важное на экране по OCR (для окон, где UI Automation пуст: игры, Electron, удалёнка).
«важное на экране», «что важно на экране», «найди текст <слово>» — распознать экран, озвучить важное,
подсветить рамками. Скриншот живёт только в памяти (на диск и в Telegram не уходит).
Текст экрана модели не передаётся. Пакеты: rapidocr_onnxruntime, pillow (как для «прочитай экран»)."""
import re

try:
    from skill_registry import background
except Exception:
    import threading

    def background(f):
        def w(*a, **k):
            threading.Thread(target=f, args=a, kwargs=k, daemon=True).start()
        return w

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

from skills import uia_cmd as U

import ocr_engine


def _ocr(img):
    """Возвращает [{'name','rect','score','kind','pwd','enabled','focused'}]."""
    res = ocr_engine.recognize(img)
    items = []
    for box, text, conf in (res or []):
        try:
            if float(conf) < 0.6:
                continue
        except Exception:
            continue
        t = (text or "").strip()
        if len(t) < 2 or U.SECRET_NAME.search(t):
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append({"kind": "TextControl", "name": t, "rect": (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))),
                      "enabled": True, "focused": False, "pwd": False,
                      "score": U.score("ButtonControl" if U.ACTION.match(t) else "TextControl", t)})
    return items


def _grab():
    """Скриншот основного экрана в памяти. Окна менеджеров паролей и банков не читаем."""
    try:
        import uiautomation as auto
        top = auto.GetForegroundControl().GetTopLevelControl()
        if U._blocked(top.Name):
            return None, "Сэр, это окно с паролями или банком, экран не читаю."
    except Exception:
        pass
    try:
        from PIL import ImageGrab
        import numpy as np
        return np.array(ImageGrab.grab().convert("RGB")), None
    except Exception as e:
        return None, f"Сэр, не получилось сделать снимок экрана: {e}"


def _items():
    img, err = _grab()
    if err:
        say_text(err)
        return None
    try:
        return _ocr(img)
    except Exception as e:
        say_text(f"Сэр, распознавание не удалось: {e}")
        return None


@background
def act_ocr_important():
    items = _items()
    if items is None:
        print("[ocr] первые фрагменты:", [i["name"][:30] for i in items[:20]])
        return
    imp = sorted((i for i in items if i["score"] >= 3), key=lambda i: -i["score"])[:5]
    if not imp:
        say_text(f"Сэр, на экране {len(items)} фрагментов текста, важного не вижу.")
        return
    say_text("Важное на экране: " + "; ".join(f"«{i['name'][:50]}»" for i in imp[:3]) + ".")
    U.highlight(imp)


@background
def act_ocr_find(text=""):
    word = re.sub(r"^.*?(найди текст|найди надпись|найди на экране текст)\s*", "", (text or "").lower()).strip()
    if not word:
        say_text("Сэр, какой текст искать?")
        return
    items = _items()
    if items is None:
        return
    hits = U.find_items(items, word)
    if not hits:
        say_text(f"Сэр, «{word}» на экране не нашёл.")
        return
    say_text(f"Нашёл: {len(hits)}. Подсвечиваю.")
    U.highlight(hits[:5])


COMMANDS = [
    (["важное на экране", "что важно на экране", "что важного на экране"], act_ocr_important),
    (["найди текст", "найди надпись"], act_ocr_find),
]
TITLES = {act_ocr_important: "важное на экране", act_ocr_find: "поиск текста на экране"}
