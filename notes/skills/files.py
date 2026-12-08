"""Поиск файлов по названию голосом. Только чтение: ничего не удаляется и не запускается.
«Джарвис, найди файл договор»  →  «Джарвис, открой найденный».
Программы и скрипты (.exe, .bat, .py ...) не запускаются: для них открывается папка с выделенным файлом."""
import difflib
import heapq
import os
import re
import subprocess
import threading
import time

from jarvis_audio import say_text

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.expanduser("~")
SEARCH_ROOTS = [PROJECT] + [os.path.join(HOME, n) for n in ("Desktop", "Documents", "Downloads", "Рабочий стол", "Документы", "Загрузки")]
EXTRA_ROOTS = []   # свои папки, например [r"D:\Документы", r"E:\Проекты"]
SKIP_DIRS = {"venv", ".venv", "__pycache__", "node_modules", ".git", "site-packages", "models",
             "windows", "program files", "program files (x86)", "appdata"}
MAX_SECONDS = 15
MAX_RESULTS = 5
MIN_SCORE = 0.62
# программы и скрипты: «открыть» = только показать в проводнике, не запускать
NO_RUN = {".exe", ".bat", ".cmd", ".com", ".msi", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".scr",
          ".lnk", ".reg", ".hta", ".jar", ".dll", ".py", ".pyw", ".sh"}
EXT_WORDS = {"питон": [".py"], "пайтон": [".py"], "пдф": [".pdf"], "ворд": [".docx", ".doc"],
             "эксель": [".xlsx", ".xls", ".csv"], "блокнот": [".txt"], "текстовый": [".txt"],
             "картинку": [".png", ".jpg", ".jpeg"], "фото": [".jpg", ".jpeg", ".png"]}
NOISE = {"найди", "найти", "найдите", "поищи", "поиск", "файл", "файлы", "документ", "где", "лежит", "называется",
         "мне", "пожалуйста", "покажи", "с", "названием", "под", "именем"}

_RU = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
               ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
                "u", "f", "h", "c", "ch", "sh", "sh", "", "y", "", "e", "u", "ya"]))
_found = []   # результат последнего поиска (полные пути)


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


def _variants(q: str) -> list:
    """Запрос как есть и в латинской транслитерации (голос слышит «ворк мод», а файл work_mode)."""
    base = "".join(_RU.get(c, c) for c in q.lower())
    return [_norm(q), _norm(base), _norm(base.replace("v", "w"))]


def parse_query(cmd: str):
    words = [w for w in re.findall(r"[\w.]+", cmd.lower()) if w not in NOISE]
    exts = []
    rest = []
    for w in words:
        if w in EXT_WORDS:
            exts += EXT_WORDS[w]
        else:
            rest.append(w)
    return " ".join(rest), exts


def _score(name_norm: str, query: str, variants: list, words: list) -> float:
    best = 0.0
    for v in variants:
        if not v:
            continue
        if v == name_norm:
            return 1.0
        if v in name_norm:
            best = max(best, 0.95)
        elif len(v) >= 4:
            best = max(best, difflib.SequenceMatcher(None, v, name_norm).ratio())
    if len(words) > 1 and all(any(x in name_norm for x in _variants(w)[:3] if x) for w in words):
        best = max(best, 0.9)
    return best


def search(query: str, exts=(), roots=None, max_seconds=MAX_SECONDS) -> list:
    variants = _variants(query)
    words = query.split()
    start, heap, n = time.time(), [], 0
    stack = [r for r in (roots or SEARCH_ROOTS + EXTRA_ROOTS) if os.path.isdir(r)]
    while stack and time.time() - start < max_seconds:
        folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.name.lower() not in SKIP_DIRS and not e.name.startswith((".", "$")):
                        stack.append(e.path)
                    continue
                stem, ext = os.path.splitext(e.name)
                if exts and ext.lower() not in exts:
                    continue
                sc = _score(_norm(stem), query, variants, words)
                if sc >= MIN_SCORE:
                    n += 1
                    heapq.heappush(heap, (sc, e.stat().st_mtime, e.path))
                    if len(heap) > MAX_RESULTS:
                        heapq.heappop(heap)
            except OSError:
                continue
    return [p for _, _, p in sorted(heap, reverse=True)]


def act_find_file(cmd: str = ""):
    query, exts = parse_query(cmd)
    if not query:
        say_text("Сэр, какой файл найти? Скажите: найди файл, и название.")
        return

    def work():
        global _found
        say_text("Ищу.")
        _found = search(query, exts)
        if not _found:
            say_text("Сэр, ничего похожего не нашёл.")
            return
        for p in _found:
            print("[файл]", p)
        first = _found[0]
        folder = os.path.basename(os.path.dirname(first)) or os.path.dirname(first)
        extra = f" Ещё вариантов: {len(_found) - 1}, они в окне логов." if len(_found) > 1 else ""
        say_text(f"Нашёл {os.path.basename(first)}, в папке {folder}.{extra} Скажите: открой найденный.")

    threading.Thread(target=work, daemon=True).start()


def act_open_found(cmd: str = ""):
    if not _found:
        say_text("Сэр, сначала скажите, какой файл найти.")
        return
    path = _found[0]
    if not os.path.exists(path):
        say_text("Сэр, этот файл уже не на месте.")
        return
    try:
        if os.path.splitext(path)[1].lower() in NO_RUN:
            subprocess.Popen(["explorer", f"/select,{path}"])  # показать, а не запускать
            say_text("Это программа или скрипт, сэр. Запускать не буду, показал в проводнике.")
        else:
            os.startfile(path)
            say_text("Открываю.")
    except (OSError, AttributeError) as e:
        print("[!] Не удалось открыть:", type(e).__name__)
        say_text("Не получилось открыть файл.")
