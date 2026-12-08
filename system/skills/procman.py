"""Завершение программ и приоритет процессов. ТОЛЬКО по белому списку имён.

Белый список = ALIASES (ниже) + ваш файл processes.json рядом со скриптами:
    {"ворд": ["winword.exe"], "дискорд": ["discord.exe", "update.exe"]}
Системные процессы (PROTECTED), сам Джарвис и его родитель не трогаются никогда.
«Закрой процесс ...» только после «Джарвис» и с подтверждением («подтверждаю»).
"""
from skill_registry import background
import json
import os
import re
import time

try:
    import psutil
except ImportError:
    psutil = None

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_FILE = os.path.join(BASE_DIR, "processes.json")

ALIASES = {
    "хром": ["chrome.exe"], "браузер": ["chrome.exe"], "гугл": ["chrome.exe"],
    "телеграм": ["telegram.exe"], "блокнот": ["notepad.exe"], "калькулятор": ["calculatorapp.exe", "calc.exe"],
    "стим": ["steam.exe", "steamwebhelper.exe"], "дискорд": ["discord.exe"], "спотифай": ["spotify.exe"],
    "офис": ["wps.exe", "ksolaunch.exe", "wpsoffice.exe", "et.exe", "wpp.exe"], "спекси": ["speccy64.exe", "speccy.exe"],
    "смартфон": ["scrcpy.exe"], "диспетчер": ["taskmgr.exe"], "ворд": ["winword.exe"], "эксель": ["excel.exe"],
}
PROTECTED = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
    "services.exe", "lsass.exe", "svchost.exe", "dwm.exe", "explorer.exe", "fontdrvhost.exe", "sihost.exe",
    "msmpeng.exe", "searchindexer.exe", "taskhostw.exe", "ctfmon.exe", "audiodg.exe", "memory compression",
    "python.exe", "pythonw.exe", "koboldcpp.exe", "libre hardware monitor.exe", "librehardwaremonitor.exe",
}
EXE_OK = re.compile(r"^[\w.\- ]{1,60}\.exe$", re.I)
FILLER = {"процесс", "процессы", "программу", "программа", "приложение", "приложения", "пожалуйста", "джарвис",
          "закрой", "убей", "заверши", "останови", "завершить", "для", "у", "на", "в", "приоритет", "приоритета",
          "низкий", "высокий", "обычный", "нормальный", "повышенный", "понизь", "повысь", "поставь", "сделай"}
ACTIVE_WORDS = ("активн", "текущ", "эт", "эту", "этой", "этого")


def aliases():
    """ALIASES + processes.json (некорректные записи пропускаются)."""
    res = {k: list(v) for k, v in ALIASES.items()}
    try:
        with open(USER_FILE, encoding="utf-8") as f:
            for k, v in json.load(f).items():
                if isinstance(v, list) and v and all(isinstance(x, str) and EXE_OK.match(x) for x in v):
                    res[str(k).lower()] = [x.lower() for x in v]
                else:
                    print(f"processes.json: «{k}» пропущено (нужен список имён .exe)")
    except FileNotFoundError:
        pass
    except Exception as e:
        print("processes.json не читается:", repr(e))
    return res


def parse_target(cmd):
    return " ".join(w for w in re.findall(r"[\w\-\.]+", cmd.lower()) if w not in FILLER).strip()


def resolve(target, table=None):
    """(ключ, [exe]) по началу слова цели; None, если нет в белом списке."""
    table = table if table is not None else aliases()
    t = target.lower().strip()
    if not t:
        return None
    for key, exes in table.items():
        if t.startswith(key[:max(3, len(key) - 2)]):
            return key, [e.lower() for e in exes if e.lower() not in PROTECTED]
    return None


# ---------------- слой ОС (подменяется в тестах) ----------------
class Backend:
    def procs(self):
        """[(pid, имя в нижнем регистре)]"""
        out = []
        for p in psutil.process_iter(["pid", "name"]):
            try:
                out.append((p.info["pid"], (p.info["name"] or "").lower()))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return out

    def own_pids(self):
        me = psutil.Process(os.getpid())
        pids = {me.pid}
        try:
            pids.add(me.ppid())
        except psutil.Error:
            pass
        return pids

    def terminate(self, pid, wait=3.0):
        """Мягко завершить, через wait секунд добить. True, если процесса больше нет."""
        try:
            p = psutil.Process(pid)
            p.terminate()
            try:
                p.wait(wait)
            except psutil.TimeoutExpired:
                p.kill()
                p.wait(2)
            return True
        except psutil.NoSuchProcess:
            return True
        except psutil.AccessDenied:
            return False

    LEVELS = {"low": "BELOW_NORMAL_PRIORITY_CLASS", "normal": "NORMAL_PRIORITY_CLASS",
              "above": "ABOVE_NORMAL_PRIORITY_CLASS", "high": "HIGH_PRIORITY_CLASS"}

    def set_priority(self, pid, level):
        try:
            psutil.Process(pid).nice(getattr(psutil, self.LEVELS[level]))
            return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return False

    def foreground_pid(self):
        import win32gui
        import win32process
        hwnd = win32gui.GetForegroundWindow()
        return win32process.GetWindowThreadProcessId(hwnd)[1] if hwnd else None

    def name_of(self, pid):
        try:
            return psutil.Process(pid).name().lower()
        except psutil.Error:
            return ""


be = Backend()
_pause = time.sleep


def _targets(exes):
    own = be.own_pids()
    return [(pid, n) for pid, n in be.procs() if n in exes and pid not in own]


def _plural(n):
    return "процесс" if n % 10 == 1 and n % 100 != 11 else "процесса" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "процессов"


# ---------------- действия ----------------
def act_kill_process(cmd=""):
    target = parse_target(cmd)
    if not target:
        say_text("Не понял, какую программу завершить.")
        return
    hit = resolve(target)
    if not hit:
        say_text(f"«{target}» нет в списке разрешённых программ. Добавьте её в processes.json.")
        return
    key, exes = hit
    procs = _targets(exes)
    if not procs:
        say_text(f"{key.capitalize()} сейчас не запущен.")
        return
    say_text(f"Завершаю {key}: {len(procs)} {_plural(len(procs))}.")
    failed = sum(1 for pid, _ in procs if not be.terminate(pid))
    if failed:
        say_text("Часть процессов не поддалась: возможно, они запущены от администратора.")
    else:
        say_text("Готово, сэр.")


LEVEL_WORDS = (("низк", "low"), ("понизь", "low"), ("обычн", "normal"), ("нормальн", "normal"),
               ("повышен", "above"), ("высок", "high"), ("повысь", "above"))
LEVEL_RU = {"low": "низкий", "normal": "обычный", "above": "повышенный", "high": "высокий"}


def act_set_priority(cmd=""):
    low = cmd.lower()
    level = next((lv for w, lv in LEVEL_WORDS if w in low), None)
    if not level:
        say_text("Скажите уровень: низкий, обычный, повышенный или высокий.")
        return
    target = parse_target(cmd)
    if any(target.startswith(w) for w in ACTIVE_WORDS) or not target:
        pid = be.foreground_pid()
        name = be.name_of(pid) if pid else ""
        if not pid or not name or name in PROTECTED or pid in be.own_pids():
            say_text("С этим окном приоритет менять нельзя.")
            return
        pids, label = [pid], name.replace(".exe", "")
    else:
        hit = resolve(target)
        if not hit:
            say_text(f"«{target}» нет в списке разрешённых программ.")
            return
        label = hit[0]
        pids = [pid for pid, _ in _targets(hit[1])]
        if not pids:
            say_text(f"{label.capitalize()} сейчас не запущен.")
            return
    ok = sum(1 for pid in pids if be.set_priority(pid, level))
    if ok:
        say_text(f"Приоритет {label}: {LEVEL_RU[level]}.")
    else:
        say_text("Windows не разрешила изменить приоритет.")

# ---------- наблюдение за процессами (только озвучка, ничего не закрывается) ----------
def _names(procs, key):
    import watch
    out = []
    for p in procs:
        val = round(p["cpu"]) if key == "cpu" else round(p["rss_mb"] / 1024, 1)
        unit = "процентов" if key == "cpu" else "гигабайта"
        out.append(f"{watch.pretty(p['name'])} {val} {unit}")
    return out


@background
def act_top_cpu(cmd=""):
    """«что грузит процессор»: три самых прожорливых процесса."""
    try:
        import watch
        procs = watch.list_procs()
    except Exception as e:
        print("[процессы]", repr(e))
        say_text("Сэр, не получилось получить список процессов.")
        return
    say_text("Больше всего процессор грузят: " + ", ".join(_names(watch.top(procs, "cpu", 3), "cpu")) + ".")


@background
def act_top_mem(cmd=""):
    """«что ест память»: три процесса с самым большим расходом памяти."""
    try:
        import watch
        procs = watch.list_procs(0.2)
    except Exception as e:
        print("[процессы]", repr(e))
        say_text("Сэр, не получилось получить список процессов.")
        return
    say_text("Больше всего памяти занимают: " + ", ".join(_names(watch.top(procs, "mem", 3), "mem")) + ".")


@background
def act_scan_procs(cmd=""):
    """«проверь процессы»: подозрительные запуски из Temp, подмена системных имён, долгая нагрузка."""
    try:
        import watch
        found = watch.scan_now()
    except Exception as e:
        print("[процессы]", repr(e))
        say_text("Сэр, проверка процессов не удалась.")
        return
    if not found:
        say_text("Сэр, подозрительных процессов не вижу.")
        return
    high = sum(1 for f in found if f["level"] == "high")
    say_text(f"Сэр, нашёл {len(found)}, из них серьёзных {high}. " + found[0]["text"].replace("Сэр, ", "", 1)
             + " Подробности в журнале наблюдения.")


TITLES = {act_kill_process: "завершение программы", act_set_priority: "приоритет процесса",
          act_top_cpu: "что грузит процессор", act_top_mem: "что ест память", act_scan_procs: "проверка процессов"}

# ставить в начало списка: COMMANDS[:0] = procman.COMMANDS
COMMANDS = [
    (("закрой", "процесс"), act_kill_process),
    (("убей", "процесс"), act_kill_process),
    (("заверши", "процесс"), act_kill_process),
    (("заверши", "программ"), act_kill_process),
    (("убей", "программ"), act_kill_process),
    (("останови", "процесс"), act_kill_process),
    (["приоритет"], act_set_priority),
    (["что грузит процессор", "что грузит систему", "что тормозит", "что нагружает процессор"], act_top_cpu),
    (["что ест память", "что занимает память", "что съело память"], act_top_mem),
    (["проверь процессы", "проверка процессов", "подозрительные процессы", "процессы из темп"], act_scan_procs),
]
HARD = {act_kill_process}
CONFIRM = {act_kill_process: "Завершить программу? Скажите: подтверждаю."}
