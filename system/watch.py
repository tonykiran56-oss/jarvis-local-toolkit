"""Наблюдение за процессами: подозрительные запуски и долгая нагрузка. ТОЛЬКО озвучивает и пишет журнал.
Ничего не закрывает и не удаляет: закрытие остаётся ручной командой с подтверждением (procman).

Что считается подозрительным:
  masquerade  имя как у системного процесса (svchost.exe, lsass.exe, ...), но файл не из папки Windows  (сразу, высокий уровень)
  temp        программа работает из Temp / Downloads / Public / Корзины несколько проверок подряд (средний);
              если при этом грузит процессор, уровень высокий
  hog         процесс держит большую долю процессора или много памяти несколько проверок подряд (низкий)
Исключения: свои процессы Джарвиса (папка C:\\jarvis, llama-server, koboldcpp, python), список "ignore" в watch.json.
Настройки: watch.json рядом с Джарвисом (создаётся при первом запуске), пути в журнале output\\watch.log,
вслух пути не произносятся. Подпись файлов (цифровая подпись) не проверяется."""
import json
import os
import re
import threading
import time

try:
    import psutil
except ImportError:
    psutil = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(BASE_DIR, "watch.json")
LOG = os.path.join(BASE_DIR, "output", "watch.log")
DEFAULT = {
    "enabled": True,        # false: фоновое наблюдение выключено (голосовые команды работают)
    "cpu_pct": 50,          # доля ВСЕГО процессора, %, с которой процесс считается «грузит»
    "mem_mb": 3000,         # память процесса, МБ
    "scans_needed": 3,      # столько проверок подряд, прежде чем сказать
    "ignore": ["system", "system idle process", "registry", "memory compression", "vmmem", "llama-server.exe",
               "koboldcpp.exe", "ggml-rpc-server.exe", "python.exe", "pythonw.exe", "msmpeng.exe",
               "librehardwaremonitor.exe", "libre hardware monitor.exe"],
    "ignore_dirs": [],      # папки, откуда запуск не подозрителен (свои инструменты)
    "risky_dirs": ["\\appdata\\local\\temp\\", "\\windows\\temp\\", "\\users\\public\\", "\\downloads\\",
                   "\\$recycle.bin\\"],
}
SYSTEM_NAMES = {"svchost.exe", "lsass.exe", "csrss.exe", "winlogon.exe", "services.exe", "smss.exe", "wininit.exe",
                "explorer.exe", "dwm.exe", "taskhostw.exe", "spoolsv.exe", "conhost.exe", "fontdrvhost.exe",
                "sihost.exe", "ctfmon.exe", "audiodg.exe", "runtimebroker.exe", "searchindexer.exe"}


def load_cfg():
    cfg = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULT.items()}
    try:
        with open(CFG, encoding="utf-8") as f:
            d = json.load(f)
        for k in DEFAULT:
            if k in d and type(d[k]) is type(DEFAULT[k]):
                cfg[k] = d[k]
    except FileNotFoundError:
        try:
            with open(CFG, "w", encoding="utf-8") as f:
                json.dump(DEFAULT, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    except Exception as e:
        print("[наблюдение] watch.json не прочитан, беру стандартный:", e)
    cfg["ignore"] = [str(x).lower() for x in cfg["ignore"]]
    cfg["ignore_dirs"] = [str(x).lower().rstrip("\\") for x in cfg["ignore_dirs"]] + [BASE_DIR.lower().rstrip("\\")]
    cfg["risky_dirs"] = [str(x).lower() for x in cfg["risky_dirs"]]
    return cfg


def _win_dir():
    return (os.environ.get("SystemRoot") or "C:\\Windows").lower().rstrip("\\") + "\\"


def pretty(name):
    return re.sub(r"\.exe$", "", name or "", flags=re.I)


class Watch:
    """Чистая логика: scan(procs) принимает список словарей {pid, name, exe, cpu, rss_mb}."""

    def __init__(self, cfg=None):
        self.cfg = cfg or load_cfg()
        self.runs = {}      # (pid, name) -> {"temp": n, "cpu": n, "mem": n}

    def scan(self, procs, immediate=False):
        c = self.cfg
        need = 1 if immediate else max(1, int(c["scans_needed"]))
        alive, found = set(), []
        for p in procs:
            name = (p.get("name") or "").lower()
            exe = (p.get("exe") or "").lower()
            if not name or name in c["ignore"] or p.get("pid") in (0, 4):
                continue
            if exe and any(exe.startswith(d + "\\") for d in c["ignore_dirs"]):
                continue
            key = (p["pid"], name)
            alive.add(key)
            st = self.runs.setdefault(key, {"temp": 0, "cpu": 0, "mem": 0})
            cpu, mem = float(p.get("cpu") or 0), float(p.get("rss_mb") or 0)
            risky = bool(exe) and any(d in exe for d in c["risky_dirs"])
            st["temp"] = st["temp"] + 1 if risky else 0
            st["cpu"] = st["cpu"] + 1 if cpu >= c["cpu_pct"] else 0
            st["mem"] = st["mem"] + 1 if mem >= c["mem_mb"] else 0
            n = pretty(name)
            if name in SYSTEM_NAMES and exe and not exe.startswith(_win_dir()):
                found.append(self._f(name, "masq", "high", exe,
                                     f"Сэр, процесс {n}, похожий на системный, запущен не из папки Windows. "
                                     "Это подозрительно, проверьте."))
            elif risky and st["temp"] >= need:
                if st["cpu"] >= need:
                    found.append(self._f(name, "temp", "high", exe,
                                         f"Сэр, программа {n} из временной папки грузит процессор на "
                                         f"{round(cpu)} процентов. Если вы её не запускали, проверьте."))
                else:
                    found.append(self._f(name, "temp", "mid", exe,
                                         f"Сэр, программа {n} уже несколько минут работает из временной папки "
                                         "или загрузок. Если вы её не запускали, проверьте."))
            elif st["cpu"] >= need:
                found.append(self._f(name, "cpu", "low", exe,
                                     f"Сэр, процесс {n} уже несколько минут грузит процессор на {round(cpu)} процентов."))
            elif st["mem"] >= need:
                found.append(self._f(name, "mem", "low", exe,
                                     f"Сэр, процесс {n} занимает около {round(mem / 1024, 1)} гигабайт памяти."))
        for k in [k for k in self.runs if k not in alive]:
            del self.runs[k]            # процесс завершился
        order = {"high": 0, "mid": 1, "low": 2}
        return sorted(found, key=lambda f: order[f["level"]])

    @staticmethod
    def _f(name, reason, level, exe, text):
        return {"key": f"{name}:{reason}", "level": level, "name": name, "text": text, "path": exe}


def list_procs(sample_s=1.0):
    """Снимок процессов: загрузка CPU в % от ВСЕГО процессора (измеряется за sample_s)."""
    if psutil is None:
        return []
    cores = psutil.cpu_count() or 1
    ps = []
    for p in psutil.process_iter(["pid", "name"]):
        try:
            p.cpu_percent(None)
            ps.append(p)
        except psutil.Error:
            continue
    time.sleep(sample_s)
    out = []
    for p in ps:
        try:
            with p.oneshot():
                exe = ""
                try:
                    exe = p.exe() or ""
                except psutil.Error:
                    pass
                out.append({"pid": p.pid, "name": p.name(), "exe": exe, "cpu": p.cpu_percent(None) / cores,
                            "rss_mb": p.memory_info().rss / 1048576})
        except psutil.Error:
            continue
    return out


def top(procs, by="cpu", n=3):
    key = "cpu" if by == "cpu" else "rss_mb"
    skip = {"system idle process", "system", "memory compression", "registry"}
    items = [p for p in procs if (p.get("name") or "").lower() not in skip]
    return sorted(items, key=lambda p: p.get(key) or 0, reverse=True)[:n]


def write_log(findings):
    if not findings:
        return
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            for x in findings:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + f"{x['level']} {x['key']} | {x['path']}\n")
    except OSError:
        pass


_watch = None
_lock = threading.Lock()


def get():
    global _watch
    with _lock:
        if _watch is None:
            _watch = Watch()
        return _watch


def poll():
    """Для проактивного движка: одна проверка (около 1 с), новые находки пишутся в журнал."""
    if not get().cfg.get("enabled", True):
        return []
    found = get().scan(list_procs())
    write_log(found)
    return found


def scan_now():
    """По голосовой команде: без ожидания нескольких проверок."""
    w = Watch()
    found = w.scan(list_procs(), immediate=True)
    write_log(found)
    return found
