"""Чтение окон через UI Automation (только чтение, без кликов).
«что в окне», «что важно в окне» — коротко озвучить важное и подсветить рамками на 4 секунды.
«найди в окне <слово>» — есть ли такой элемент, подсветить.
Полный список элементов: output\\uia_window.md. Значения полей ввода НЕ читаются, пароли и
менеджеры паролей/банки блокируются. Модели текст окна не передаётся как инструкция; названия элементов получает 
только look_cmd по явным фразам («вот тут», «что мне нажать»), как данные в кавычках. 
Нужен пакет:  pip install uiautomation"""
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

try:
    import uiautomation as auto
except Exception:
    auto = None

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "output")
MAX_NODES = 500
MAX_DEPTH = 8
TIME_LIMIT = 2.5
HIGHLIGHT_SEC = 4
BLOCK = ("keepass", "bitwarden", "1password", "lastpass", "password", "парол", "банк", "bank",
         "wallet", "кошел", "sber", "сбер", "privat", "приват", "monobank", "paypal", "кредит")
SECRET_NAME = re.compile(r"парол|password|token|токен|секрет|secret|api.?key|pin\b|cvv|card number|номер карты", re.I)
ALERT = re.compile(r"ошибк|предупрежд|внимани|не удалось|сбой|отказ|нет доступа|error|warning|failed|denied|"
                   r"critical|fatal|exception|обновлен|update available|истек|expired|осталось мало|low", re.I)
ACTION = re.compile(r"^(ok|ок|да|нет|yes|no|cancel|отмена|сохранить|save|применить|apply|закрыть|close|"
                    r"установить|install|разрешить|allow|запретить|block|продолжить|continue|далее|next|"
                    r"отправить|send|удалить|delete|выполнить|run)$", re.I)
KIND = {"ButtonControl": "кнопка", "EditControl": "поле", "HyperlinkControl": "ссылка",
        "CheckBoxControl": "флажок", "ComboBoxControl": "список", "TabItemControl": "вкладка",
        "MenuItemControl": "пункт меню", "RadioButtonControl": "переключатель",
        "TextControl": "текст", "ListItemControl": "элемент списка", "WindowControl": "окно"}


def _blocked(*texts):
    s = " ".join(t or "" for t in texts).lower()
    return any(b in s for b in BLOCK)


def score(kind, name, focused=False, enabled=True, is_password=False):
    """Оценка важности элемента (0 = неважный). Чистая функция, без UI."""
    if is_password or not name:
        return 0
    n = name.strip()
    if not n or len(n) > 200:
        return 0
    s = 0
    if ALERT.search(n):
        s += 5
    if kind == "ButtonControl" and ACTION.match(n):
        s += 3
    if focused:
        s += 2
    if kind == "TextControl" and s:
        s += 1
    if kind in ("ButtonControl", "HyperlinkControl", "CheckBoxControl") and not enabled and s:
        s -= 1
    return s


def collect(root, limit=MAX_NODES, depth=MAX_DEPTH, tlimit=TIME_LIMIT):
    """Обход дерева в ширину. Значения полей не читаем. Возвращает список словарей."""
    items, queue, t0 = [], [(root, 0)], time.time()
    focused_rect = None
    try:
        fc = auto.GetFocusedControl()
        focused_rect = fc.BoundingRectangle if fc else None
    except Exception:
        pass
    while queue and len(items) < limit and time.time() - t0 < tlimit:
        ctl, d = queue.pop(0)
        try:
            kind = ctl.ControlTypeName
            name = ctl.Name or ""
            r = ctl.BoundingRectangle
            enabled = bool(ctl.IsEnabled)
            offscreen = bool(ctl.IsOffscreen)
            pwd = bool(getattr(ctl, "IsPassword", False))
            if kind == "EditControl" and (pwd or SECRET_NAME.search(name)):
                pwd = True
            if not offscreen:
                foc = bool(focused_rect and r and (r.left, r.top, r.right, r.bottom) ==
                           (focused_rect.left, focused_rect.top, focused_rect.right, focused_rect.bottom))
                items.append({"kind": kind, "name": "" if pwd else name, "rect": (r.left, r.top, r.right, r.bottom),
                              "enabled": enabled, "focused": foc, "pwd": pwd,
                              "score": score(kind, name, foc, enabled, pwd)})
            if d < depth:
                for ch in ctl.GetChildren():
                    queue.append((ch, d + 1))
        except Exception:
            continue
    return items


def _window():
    if auto is None:
        return None, "Сэр, не установлен пакет uiautomation. Команда: pip install uiautomation."
    try:
        w = auto.GetForegroundControl()
        top = w.GetTopLevelControl() if w else None
        if top is None:
            return None, "Сэр, не вижу активного окна."
        title = top.Name or "без названия"
        try:
            proc = top.ProcessId
        except Exception:
            proc = 0
        if _blocked(title):
            return None, "Сэр, это окно с паролями или банком, я его не читаю."
        return (top, title), None
    except Exception as e:
        return None, f"Сэр, не удалось прочитать окно: {e}"


def _dump(title, items):
    try:
        os.makedirs(OUT, exist_ok=True)
        lines = [f"# Окно: {title}", f"Элементов: {len(items)}", ""]
        for it in items:
            if not it["name"] and not it["pwd"]:
                continue
            tag = " [ВАЖНО]" if it["score"] >= 3 else ""
            nm = "[скрыто]" if it["pwd"] else it["name"]
            lines.append(f"- {KIND.get(it['kind'], it['kind'])}: {nm}{tag}")
        with open(os.path.join(OUT, "uia_window.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except Exception:
        pass


def hud_items(items):
    """Элементы -> для overlay: рамка + подпись «вид: название»; цвет: красный = ошибка/предупреждение,
    жёлтый = кнопка действия, голубой = остальное. Названия секретов и пароли без подписи."""
    out = []
    for i in items:
        if not i.get("rect"):
            continue
        name = (i.get("name") or "").strip()
        if i.get("pwd") or SECRET_NAME.search(name):
            name = ""
        color = "alert" if ALERT.search(name) else "action" if ACTION.match(name) else "info"
        label = f"{KIND.get(i.get('kind'), 'элемент')}: {name}" if name else ""
        out.append({"rect": i["rect"], "label": label, "color": color})
    return out


def highlight(items, sec=HIGHLIGHT_SEC):
    """HUD поверх экрана (overlay.py): уголки и подписи. Ошибки пишем в консоль, а не глотаем."""
    hud = hud_items(items)
    if not hud:
        return False
    try:
        import overlay
        return overlay.show(hud, sec)
    except Exception as e:
        print("[подсветка] не получилась:", repr(e))
        return False


def _summary(title, items):
    named = [i for i in items if i["name"]]
    btn = sum(1 for i in named if i["kind"] == "ButtonControl")
    fields = sum(1 for i in items if i["kind"] == "EditControl")
    imp = sorted((i for i in items if i["score"] >= 3), key=lambda i: -i["score"])[:3]
    parts = [f"Окно «{title[:50]}»: {btn} кнопок, {fields} полей ввода."]
    if imp:
        parts.append("Важное: " + "; ".join(f"{KIND.get(i['kind'], 'элемент')} «{i['name'][:50]}»" for i in imp) + ".")
    else:
        parts.append("Ничего тревожного не вижу.")
    if len(named) < 5:
        parts.append("Элементов мало, окно рисует себя само. Скажите «прочитай экран», это распознавание текста.")
    return " ".join(parts), imp


@background
def act_uia_window():
    w, err = _window()
    if err:
        say_text(err)
        return
    top, title = w
    items = collect(top)
    _dump(title, items)
    text, imp = _summary(title, items)
    say_text(text)
    highlight(imp)


@background
def act_uia_important():
    w, err = _window()
    if err:
        say_text(err)
        return
    top, title = w
    items = collect(top)
    imp = sorted((i for i in items if i["score"] >= 3), key=lambda i: -i["score"])[:5]
    if not imp:
        say_text("Сэр, важного в окне не вижу.")
        return
    say_text("Важное: " + "; ".join(f"«{i['name'][:50]}»" for i in imp[:3]) + ".")
    highlight(imp)


def find_items(items, word):
    w = word.lower().strip()
    return [i for i in items if i["name"] and w in i["name"].lower() and not i["pwd"]]


@background
def act_uia_find(text=""):
    word = re.sub(r"^.*?(найди в окне|найди на экране|покажи в окне)\s*", "", (text or "").lower()).strip()
    if not word:
        say_text("Сэр, что искать в окне?")
        return
    w, err = _window()
    if err:
        say_text(err)
        return
    top, title = w
    hits = find_items(collect(top), word)
    if not hits:
        say_text(f"Сэр, «{word}» в окне не нашёл.")
        return
    say_text(f"Нашёл: {len(hits)}. Подсвечиваю.")
    highlight(hits[:5])


COMMANDS = [
    (["что важно в окне", "что важного в окне", "важное в окне"], act_uia_important),
    (["что в окне", "что в этом окне", "прочитай окно", "опиши окно"], act_uia_window),
    (["найди в окне", "найди на экране", "покажи в окне"], act_uia_find),
]
TITLES = {act_uia_window: "чтение окна", act_uia_important: "важное в окне", act_uia_find: "поиск в окне"}
