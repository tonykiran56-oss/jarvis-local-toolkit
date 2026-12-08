"""«Что у меня по X»: один вопрос ищет сразу в заметках, фактах («запомни») и планах/напоминаниях.
Смысловой поиск (memory_vec, если доступен) плюс поиск по словам в самих таблицах, так что работает и без модели смысла.
Только чтение. Секретные записи вслух не читаются (говорится, что такие есть). Результат только озвучивается.
Фразы: «что у меня по молоку», «что у меня про отпуск», «что есть по работе», «найди у меня маму»."""
import functools
import re
import sqlite3
import threading

try:
    from skill_registry import background
except Exception:
    def background(f):
        @functools.wraps(f)
        def w(*a, **k):
            threading.Thread(target=f, args=a, kwargs=k, daemon=True).start()
        return w

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

import memory_db

PER_KIND = 3             # сколько записей каждого вида озвучиваем
ITEM_LEN = 70
MAX_SEMANTIC = 8
_LEAD = re.compile(r"^.*?(?:что\s+у\s+(?:меня|нас)|что\s+есть|что\s+там|найди\s+у\s+меня|что\s+я\s+записывал)\s*"
                   r"(?:(?:по|про|насч[её]т|о|об|обо)\s+)?", re.I)
_STOP = set("""что у меня нас есть по про о об обо насчёт насчет мне мой моя моё мои это этот эта эти там тут здесь
джарвис пожалуйста скажи расскажи все всё еще ещё в во на за из с со к ко у и а""".split())


def topic(cmd):
    t = _LEAD.sub("", (cmd or "").lower(), count=1)
    words = [w for w in re.findall(r"\w+", t) if w not in _STOP]
    return " ".join(words)


def _stem(w):
    return w[:min(5, max(3, len(w) - 2))]


def _match(text, q):
    toks = re.findall(r"\w+", (text or "").lower())
    return all(any(t.startswith(_stem(w)) for t in toks) for w in q.split())


def _short(t):
    t = " ".join((t or "").split())
    return t if len(t) <= ITEM_LEN else t[:ITEM_LEN - 1].rstrip() + "…"


def _is_secret(t):
    try:
        return bool(memory_db.is_secret(t))
    except Exception:
        return False


def _rows(table, col):
    memory_db.init_db()
    with sqlite3.connect(memory_db.DB_PATH) as c:
        try:
            return [r[0] for r in c.execute(f"SELECT {col} FROM {table} ORDER BY id DESC")]
        except sqlite3.OperationalError:
            return []


def _plans():
    import planner
    out = []
    for t in planner.TaskStore().load():
        if not t.get("enabled", True):
            continue
        cmd = t.get("command", "")
        label = cmd[4:].strip() if cmd.lower().startswith("say:") else (t.get("title") or cmd)
        out.append((t.get("time", ""), label.replace("Сэр, напоминание: ", ""), t.get("title", "")))
    return sorted(out)


def _semantic(q):
    """[(kind, text, secret)] из смыслового индекса; пусто, если модели смысла нет."""
    try:
        import memory_vec
        return [(r.get("kind", "fact"), r["text"], bool(r.get("secret"))) for r in memory_vec.search(q, MAX_SEMANTIC)]
    except Exception as e:
        print("[что у меня] смысловой поиск недоступен:", type(e).__name__)
        return []


def gather(q):
    """-> {'notes': [...], 'facts': [...], 'plans': [(time, label)], 'hidden': число секретных}. Без повторов."""
    res = {"notes": [], "facts": [], "plans": [], "hidden": 0}
    seen = set()

    def add(kind, text, secret=False):
        key = (kind, " ".join(text.split()).lower())
        if key in seen:
            return
        seen.add(key)
        if secret or _is_secret(text):
            res["hidden"] += 1
            return
        res["notes" if kind == "note" else "facts"].append(text)

    for kind, text, secret in _semantic(q):
        add(kind, memory_db._clean_fact(text) if kind == "fact" else text, secret)
    for text in _rows("notes", "text"):
        if _match(text, q):
            add("note", text)
    for text in _rows("facts", "fact"):
        t = memory_db._clean_fact(text)
        if _match(t, q):
            add("fact", t)
    try:
        res["plans"] = [(tm, lbl) for tm, lbl, title in _plans() if _match(lbl + " " + title, q)]
    except Exception as e:
        print("[что у меня] планы:", repr(e))
    return res


def compose(q, res):
    parts = []
    for title, items in (("заметки", res["notes"]), ("факты", res["facts"]),
                         ("планы", [f"в {tm} {lbl}" for tm, lbl in res["plans"]])):
        if items:
            more = f" и ещё {len(items) - PER_KIND}" if len(items) > PER_KIND else ""
            parts.append(f"{title}: " + "; ".join(_short(i) for i in items[:PER_KIND]) + more)
    tail = ""
    if res["hidden"]:
        tail = " Есть ещё секретные записи, вслух не читаю."
    if not parts:
        return f"Сэр, по «{q}» ничего не нашёл ни в заметках, ни в памяти, ни в планах." + tail
    return f"По «{q}»: " + ". ".join(parts) + "." + tail


@background
def act_about(cmd=""):
    q = topic(cmd)
    if not q:
        say_text("Сэр, по какой теме искать? Например: «что у меня по отпуску».")
        return
    say_text(compose(q, gather(q)))


COMMANDS = [
    (["что у меня по", "что у меня про", "что у меня насчёт", "что у меня насчет", "что у меня о ", "что у нас по",
      "что у нас про", "что есть по", "что есть про", "найди у меня", "что я записывал про", "что я записывал по"], act_about),
]
TITLES = {act_about: "поиск по заметкам, памяти и планам"}
