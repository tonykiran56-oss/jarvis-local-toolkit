"""Браузер: открыть сайт (белый список), поиск в Google/YouTube, вкладки, заголовок активной вкладки.

Безопасность:
- сайты только из белого списка (SITES + ваш sites.json) или явный домен латиницей; только http/https;
- адрес передаётся браузеру аргументом (без оболочки), а не командной строкой;
- клавиши вкладок (Ctrl+T/W/Tab, F5, Alt+←) посылаются ТОЛЬКО если активное окно — браузер;
- «закрыть все вкладки» намеренно нет.
"""
import json
import os
import re
import subprocess
import urllib.parse
import webbrowser

try:
    from jarvis_audio import say_file, say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

    def say_file(n, t="", *a, **k):
        print("Джарвис:", t or n)

try:
    from skills.system import CHROME_PATHS, CHROME_ARGS
except Exception:
    CHROME_PATHS, CHROME_ARGS = [], []

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITES_FILE = os.path.join(BASE_DIR, "sites.json")
URL_OK = re.compile(r"^https?://[^\s]+$", re.I)
DOMAIN_OK = re.compile(r"^(?:[a-z0-9\-]{1,63}\.)+[a-z]{2,24}$")
MAX_QUERY = 200
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe", "vivaldi.exe", "yandex.exe"}
TITLE_SUFFIX = re.compile(r"\s+[-—–]\s+(Google Chrome|Microsoft\W+Edge|Mozilla Firefox|Opera|Brave|Vivaldi|Яндекс Браузер)(\s*-.*)?$", re.I)

SITES = {
    "ютуб": "https://www.youtube.com", "youtube": "https://www.youtube.com",
    "гугл": "https://www.google.com", "гитхаб": "https://github.com",
    "википеди": "https://ru.wikipedia.org", "почт": "https://mail.google.com",
    "карт": "https://www.google.com/maps", "переводчик": "https://translate.google.com",
    "коинмаркет": "https://coinmarketcap.com/ru/",
}
SEARCH = {  # куда отправить запрос
    "гугл": "https://www.google.com/search?q=", "google": "https://www.google.com/search?q=",
    "ютуб": "https://www.youtube.com/results?search_query=", "youtube": "https://www.youtube.com/results?search_query=",
}
FILLER = {"открой", "сайт", "страницу", "зайди", "на", "в", "пожалуйста", "джарвис", "покажи"}


def sites():
    res = dict(SITES)
    try:
        with open(SITES_FILE, encoding="utf-8") as f:
            for k, v in json.load(f).items():
                if isinstance(v, str) and URL_OK.match(v):
                    res[str(k).lower()] = v
                else:
                    print(f"sites.json: «{k}» пропущено (нужен адрес http/https)")
    except FileNotFoundError:
        pass
    except Exception as e:
        print("sites.json не читается:", repr(e))
    return res


# ---------------- открытие адреса ----------------
def _first_existing(paths):
    return next((p for p in paths if os.path.exists(p)), None)


def open_url(url):
    """Открыть адрес в Chrome с вашим профилем (как в system.py); без Chrome — браузер по умолчанию."""
    if not URL_OK.match(url or ""):
        print("[браузер] адрес отклонён:", url)
        return False
    chrome = _first_existing(CHROME_PATHS)
    try:
        if chrome:
            subprocess.Popen([chrome, *CHROME_ARGS, url],
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        else:
            webbrowser.open(url)
        return True
    except OSError as e:
        print("[браузер] не открылось:", repr(e))
        return False


# ---------------- слой Windows (подменяется в тестах) ----------------
class Win:
    def foreground(self):
        """(имя процесса, заголовок окна) активного окна."""
        import psutil
        import win32gui
        import win32process
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return "", ""
        try:
            name = psutil.Process(win32process.GetWindowThreadProcessId(hwnd)[1]).name().lower()
        except Exception:
            name = ""
        return name, win32gui.GetWindowText(hwnd)

    def keys(self, *vks):
        import ctypes
        u = ctypes.windll.user32
        for k in vks:
            u.keybd_event(k, 0, 0, 0)
        for k in reversed(vks):
            u.keybd_event(k, 0, 2, 0)


win = Win()
CTRL, SHIFT, ALT, TAB, T, W, F5, LEFT = 0x11, 0x10, 0x12, 0x09, 0x54, 0x57, 0x74, 0x25


def _in_browser():
    name, _ = win.foreground()
    if name in BROWSERS:
        return True
    say_text("Сначала активируйте окно браузера, сэр.")
    return False


def _ok():
    say_file("ack_gotovo", "Готово, сэр.")


# ---------------- разбор ----------------
def _words(cmd):
    return re.findall(r"[\w\-\.]+", cmd.lower())


def parse_site(cmd):
    """Адрес по фразе «открой сайт гитхаб» / «открой сайт example.com»; None, если нет в белом списке."""
    text = cmd.lower().replace(" точка ", ".")
    target = " ".join(w for w in _words(text) if w not in FILLER)
    if not target:
        return None
    if DOMAIN_OK.match(target.replace(" ", "")):
        return "https://" + target.replace(" ", "")
    for key, url in sites().items():
        if target.startswith(key[:max(3, len(key) - 2)]):
            return url
    return None


def parse_search(cmd):
    """(url поиска, запрос) из «найди в ютубе котиков» / «поищи в гугле погоду»; None, если нет."""
    low = cmd.lower()
    m = re.search(r"\b(?:найди|поищи|ищи|поиск)\s+(?:мне\s+)?(?:в|на)\s+(\w+)\s+(.+)$", low)
    if not m:
        return None
    engine, q = m.group(1), m.group(2).strip(" .!?,")[:MAX_QUERY]
    for key, base in SEARCH.items():
        if engine.startswith(key[:max(3, len(key) - 2)]) and q:
            return base + urllib.parse.quote(q), q
    return None


def clean_title(title):
    return TITLE_SUFFIX.sub("", title or "").strip()


# ---------------- действия ----------------
def act_open_site(cmd=""):
    url = parse_site(cmd)
    if not url:
        say_text("Такого сайта нет в списке. Добавьте его в sites.json.")
        return
    if open_url(url):
        _ok()


def act_site_search(cmd=""):
    hit = parse_search(cmd)
    if not hit:
        say_text("Не понял, где и что искать. Например: найди в ютубе котиков.")
        return
    if open_url(hit[0]):
        _ok()


def act_new_tab():
    if _in_browser():
        win.keys(CTRL, T)
        _ok()


def act_close_tab():
    if _in_browser():
        win.keys(CTRL, W)
        _ok()


def act_next_tab():
    if _in_browser():
        win.keys(CTRL, TAB)
        _ok()


def act_prev_tab():
    if _in_browser():
        win.keys(CTRL, SHIFT, TAB)
        _ok()


def act_reopen_tab():
    if _in_browser():
        win.keys(CTRL, SHIFT, T)
        _ok()


def act_reload():
    if _in_browser():
        win.keys(F5)
        _ok()


def act_back():
    if _in_browser():
        win.keys(ALT, LEFT)
        _ok()


def act_tab_title():
    name, title = win.foreground()
    if name not in BROWSERS:
        say_text("Активное окно — не браузер, сэр.")
        return
    t = clean_title(title)
    say_text(f"Открыта страница: {t}." if t else "У вкладки нет заголовка.")


TITLES = {act_open_site: "открытие сайта", act_site_search: "поиск в браузере", act_new_tab: "новая вкладка",
          act_close_tab: "закрытие вкладки", act_next_tab: "следующая вкладка", act_prev_tab: "предыдущая вкладка",
          act_reopen_tab: "возврат вкладки", act_reload: "обновление страницы", act_back: "назад в браузере",
          act_tab_title: "заголовок вкладки"}

# ставить В НАЧАЛО списка: старые ["браузер","интернет","гугл"] и ["ютуб"] иначе перехватят фразы
COMMANDS = [
    (("найди", "ютуб"), act_site_search), (("найди", "гугл"), act_site_search),
    (("поищи", "ютуб"), act_site_search), (("поищи", "гугл"), act_site_search),
    (("открой", "сайт"), act_open_site),
    (("зайди", "на"), act_open_site),
    (("нов", "вкладк"), act_new_tab),
    (("открой", "вкладк"), act_new_tab),
    (("закрой", "вкладк"), act_close_tab),
    (("следующ", "вкладк"), act_next_tab),
    (("предыдущ", "вкладк"), act_prev_tab),
    (("верни", "вкладк"), act_reopen_tab),
    (("обнови", "страниц"), act_reload),
    (("страниц", "назад"), act_back),
    (("какая", "вкладк"), act_tab_title),
    (("что", "вкладк"), act_tab_title),
    (["заголовок страницы", "какая страница открыта", "что открыто в браузере"], act_tab_title),
]
