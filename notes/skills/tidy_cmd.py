"""Уборка заметок и планов голосом: отметить выполненным, удалить, вернуть удалённое.
Заметки (memory.db) и планы/напоминания (tasks.json). Только ваши записи, по номеру, слову или «последняя».
Удаление одной записи сразу, с озвучкой что удалено, и можно вернуть: «верни удалённое» (держится в памяти до перезапуска).
Массовое («все заметки», «выполненные», «просроченные планы») только после «подтверждаю».
Секретные заметки вслух не читаются. Номер 1 = самая новая заметка / ближайший по времени план.

Заметки:  «заметки по номерам», «заметка выполнена [номер|слово]», «удали заметку [последнюю|номер два|про слово]»,
          «удали выполненные заметки», «удали все заметки»
Планы:    «планы по номерам», «удали план/напоминание [номер|слово|последнее]», «удали просроченные планы»
Вернуть:  «верни удалённое»"""
import re
import sqlite3
import threading
from datetime import datetime

try:
    from skill_registry import background
except Exception:
    def background(f):
        def w(*a, **k):
            threading.Thread(target=f, args=a, kwargs=k, daemon=True).start()
        return w

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

import memory_db

NUMS = {"один": 1, "одну": 1, "первую": 1, "первая": 1, "первое": 1, "первый": 1, "два": 2, "две": 2, "вторую": 2,
        "второе": 2, "второй": 2, "три": 3, "третью": 3, "третье": 3, "четыре": 4, "четвёртую": 4, "четвертую": 4,
        "пять": 5, "пятую": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10}
STOP = set("""дали удалил удалите удалила удаляй уберите удали удалить убери убрать очисти очистить заметку заметки заметка заметок план планы план план напоминание
напоминания напоминанию про об о это номер под выполнена выполнено выполненную выполненные выполнил сделана готова отметь
отметить последнюю последнее последний джарвис пожалуйста мне мою моё мой все всё самую новую по с со в на""".split())
_UNDO = {"kind": None, "items": []}
_lock = threading.Lock()


# ---------------- общее ----------------
def _spoken(text):
    """Что можно произнести: секреты скрыты."""
    try:
        if memory_db.is_secret(text):
            return "секретная запись"
    except Exception:
        pass
    t = " ".join((text or "").split())
    return t if len(t) <= 60 else t[:57].rstrip() + "…"


def parse_number(cmd):
    m = re.search(r"\d+", cmd or "")
    if m:
        return int(m.group())
    for w in re.findall(r"\w+", (cmd or "").lower()):
        if w in NUMS:
            return NUMS[w]
    return None


def keyword(cmd):
    """Слова поиска после вычеркивания служебных. '' если нет."""
    words = [w for w in re.findall(r"\w+", (cmd or "").lower()) if w not in STOP and w not in NUMS and not w.isdigit()]
    return " ".join(words)


def _stem(w):
    """Основа слова для поиска в падежах: «маму»/«маме» -> «мам», «молоко»/«молока» -> «моло»."""
    return w[:min(5, max(3, len(w) - 2))]


def _match(text, kw):
    """Все слова запроса встречаются в тексте как начала слов (по основе: падежи)."""
    toks = re.findall(r"\w+", (text or "").lower())
    return all(any(t.startswith(_stem(w)) for t in toks) for w in kw.split())


def pick(entries, cmd):
    """entries: список строк в порядке 1..N. -> (индексы, пояснение). Правила: «последн» -> №1, число -> N-я, слово -> поиск."""
    low = (cmd or "").lower()
    n = parse_number(low)
    kw = keyword(low)
    if n is not None and not kw:
        return ([n - 1], "") if 1 <= n <= len(entries) else ([], f"Записи номер {n} нет, всего {len(entries)}.")
    if kw:
        hits = [i for i, t in enumerate(entries) if _match(t, kw)]
        if len(hits) == 1:
            return hits, ""
        if not hits:
            return [], f"Не нашёл «{kw}»."
        return [], f"Нашёл {len(hits)} записей со словом «{kw}». Скажите номер: сначала «по номерам»."
    if "последн" in low or "нов" in low or not low.strip():
        return ([0], "") if entries else ([], "Пусто.")
    return [], "Какую именно? Скажите номер, слово или «последнюю»."


# ---------------- заметки ----------------
def _conn():
    c = sqlite3.connect(memory_db.DB_PATH)
    memory_db.init_db()
    try:
        c.execute("ALTER TABLE notes ADD COLUMN done INTEGER DEFAULT 0")
        c.commit()
    except sqlite3.OperationalError:
        pass                                            # колонка уже есть
    return c


def notes():
    """[(id, text, created, done)] от новых к старым."""
    with _conn() as c:
        return [(i, t, s, int(d or 0)) for i, t, s, d in c.execute(
            "SELECT id, text, created_at, done FROM notes ORDER BY id DESC")]


def _forget_vec(text):
    """Убрать из смыслового индекса, если такого же текста нет в других заметках/фактах (иначе оставляем)."""
    try:
        import memory_vec
        with _conn() as c:
            same = c.execute("SELECT (SELECT COUNT(*) FROM notes WHERE text=?) + (SELECT COUNT(*) FROM facts WHERE fact=?)",
                             (text, text)).fetchone()[0]
        if same == 0:
            memory_vec.remove(text)
    except Exception as e:
        print("[уборка] индекс:", type(e).__name__)


def delete_notes(rows):
    """rows из notes(). Запоминает для «верни удалённое». -> число удалённых."""
    if not rows:
        return 0
    with _conn() as c:
        c.executemany("DELETE FROM notes WHERE id=?", [(r[0],) for r in rows])
        c.commit()
    for r in rows:
        _forget_vec(r[1])
    with _lock:
        _UNDO["kind"], _UNDO["items"] = "notes", [(r[1], r[2], r[3]) for r in rows]
    return len(rows)


def mark_done(rows, flag=1):
    with _conn() as c:
        c.executemany("UPDATE notes SET done=? WHERE id=?", [(flag, r[0]) for r in rows])
        c.commit()


def _fmt_note(r):
    return ("✓ " if r[3] else "") + _spoken(r[1])


def act_notes_numbered(cmd=""):
    rows = notes()[:6]
    if not rows:
        say_text("Сэр, заметок нет.")
        return
    say_text("Заметки. " + ". ".join(f"{i}: {_fmt_note(r)}" for i, r in enumerate(rows, 1)) + ".")


def _select_notes(cmd):
    rows = notes()
    idx, why = pick([r[1] for r in rows], cmd)
    return [rows[i] for i in idx], why


def act_note_done(cmd=""):
    sel, why = _select_notes(cmd)
    if not sel:
        say_text("Сэр. " + why)
        return
    mark_done(sel)
    say_text("Отметил выполненной: " + _spoken(sel[0][1]) + ". Удалить выполненные: «удали выполненные заметки».")


def act_note_delete(cmd=""):
    sel, why = _select_notes(cmd)
    if not sel:
        say_text("Сэр. " + why)
        return
    delete_notes(sel)
    say_text("Удалил заметку: " + _spoken(sel[0][1]) + ". Вернуть: «верни удалённое».")


def act_delete_done_notes(cmd=""):
    rows = [r for r in notes() if r[3]]
    if not rows:
        say_text("Сэр, выполненных заметок нет.")
        return
    say_text(f"Удалил выполненных заметок: {delete_notes(rows)}. Вернуть: «верни удалённое».")


def act_delete_all_notes(cmd=""):
    rows = notes()
    if not rows:
        say_text("Сэр, заметок нет.")
        return
    say_text(f"Удалил заметок: {delete_notes(rows)}. Вернуть: «верни удалённое».")


# ---------------- планы ----------------
def _store():
    import planner
    return planner.TaskStore()


def _plan_label(t):
    cmd = t.get("command", "")
    label = cmd[4:].strip() if cmd.lower().startswith("say:") else (t.get("title") or cmd)
    return label.replace("Сэр, напоминание: ", "")


def plans():
    """Задачи по времени: (задача, подпись)."""
    ts = sorted(_store().load(), key=lambda t: (t.get("time", ""), t.get("id", "")))
    return [(t, _plan_label(t)) for t in ts]


def stale(t, now=None):
    """Разовое и уже выполненное/просроченное: отмечено выполненным или время прошло (больше окна планировщика)."""
    if not t.get("once"):
        return False
    now = now or datetime.now()
    if t.get("last"):
        return True
    try:
        hh, mm = map(int, t["time"].split(":"))
    except (KeyError, ValueError):
        return False
    days = t.get("days", [])
    if days and now.weekday() not in days:
        return False
    return (now - now.replace(hour=hh, minute=mm, second=0, microsecond=0)).total_seconds() > 15 * 60


def delete_plans(tasks):
    if not tasks:
        return 0
    ids = {t["id"] for t in tasks}
    st = _store()
    with st.lock:
        st.save([t for t in st.load() if t["id"] not in ids])
    with _lock:
        _UNDO["kind"], _UNDO["items"] = "plans", [dict(t) for t in tasks]
    return len(tasks)


def act_plans_numbered(cmd=""):
    ps = plans()[:6]
    if not ps:
        say_text("Сэр, планов и напоминаний нет.")
        return
    say_text("Планы. " + ". ".join(f"{i}: в {t.get('time', '?')} {_spoken(lbl)}" for i, (t, lbl) in enumerate(ps, 1)) + ".")


def act_plan_delete(cmd=""):
    ps = plans()
    low = (cmd or "").lower()
    if "последн" in low and parse_number(low) is None and not keyword(low):
        idx = [len(ps) - 1] if ps else []
        why = "Пусто."
    else:
        idx, why = pick([f"{lbl} {t.get('title', '')}" for t, lbl in ps], cmd)
    if not idx:
        say_text("Сэр. " + why)
        return
    t, lbl = ps[idx[0]]
    delete_plans([t])
    say_text(f"Удалил: в {t.get('time', '?')} {_spoken(lbl)}. Вернуть: «верни удалённое».")


def act_delete_stale_plans(cmd=""):
    rows = [t for t, _ in plans() if stale(t)]
    if not rows:
        say_text("Сэр, выполненных и просроченных планов нет.")
        return
    say_text(f"Удалил планов: {delete_plans(rows)}. Вернуть: «верни удалённое».")


# ---------------- вернуть ----------------
def act_undo(cmd=""):
    with _lock:
        kind, items = _UNDO["kind"], list(_UNDO["items"])
        _UNDO["kind"], _UNDO["items"] = None, []
    if not kind or not items:
        say_text("Сэр, возвращать нечего.")
        return
    if kind == "notes":
        with _conn() as c:
            for text, created, done in reversed(items):       # старые первыми: порядок id сохраняется
                c.execute("INSERT INTO notes (text, created_at, done) VALUES (?, ?, ?)", (text, created, done))
            c.commit()
        for text, _, _ in items:
            memory_db._index(text, "note")
        say_text(f"Вернул заметок: {len(items)}.")
    else:
        st = _store()
        with st.lock:
            have = {t["id"] for t in st.load()}
            st.save(st.load() + [t for t in items if t["id"] not in have])
        say_text(f"Вернул планов: {len(items)}.")


COMMANDS = [
    # массовое: раньше одиночного, иначе «удали выполненные заметки» уйдёт как «удали заметку …»
    (("удал", "выполнен", "заметк"), act_delete_done_notes),
    (("очист", "выполнен", "заметк"), act_delete_done_notes),
    (("удал", "все", "заметк"), act_delete_all_notes),
    (("удал", "всё", "заметк"), act_delete_all_notes),
    (("очист", "все", "заметк"), act_delete_all_notes),
    (("удал", "просрочен", "план"), act_delete_stale_plans),
    (("очист", "просрочен", "план"), act_delete_stale_plans),
    (("удал", "выполнен", "план"), act_delete_stale_plans),
    (("очист", "выполнен", "план"), act_delete_stale_plans),
    (("удал", "заметк"), act_note_delete),
    (("убер", "заметк"), act_note_delete),
    (["дали заметку", "дали заметки", "удалил заметку", "удали заметки"], act_note_delete),   # Vosk: «удали» -> «дали»
    (("удал", "план"), act_plan_delete),
    (("удал", "напоминан"), act_plan_delete),
    (["дали план", "дали напоминание", "удалил план", "удалил напоминание"], act_plan_delete),
    (["заметка выполнена", "заметку выполнил", "заметка готова", "заметка сделана", "отметь заметку"], act_note_done),
    (["заметки по номер", "заметки панамер", "заметки по нумер", "пронумеруй заметки", "номера заметок"], act_notes_numbered),   # Vosk: «по номеру/номера/панамера»
    (["планы по номер", "планы панамер", "пронумеруй план", "пронумеруй напоминан", "список напоминаний"], act_plans_numbered),
    (["верни удалённое", "верни удаленное", "восстанови заметку", "верни заметку", "восстанови напоминание",
      "верни напоминание"], act_undo),
]
HARD = {act_delete_done_notes, act_delete_all_notes, act_delete_stale_plans}
CONFIRM = {act_delete_done_notes: "Удалить все выполненные заметки? Скажите: подтверждаю.",
           act_delete_all_notes: "Удалить ВСЕ заметки? Скажите: подтверждаю.",
           act_delete_stale_plans: "Удалить выполненные и просроченные планы? Скажите: подтверждаю."}
TITLES = {act_notes_numbered: "заметки по номерам", act_note_done: "заметка выполнена", act_note_delete: "удаление заметки",
          act_delete_done_notes: "удаление выполненных заметок", act_delete_all_notes: "удаление всех заметок",
          act_plans_numbered: "планы по номерам", act_plan_delete: "удаление плана",
          act_delete_stale_plans: "удаление просроченных планов", act_undo: "вернуть удалённое"}
