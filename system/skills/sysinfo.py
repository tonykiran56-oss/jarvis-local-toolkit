"""Системная информация: температура, нагрузка, диски, IP, аптайм, процессы.
Только чтение. Датчики берутся из LibreHardwareMonitor (localhost), остальное из psutil.
Проверка датчиков:  python -m skills.sysinfo dump
"""
from skill_registry import background
import json
import os
import re
import socket
import sys
import time
import urllib.parse
import urllib.request

try:
    import psutil
except ImportError:  # без psutil работают только датчики LHM
    psutil = None

try:
    from jarvis_audio import say_text
except Exception:  # для тестов вне проекта
    def say_text(t, *a, **k):
        print("Джарвис:", t)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_URL = "http://localhost:8085/data.json"
TIMEOUT = 2.0


# ---------------- утилиты ----------------
def _ru_form(n, one, few, many):
    n = abs(int(n))
    if 11 <= n % 100 <= 14:
        return many
    return one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many


def _num(text):
    """'45,0 °C' -> 45.0; '1 234 RPM' -> 1234.0; пусто -> None."""
    if text is None:
        return None
    m = re.search(r"-?\d[\d\s]*(?:[.,]\d+)?", str(text))
    if not m:
        return None
    try:
        return float(m.group(0).replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def _say(text):
    say_text(text)


# ---------------- LibreHardwareMonitor ----------------
def lhm_url():
    """URL из macros.json (settings.lhm_api_url), но только localhost."""
    url = DEFAULT_URL
    try:
        with open(os.path.join(BASE_DIR, "macros.json"), encoding="utf-8") as f:
            url = json.load(f).get("settings", {}).get("lhm_api_url", url) or url
    except Exception:
        pass
    host = urllib.parse.urlparse(url).hostname
    if host not in ("localhost", "127.0.0.1", "::1"):
        return DEFAULT_URL
    return url


def fetch_tree(url=None):
    try:
        req = urllib.request.Request(url or lhm_url())
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None


def _kind(node):
    """Тип железа по иконке/тексту: cpu / gpu / ram / disk / board / other."""
    img = (node.get("ImageURL") or "").lower()
    txt = (node.get("Text") or "").lower()
    s = img + " " + txt
    if "cpu" in img or "intel core" in txt or "xeon" in txt or "ryzen" in txt:
        return "cpu"
    if any(k in s for k in ("nvidia", "ati", "amd radeon", "radeon", "gpu", "geforce")):
        return "gpu"
    if "ram" in img or "generic memory" in txt:
        return "ram"
    if any(k in s for k in ("hdd", "ssd", "nvme", "disk")):
        return "disk"
    if "mainboard" in img or "motherboard" in txt:
        return "board"
    return "other"


def _group(node):
    t = (node.get("Text") or "").lower()
    for key, name in (("temperature", "temp"), ("load", "load"), ("fan", "fan"),
                      ("clock", "clock"), ("power", "power"), ("voltage", "volt"),
                      ("data", "data"), ("control", "control")):
        if key in t:
            return name
    return None


def sensors(tree):
    """Плоский список: {kind, hw, group, name, value}."""
    out = []

    def walk(node, kind, hw, group):
        text = node.get("Text") or ""
        children = node.get("Children") or []
        k = _kind(node)
        if k != "other":
            kind, hw = k, text
        g = _group(node)
        if g and not children:
            pass
        if g and children:
            group = g
        val = _num(node.get("Value"))
        if not children and val is not None and node.get("Value") and group:
            out.append({"kind": kind, "hw": hw, "group": group, "name": text, "value": val})
        for c in children:
            walk(c, kind, hw, group)

    walk(tree, "other", "", None)
    return out


def _pick(items, kind, group, names=(), mode="first"):
    pool = [s for s in items if s["kind"] == kind and s["group"] == group]
    for n in names:
        for s in pool:
            if s["name"].lower() == n.lower():
                return s["value"]
    if names and mode == "strict":
        return None
    if mode == "max" and pool:
        return max(s["value"] for s in pool)
    return None


def cpu_temp(items):
    v = _pick(items, "cpu", "temp", ("CPU Package", "Core (Tctl/Tdie)", "Core Average", "CPU Total"))
    if v is None:
        core = [s["value"] for s in items if s["kind"] == "cpu" and s["group"] == "temp"]
        v = max(core) if core else None
    return v


def gpu_temp(items):
    v = _pick(items, "gpu", "temp", ("GPU Core",))
    if v is None:
        t = [s["value"] for s in items if s["kind"] == "gpu" and s["group"] == "temp"]
        v = max(t) if t else None
    return v


def cpu_load(items):
    return _pick(items, "cpu", "load", ("CPU Total",))


def gpu_load(items):
    return _pick(items, "gpu", "load", ("GPU Core",))


def ram_load(items):
    return _pick(items, "ram", "load", ("Memory",))


def fans(items):
    return [(s["name"], s["value"]) for s in items if s["group"] == "fan" and s["value"] > 0]


# ---------------- psutil ----------------
def cpu_percent():
    return psutil.cpu_percent(interval=0.5) if psutil else None


def ram_percent():
    return psutil.virtual_memory().percent if psutil else None


def disks():
    res = []
    if not psutil:
        return res
    for p in psutil.disk_partitions(all=False):
        if "cdrom" in (p.opts or "") or not p.fstype:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except OSError:
            continue
        res.append((p.mountpoint.rstrip("\\/:") or p.mountpoint, u.free / 2**30, u.total / 2**30))
    return res


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 1))  # адрес из документации (TEST-NET-1), UDP: пакет не отправляется  
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def uptime_seconds():
    return time.time() - psutil.boot_time() if psutil else None


def top_processes(n=3):
    if not psutil:
        return []
    agg = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            name = (p.info["name"] or "?")
            mem = p.info["memory_info"].rss if p.info["memory_info"] else 0
            agg[name] = agg.get(name, 0) + mem
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    skip = {"system idle process", "system", "memory compression", "registry"}
    rows = sorted(((k, v) for k, v in agg.items() if k.lower() not in skip),
                  key=lambda x: -x[1])[:n]
    return [(re.sub(r"\.exe$", "", k, flags=re.I), v / 2**20) for k, v in rows]


# ---------------- форматирование ----------------
def _deg(v):
    v = round(v)
    return f"{v} {_ru_form(v, 'градус', 'градуса', 'градусов')}"


def _pct(v):
    v = round(v)
    return f"{v} {_ru_form(v, 'процент', 'процента', 'процентов')}"


def text_temperature(items):
    parts = []
    c, g = (cpu_temp(items) if items else None), (gpu_temp(items) if items else None)
    if c is not None:
        parts.append(f"процессора {_deg(c)}")
    if g is not None:
        parts.append(f"видеокарты {_deg(g)}")
    if not parts:
        return None
    return "Температура " + ", ".join(parts) + "."


def text_load(items):
    parts = []
    c = cpu_load(items) if items else None
    if c is None:
        c = cpu_percent()
    g = gpu_load(items) if items else None
    r = ram_load(items) if items else None
    if r is None:
        r = ram_percent()
    if c is not None:
        parts.append(f"процессор {_pct(c)}")
    if g is not None:
        parts.append(f"видеокарта {_pct(g)}")
    if r is not None:
        parts.append(f"память {_pct(r)}")
    return ("Загрузка: " + ", ".join(parts) + ".") if parts else None


def text_disks():
    d = disks()
    if not d:
        return "Не могу получить сведения о дисках."
    return "Свободно: " + "; ".join(
        f"диск {n} — {round(f)} {_ru_form(round(f), 'гигабайт', 'гигабайта', 'гигабайт')}"
        for n, f, _ in d) + "."


def text_uptime():
    s = uptime_seconds()
    if s is None:
        return "Не могу узнать время работы."
    h, m = int(s // 3600), int(s % 3600 // 60)
    if h >= 24:
        d, h = divmod(h, 24)
        return (f"Компьютер работает {d} {_ru_form(d, 'день', 'дня', 'дней')} "
                f"{h} {_ru_form(h, 'час', 'часа', 'часов')}.")
    return (f"Компьютер работает {h} {_ru_form(h, 'час', 'часа', 'часов')} "
            f"{m} {_ru_form(m, 'минуту', 'минуты', 'минут')}.")


def text_processes():
    top = top_processes(3)
    if not top:
        return "Не могу получить список процессов."
    return "Больше всего памяти занимают: " + ", ".join(
        f"{n} — {round(mb)} мегабайт" for n, mb in top) + "."


def text_fans(items):
    f = fans(items) if items else []
    if not f:
        return None
    return "Вентиляторы: " + ", ".join(
        f"{n} — {round(v)} оборотов в минуту" for n, v in f[:4]) + "."


NO_LHM = ("Датчики температуры недоступны. Запустите LibreHardwareMonitor "
          "от имени администратора с включённым веб-сервером.")


# ---------------- действия ----------------
@background
def act_sys_temperature():
    tree = fetch_tree()
    items = sensors(tree) if tree else []
    _say(text_temperature(items) or NO_LHM)


@background
def act_sys_load():
    items = sensors(fetch_tree() or {})
    _say(text_load(items) or "Не могу получить нагрузку.")


@background
def act_sys_disks():
    _say(text_disks())


@background
def act_sys_ip():
    ip = local_ip()
    _say(f"Адрес в локальной сети: {ip.replace('.', ' точка ')}." if ip else "Сеть недоступна.")


def act_sys_uptime():
    _say(text_uptime())


@background
def act_sys_top():
    _say(text_processes())


@background
def act_sys_fans():
    items = sensors(fetch_tree() or {})
    _say(text_fans(items) or "Данных о вентиляторах нет.")


@background
def act_sys_diagnostics():
    tree = fetch_tree()
    items = sensors(tree) if tree else []
    parts = [text_temperature(items), text_load(items), text_disks(), text_uptime()]
    parts = [p for p in parts if p]
    if not items:
        parts.insert(0, "Температурные датчики недоступны.")
    _say("Диагностика. " + " ".join(parts))


TITLES = {
    act_sys_temperature: "Температура",
    act_sys_load: "Нагрузка",
    act_sys_disks: "Диски",
    act_sys_ip: "IP-адрес",
    act_sys_uptime: "Аптайм",
    act_sys_top: "Процессы",
    act_sys_fans: "Вентиляторы",
    act_sys_diagnostics: "Диагностика",
}

# ставятся ПЕРЕД старыми COMMANDS; "диспетчер" остаётся у act_taskmgr
COMMANDS = [
    (["вентилятор", "кулер", "обороты"], act_sys_fans),
    (["температур", "нагрев", "перегрев", "жарко"], act_sys_temperature),
    (["диагностик", "состояние системы", "состояние компьютера"], act_sys_diagnostics),
    (["нагрузк", "загрузк"], act_sys_load),
    (("свободн", "мест"), act_sys_disks),
    (("диск", "мест"), act_sys_disks),
    (["сколько места"], act_sys_disks),
    (["ip адрес", "ай пи", "мой ip", "адрес в сети"], act_sys_ip),
    (["аптайм", "время работы", "как долго работает"], act_sys_uptime),
    (["что грузит", "что тормозит", "что ест память", "топ процессов"], act_sys_top),
]


def dump():
    tree = fetch_tree()
    if not tree:
        print("LHM не отвечает на", lhm_url())
        return
    for s in sensors(tree):
        print(f"{s['kind']:6} {s['group']:5} {s['hw'][:28]:28} {s['name'][:28]:28} {s['value']}")
    items = sensors(tree)
    print("\nCPU temp:", cpu_temp(items), "| GPU temp:", gpu_temp(items),
          "| CPU load:", cpu_load(items), "| GPU load:", gpu_load(items),
          "| RAM:", ram_load(items))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "dump":
        dump()
    else:
        act_sys_diagnostics()
