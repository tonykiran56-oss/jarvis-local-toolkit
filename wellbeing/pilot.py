"""«Пилот»: Джарвис замечает, чем вы заняты, и редко говорит по делу. Без нейросети, только Python.
Берёт только имя программы (code.exe -> «VS Code»), заголовки окон не читает и не произносит.
Говорит не сам: кладёт события в шину events.py, а голос даёт proactive.py (тихие часы, паузы, игры, отсутствие за ПК).

Правила (pilot.json, создаётся рядом; по умолчанию включены только первые два; welcome_app добавляет название программы в приветствие):
  долго в одной программе  «Сэр, вы уже полтора часа в VS Code. Может, перерыв?» (суммарно за рабочий отрезок, повтор раз в час)
  с возвращением          «С возвращением, сэр. Перед уходом вы работали в Excel.» (после отсутствия от welcome_back_min)
  метание между окнами    «Вы часто переключаетесь между окнами. Помочь с чем-то?» (switch_alert, по умолчанию выключено)
Рабочий отрезок обнуляется после 10 минут без ввода. Игры и видео на весь экран, блокировка ПК и банки/менеджеры
паролей не считаются."""
import json
import os
import re
import threading
import time
from collections import deque

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(BASE_DIR, "pilot.json")
DEFAULT = {
    "enabled": True,
    "long_session": True, "long_session_min": 90,
    "welcome_back": True, "welcome_back_min": 20, "welcome_app": False,   # True: добавлять «Перед уходом вы работали в …» (говорит Piper)
    "switch_alert": False, "switches": 25, "switch_window_s": 120,
    "ignore_apps": ["explorer", "searchhost", "shellexperiencehost", "taskmgr", "python", "pythonw", "jarvis"],
}
AWAY_S = 300           # нет ввода 5 минут: отошли
BREAK_S = 600          # 10 минут без ввода: рабочий отрезок начинается заново
NICE = {"code": "VS Code", "pycharm64": "PyCharm", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint",
        "chrome": "Chrome", "firefox": "Firefox", "msedge": "Edge", "brave": "Brave", "notepad": "Блокнот",
        "notepad++": "Notepad++", "devenv": "Visual Studio", "photoshop": "Photoshop", "blender": "Blender",
        "obs64": "OBS", "telegram": "Телеграм", "discord": "Дискорд", "windowsterminal": "терминал",
        "cmd": "командная строка", "powershell": "PowerShell", "figma": "Figma", "premiere pro": "Premiere"}
_BLOCK = re.compile(r"keepass|bitwarden|1password|lastpass|password|парол|банк|bank|wallet|кошел|sber|сбер|privat|приват|"
                    r"monobank|paypal|кредит|authenticator", re.I)


def config():
    cfg = dict(DEFAULT)
    try:
        with open(CFG, encoding="utf-8") as f:
            d = json.load(f)
        for k, v in DEFAULT.items():
            if k in d and type(d[k]) is type(v):
                cfg[k] = d[k]
    except FileNotFoundError:
        try:
            with open(CFG, "w", encoding="utf-8") as f:
                json.dump(DEFAULT, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    except Exception as e:
        print("[пилот] pilot.json не прочитан, беру стандартный:", e)
    return cfg


def app_name(proc):
    """code.exe -> 'VS Code'; незнакомое: имя без .exe."""
    p = (proc or "").lower()
    p = p[:-4] if p.endswith(".exe") else p
    return NICE.get(p, p)


def _ru_minutes(m):
    m = int(round(m))
    if m >= 60:
        h, r = divmod(m, 60)
        if r < 10:
            return {1: "час", 2: "два часа", 3: "три часа", 4: "четыре часа"}.get(h, f"{h} ч")
        if r >= 50:
            return _ru_minutes((h + 1) * 60)
        if r in range(25, 36):
            return {1: "полтора часа", 2: "два с половиной часа"}.get(h, f"{h} ч {r} мин")
        return f"{h} ч {r} мин"
    return f"{m} мин"


def new_state():
    return {"away_since": None, "idle_prev": 0.0, "work_start": None, "last_tick": None, "per_app": {},
            "last_app": None, "switches": deque(), "last_long": {}, "last_work_app": None, "gone_app": None}


def step(st, now, cfg, idle_s, proc, fullscreen=False, locked=False, post=None):
    """Один шаг (раз в несколько секунд). proc: имя процесса активного окна. Возвращает список отправленных (key, text)."""
    sent = []

    def emit(key, text):
        sent.append((key, text))
        if post:
            post("pilot", key, text, "mid")

    if not cfg["enabled"]:
        return sent
    dt = 0.0 if st["last_tick"] is None else min(max(now - st["last_tick"], 0.0), 30.0)
    st["last_tick"] = now

    if locked or idle_s >= AWAY_S:                       # отошли или заблокировано: время не копим
        if st["away_since"] is None:
            st["away_since"] = now - (idle_s if not locked else 0)
            st["gone_app"] = st["last_work_app"]
        if idle_s >= BREAK_S or locked:                  # длинный перерыв: рабочий отрезок и счётчики заново
            st["work_start"], st["per_app"] = None, {}
            st["switches"].clear()
        return sent

    if st["away_since"] is not None:                     # вернулись
        gone = now - st["away_since"]
        st["away_since"] = None
        if cfg["welcome_back"] and gone >= cfg["welcome_back_min"] * 60:
            app = st.get("gone_app")
            tail = f" Перед уходом вы работали в {app_name(app)}." if cfg["welcome_app"] and app and app_name(app) else ""
            emit(f"pilot_back_{int(now) // 600}", "С возвращением, сэр." + tail)

    if fullscreen:                                       # игра или видео: не считаем
        return sent
    name = (proc or "").lower()
    name = name[:-4] if name.endswith(".exe") else name
    if not name or name in cfg["ignore_apps"] or _BLOCK.search(name):
        return sent

    if st["work_start"] is None:
        st["work_start"] = now
    st["last_work_app"] = proc
    if st["last_app"] is not None and st["last_app"] != name:
        st["switches"].append(now)
    st["last_app"] = name
    st["per_app"][name] = st["per_app"].get(name, 0.0) + dt

    if cfg["switch_alert"]:
        while st["switches"] and now - st["switches"][0] > cfg["switch_window_s"]:
            st["switches"].popleft()
        if len(st["switches"]) >= cfg["switches"]:
            st["switches"].clear()
            emit(f"pilot_sw_{int(now) // 3600}", "Сэр, вы часто переключаетесь между окнами. Помочь с чем-то?")

    if cfg["long_session"]:
        mins = st["per_app"][name] / 60
        limit = cfg["long_session_min"]
        if mins >= limit and now - st["last_long"].get(name, 0) >= 3600:
            st["last_long"][name] = now
            emit(f"pilot_long_{name}_{int(now) // 3600}",
                 f"Сэр, вы уже {_ru_minutes(mins)} в {app_name(proc)}. Может, сделаем перерыв?")
    return sent


# ---------- Windows ----------
def foreground_proc():
    """Имя процесса активного окна ('code.exe') или ''."""
    try:
        import ctypes
        import psutil
        u = ctypes.windll.user32
        h = u.GetForegroundWindow()
        pid = ctypes.c_ulong(0)
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        return psutil.Process(pid.value).name() if pid.value else ""
    except Exception:
        return ""


_stop = threading.Event()
_thread = None


def start(idle_fn, locked_fn, fullscreen_fn, interval=5.0):
    """Поток «пилота». Функции даёт proactive.py (те же, что у движка напоминаний)."""
    global _thread
    if _thread and _thread.is_alive():
        return
    import events
    st = new_state()
    _stop.clear()

    def loop():
        err = None
        while not _stop.wait(interval):
            try:
                step(st, time.time(), config(), idle_fn(), foreground_proc(), fullscreen_fn(), locked_fn(), events.post)
            except Exception as e:
                if err != repr(e):
                    err = repr(e)
                    print("[пилот]", err)
    _thread = threading.Thread(target=loop, daemon=True, name="pilot")
    _thread.start()
    print("[пилот] запущен (pilot.json)")


def stop():
    _stop.set()
