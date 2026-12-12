"""Нажатия в окнах по белому списку (UI Automation, без мыши).
«нажми <кнопка>»: только кнопки/ссылки/вкладки/флажки из uia_clicks.json.
allow = нажимается сразу, confirm = сначала «подтверждаю нажатие», всё остальное и deny = отказ.
Окна с паролями/банками блокируются. Каждое нажатие пишется в output\\uia_clicks.log.
Текст окна и распознанный текст модели не передаются."""
import json
import os
import re
import time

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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.path.join(ROOT, "uia_clicks.json")
LOG = os.path.join(U.OUT, "uia_clicks.log")
CONFIRM_SEC = 20
DEFAULT = {
    "allow": ["ok", "ок", "да", "нет", "отмена", "cancel", "закрыть", "close", "сохранить", "save", "применить",
              "apply", "далее", "next", "продолжить", "continue", "назад", "back", "открыть", "open",
              "пропустить", "skip", "обновить", "refresh", "найти", "search", "готово", "done"],
    "confirm": ["удалить", "delete", "отправить", "send", "установить", "install", "разрешить", "allow",
                "выполнить", "run", "перезагрузить", "restart", "выключить", "shut down", "очистить", "clear",
                "подтвердить", "confirm", "оплатить", "pay"],
    "deny": ["форматировать", "format", "пароль", "password", "войти", "sign in", "log in"],
}
CLICKABLE = ("ButtonControl", "HyperlinkControl", "TabItemControl", "CheckBoxControl",
             "RadioButtonControl", "MenuItemControl", "ListItemControl")
_ALIAS = {"ок": "ok", "да": "yes", "нет": "no", "отмена": "cancel", "закрыть": "close", "сохранить": "save",
          "применить": "apply", "далее": "next", "продолжить": "continue", "назад": "back", "открыть": "open",
          "пропустить": "skip", "удалить": "delete", "отправить": "send", "установить": "install",
          "разрешить": "allow", "выполнить": "run", "обновить": "refresh", "готово": "done"}
_pending = None   # {"name","title","until"}


def load_cfg():
    cfg = {k: list(v) for k, v in DEFAULT.items()}
    try:
        with open(CFG, encoding="utf-8") as f:
            d = json.load(f)
        for k in cfg:
            if isinstance(d.get(k), list):
                cfg[k] = [str(x).lower().strip() for x in d[k]]
    except FileNotFoundError:
        try:
            with open(CFG, "w", encoding="utf-8") as f:
                json.dump(DEFAULT, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
    except Exception as e:
        print("[нажатия] uia_clicks.json не прочитан, беру стандартный:", e)
    return cfg


def classify(name, cfg=None):
    """deny > confirm > allow > none. Сравнение по целому названию кнопки (без регистра)."""
    cfg = cfg or load_cfg()
    n = re.sub(r"[&_.…]+", "", (name or "")).lower().strip()
    for level in ("deny", "confirm", "allow"):
        if n in cfg[level]:
            return level
    return "none"


def _log(line):
    try:
        os.makedirs(U.OUT, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    except Exception:
        pass


def _invoke(ctl):
    """Только паттерны UIA, мышь не двигаем."""
    kind = ctl.ControlTypeName
    if kind == "CheckBoxControl":
        ctl.GetTogglePattern().Toggle()
    elif kind in ("TabItemControl", "RadioButtonControl", "ListItemControl"):
        ctl.GetSelectionItemPattern().Select()
    else:
        ctl.GetInvokePattern().Invoke()


def _names(word):
    w = word.lower().strip()
    back = {v: k for k, v in _ALIAS.items()}
    return {w, _ALIAS.get(w, w), back.get(w, w)}


def _candidates(top, word):
    names = _names(word)
    out = []
    for it_ctl in _walk(top):
        try:
            if it_ctl.ControlTypeName in CLICKABLE and it_ctl.IsEnabled and not it_ctl.IsOffscreen:
                n = re.sub(r"[&_.…]+", "", it_ctl.Name or "").lower().strip()
                if n in names:
                    out.append(it_ctl)
        except Exception:
            continue
    return out


def _walk(root, limit=500, depth=8, tlimit=2.5):
    t0, queue, n = time.time(), [(root, 0)], 0
    while queue and n < limit and time.time() - t0 < tlimit:
        c, d = queue.pop(0)
        n += 1
        yield c
        if d < depth:
            try:
                queue.extend((ch, d + 1) for ch in c.GetChildren())
            except Exception:
                pass


def _word(text):
    t = (text or "").lower()
    t = re.sub(r"^.*?\bнажми(?:те)?\b", "", t)                       # всё до «нажми» включительно
    t = re.sub(r"\b(?:в этом окне|в окне|на экране)\b", " ", t)      # где бы ни стояло
    t = re.sub(r"^\s*(?:на\s+)?(?:(?:кнопку|вкладку|ссылку)\s+)?", "", t)
    return " ".join(t.split()).strip(" .,!?")


def _do_click(top, title, word):
    cands = _candidates(top, word)
    if not cands:
        say_text(f"Сэр, кнопки «{word}» не вижу.")
        return
    if len(cands) > 1:
        say_text(f"Сэр, таких кнопок {len(cands)}, нажимать не буду. Подсвечиваю.")
        U.highlight([{"rect": (lambda r: (r.left, r.top, r.right, r.bottom))(c.BoundingRectangle)} for c in cands[:5]])
        return
    try:
        _invoke(cands[0])
        _log(f"НАЖАТО «{word}» в окне «{title[:60]}»")
        say_text("Нажал.")
    except Exception as e:
        _log(f"ОШИБКА «{word}» в «{title[:60]}»: {e!r}")
        say_text("Сэр, не получилось нажать.")


@background
def act_click(text=""):
    global _pending
    word = _word(text)
    if not word:
        say_text("Что нажать, сэр?")
        return
    w, err = U._window()
    if err:
        say_text(err)
        return
    top, title = w
    level = classify(word)
    if level in ("deny", "none"):
        _log(f"ОТКАЗ «{word}» ({level}) в «{title[:60]}»")
        say_text("Сэр, эту кнопку нажимать нельзя." if level == "deny"
                 else "Сэр, этой кнопки нет в белом списке. Добавьте её в uia_clicks.json.")
        return
    if level == "confirm":
        _pending = {"name": word, "title": title, "until": time.time() + CONFIRM_SEC}
        say_text(f"Нажать «{word}» в окне «{title[:40]}»? Скажите «подтверждаю нажатие».")
        return
    _do_click(top, title, word)


@background
def act_click_confirm():
    global _pending
    p, _pending = _pending, None
    if not p or time.time() > p["until"]:
        say_text("Сэр, подтверждать нечего.")
        return
    w, err = U._window()
    if err:
        say_text(err)
        return
    top, title = w
    if title != p["title"]:
        say_text("Сэр, окно сменилось, нажатие отменено.")
        return
    _do_click(top, title, p["name"])


def act_click_cancel():
    global _pending
    _pending = None
    say_text("Отменил.")


COMMANDS = [
    (["подтверждаю нажатие"], act_click_confirm),
    (["отмени нажатие", "отмена нажатия"], act_click_cancel),
    (["нажми"], act_click),
]
TITLES = {act_click: "нажатие кнопки", act_click_confirm: "подтверждение нажатия", act_click_cancel: "отмена нажатия"}
