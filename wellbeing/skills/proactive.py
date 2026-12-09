"""Проактивные напоминания: движок правил на Python, БЕЗ нейросети (модель не нужна и не используется).

Раз в TICK секунд смотрит на состояние ПК и ваше присутствие и, если сработало правило, говорит одну фразу.
Правила (все включаются и настраиваются в меню «Напоминания»):
  вода · глаза · размяться · кофе · приём пищи · температура CPU/GPU · прогулка · мало места на диске ·
  заметки на сегодня · давно без перезагрузки · сводка готова · конец рабочего дня · поздняя работа ·
  (по желанию) важное письмо.
Как не мешать: молчит, пока вы отошли от ПК (нет ввода 5+ минут); при перерыве 10+ минут таймеры воды/глаз/разминки
начинаются заново; не перебивает речь Джарвиса; не чаще одной фразы в MIN_GAP минут (кроме перегрева);
в полноэкранном окне (игра, видео) ждёт, кроме перегрева; при блокировке и в режиме паранойи молчит;
«отложи напоминания на час» и «выключи напоминания» голосом.
"""
import json
import os
import random
import re
import threading
import time
from datetime import datetime, timedelta

try:
    from jarvis_audio import say_file, say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

    def say_file(n, t="", *a, **k):
        print("Джарвис:", t or n)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(BASE_DIR, "proactive_state.json")
OUT_DIR = os.path.join(BASE_DIR, "output")
SOUNDS = os.path.join(BASE_DIR, "sounds")
TICK = 30
AWAY_S = 300            # нет ввода 5 минут: вы отошли
BREAK_S = 600           # перерыв 10 минут: таймеры воды/глаз/разминки начинаются заново
TEMP_CHECK_S, DISK_CHECK_S, MAIL_CHECK_S = 60, 1800, 600
PROC_CHECK_S = 60          # наблюдение за процессами (подозрительные запуски, долгая нагрузка)
SOUND_KEYS = {"water": "water", "coffee": "coffee"}   # уже записанные у вас реплики из папки sounds

# ключ: (значение по умолчанию, тип, мин, макс) -- те же значения нужны в settings.py (см. ПРАВКИ)
DEFAULTS = {
    "pro_enabled": True, "pro_wake_start": 8, "pro_wake_end": 23, "pro_min_gap": 8, "pro_send_tg": False,
    "pro_water": True, "pro_water_min": 50,
    "pro_eyes": True, "pro_eyes_min": 25,
    "pro_stretch": True, "pro_stretch_min": 50,
    "pro_coffee": True, "pro_coffee_times": "10:30,15:30",
    "pro_meal": False, "pro_meal_times": "13:00,19:00",
    "pro_temp": True, "pro_temp_cpu": 85, "pro_temp_gpu": 85,
    "pro_walk": True, "pro_walk_time": "18:30",
    "pro_disk": True, "pro_disk_gb": 15,
    "pro_tasks": True, "pro_tasks_times": "09:30",
    "pro_uptime": True, "pro_uptime_days": 7,
    "pro_summary": True,
    "pro_endday": True, "pro_endday_time": "18:00",
    "pro_late": True, "pro_late_hour": 23,
    "pro_mail": False,
    "pro_events": True,      # шина событий: сообщения об ошибках в окнах, находки vlm (events.py)
    "pro_events_window": True,   # следить за активным окном и читать в нём ошибки (UI Automation)
    "pro_proc": True,        # наблюдение за процессами: только голос и журнал output\watch.log
}


def cfg():
    c = dict(DEFAULTS)
    try:
        import settings
        for k in c:
            try:
                c[k] = settings.get(k)
            except Exception:
                pass
    except Exception:
        pass
    return c


def parse_times(s):
    """«10:30, 15:30» -> [(10,30),(15,30)]; мусор пропускается."""
    out = []
    for part in re.split(r"[,\s;]+", str(s or "")):
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", part)
        if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
            out.append((int(m.group(1)), int(m.group(2))))
    return out[:8]


# ---------------- слой Windows (подменяется в тестах) ----------------
class Backend:
    def idle_seconds(self):
        import ctypes

        class LII(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        li = LII()
        li.cbSize = ctypes.sizeof(li)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return 0.0
        return ((ctypes.windll.kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0

    def fullscreen(self):
        """Активное окно закрывает весь монитор (игра, видео на весь экран)."""
        try:
            import win32api
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            if not hwnd or win32gui.GetClassName(hwnd) in ("Progman", "WorkerW", "Shell_TrayWnd"):
                return False
            l, t, r, b = win32gui.GetWindowRect(hwnd)
            mon = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd))["Monitor"]
            return (l, t, r, b) == tuple(mon)
        except Exception:
            return False

    def locked(self):
        try:
            from skills import security
            return security.paranoia_active() or security.backend.session_locked()
        except Exception:
            return False

    def boot_time(self):
        import psutil
        return psutil.boot_time()

    def disks(self):
        try:
            from skills import sysinfo
            return sysinfo.disks()      # [(буква, свободно ГБ, всего ГБ)]
        except Exception:               # группа «system» не установлена: правило просто молчит
            return []

    def temps(self):
        """(cpu, gpu) в градусах или (None, None), если LHM недоступен."""
        try:
            from skills import sysinfo
            tree = sysinfo.fetch_tree()
            if not tree:
                return None, None
            items = sysinfo.sensors(tree)
            return sysinfo.cpu_temp(items), sysinfo.gpu_temp(items)
        except Exception:               # группа «system» не установлена или датчики недоступны
            return None, None

    def notes_today(self, today):
        """Невыполненные заметки на сегодня (тексты без секретов). Выполнено: начинается с [x], ✓, «сделано», «готово»."""
        import sqlite3
        path = os.path.join(BASE_DIR, "memory.db")
        if not os.path.exists(path):
            return []
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1)
        out = []
        try:
            cols = [r[1] for r in con.execute("PRAGMA table_info(notes)")]
            if not cols:
                return []
            tc = next((c for c in ("text", "note", "content", "fact") if c in cols), None) or \
                next(c for c in cols if c.lower() != "id")
            dc = next((c for c in ("created", "created_at", "ts", "date", "time") if c in cols), None)
            sel = f"{tc}, {dc}" if dc else f"{tc}, NULL"
            for text, d in con.execute(f"SELECT {sel} FROM notes ORDER BY rowid DESC LIMIT 200"):
                if isinstance(d, (int, float)):
                    d = datetime.fromtimestamp(d).strftime("%Y-%m-%d")
                text = str(text or "").strip()
                if re.match(r"^(\[x\]|✓|сделано|готово)", text.lower()) or self._secret(text):
                    continue
                if str(d or "").startswith(today) or "сегодня" in text.lower():
                    out.append(text)
        finally:
            con.close()
        return out

    @staticmethod
    def _secret(text):
        try:
            import memory_vec
            return bool(memory_vec.is_secret(text))
        except Exception:
            return bool(re.search(r"парол|seed|сид.?фраз|private key|\bpin\b|пин.?код|\bcvv\b|api.?key|токен|token", text, re.I))

    def busy(self):
        try:
            from jarvis_audio import is_speaking
            return bool(is_speaking())
        except Exception:
            return False

    def proc_findings(self):
        """Находки наблюдения за процессами (watch.py): [{key, level, text}]. Только чтение."""
        import watch
        return watch.poll()

    def mail_signature(self):
        from skills import mail
        total, items = mail.unread(force=True)
        return (total, (items[0]["sender"], items[0]["subject"]) if items else None)


class Msg:
    def __init__(self, rule, prio, text, sound=None, bypass_gap=False, bypass_fullscreen=False):
        self.rule, self.prio, self.text, self.sound = rule, prio, text, sound
        self.bypass_gap, self.bypass_fullscreen = bypass_gap, bypass_fullscreen


def _pick(*variants):
    return random.choice(variants)


def _sound_exists(key):
    return any(os.path.exists(os.path.join(SOUNDS, key + ext)) for ext in (".wav", ".mp3"))


# ---------------- движок ----------------
class Engine:
    def __init__(self, backend=None, now_fn=None, speak=None, state_path=None, config=None):
        self.b = backend or Backend()
        self.now_fn = now_fn or time.time
        self.speak_fn = speak or self._speak
        self.path = state_path or STATE_FILE
        self.config = config or cfg
        self.st = self._load()
        self.work_start = None
        self.away_since = None
        self.break_applied = False
        self.last_spoken = 0.0
        self.last_check = {}
        self.temp_hits = 0
        self.lock = threading.Lock()

    # --- состояние ---
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            s = {}
        return {"next": s.get("next", {}), "slots": s.get("slots", {}), "snooze_until": s.get("snooze_until", 0),
                "digest": s.get("digest", 0), "mail": s.get("mail")}

    def _save(self):
        try:
            today = datetime.fromtimestamp(self.now_fn()).strftime("%Y-%m-%d")
            self.st["slots"] = {k: v for k, v in self.st["slots"].items() if k.startswith(today)}
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.st, f)
        except OSError:
            pass

    def _speak(self, msg):
        if msg.sound and _sound_exists(msg.sound):
            say_file(msg.sound, msg.text)
        else:
            say_text(msg.text)
        if self.config().get("pro_send_tg"):
            try:
                import tg_control
                tg_control.send(msg.text)
            except Exception:
                pass

    # --- управление голосом ---
    def snooze(self, minutes):
        self.st["snooze_until"] = self.now_fn() + minutes * 60
        self._save()

    def ack(self, kind):
        now, c = self.now_fn(), self.config()
        n = self.st["next"]
        if kind == "water":
            n["water"] = now + self._water_gap(c)
        elif kind == "eyes":
            n["eyes"] = now + c["pro_eyes_min"] * 60
        elif kind == "stretch":
            n["stretch"] = now + c["pro_stretch_min"] * 60
            n["eyes"] = now + c["pro_eyes_min"] * 60
            self.work_start = now
        elif kind == "walk":
            self.st["slots"][self._day() + "|walk"] = True
        self._save()

    # --- вспомогательное ---
    def _day(self):
        return datetime.fromtimestamp(self.now_fn()).strftime("%Y-%m-%d")

    @staticmethod
    def _water_gap(c):
        lo = max(5, int(c["pro_water_min"]))
        return random.randint(lo, lo + 15) * 60

    def _interval_due(self, rule, minutes, need_work_min=None):
        now = self.now_fn()
        nxt = self.st["next"].get(rule)
        if nxt is None:
            self.st["next"][rule] = now + minutes * 60
            return False
        if now < nxt:
            return False
        if need_work_min is not None and self._work_min() < need_work_min:
            return False
        return True

    def _work_min(self):
        return 0 if self.work_start is None else (self.now_fn() - self.work_start) / 60

    def _slot_due(self, rule, times, window_min):
        now = datetime.fromtimestamp(self.now_fn())
        for hh, mm in times:
            start = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            key = f"{self._day()}|{rule}|{hh:02d}:{mm:02d}"
            if start <= now < start + timedelta(minutes=window_min) and not self.st["slots"].get(key):
                return key
        return None

    def _checked(self, name, every_s):
        now = self.now_fn()
        if now - self.last_check.get(name, 0) < every_s:
            return False
        self.last_check[name] = now
        return True

    # --- правила ---
    def _rules(self, c):
        now_ts = self.now_fn()
        now = datetime.fromtimestamp(now_ts)
        hour = now.hour
        awake = c["pro_wake_start"] <= hour < c["pro_wake_end"]
        out = []

        if c["pro_temp"] and self._checked("temp", TEMP_CHECK_S):
            cpu, gpu = self.b.temps()
            hot = [(n, v, lim) for n, v, lim in (("процессора", cpu, c["pro_temp_cpu"]), ("видеокарты", gpu, c["pro_temp_gpu"]))
                   if v is not None and v >= lim]
            self.temp_hits = self.temp_hits + 1 if hot else 0
            if self.temp_hits >= 2 and now_ts >= self.st["next"].get("temp", 0):
                n, v, lim = max(hot, key=lambda x: x[1] - x[2])
                out.append(Msg("temp", 0, f"Сэр, температура {n} {round(v)} градусов, выше порога {lim}. "
                                          "Проверьте охлаждение или снизьте нагрузку.", bypass_gap=True, bypass_fullscreen=True))
        if c["pro_events"]:
            try:
                import events
                for ev in events.pending(now_ts):
                    k = "ev:" + ev["key"]
                    if now_ts >= self.st["next"].get(k, 0):
                        high = ev["level"] == "high"
                        out.append(Msg(k, 1 if high else 3, ev["text"], bypass_gap=high))
                        break
            except Exception as e:
                if self.last_check.get("ev_err") != str(e):
                    self.last_check["ev_err"] = str(e)
                    print("[напоминания] шина событий:", repr(e))
        if c["pro_proc"] and self._checked("proc", PROC_CHECK_S):
            try:
                found = self.b.proc_findings()
            except Exception as e:
                found = []
                if self.last_check.get("proc_err") != str(e):
                    self.last_check["proc_err"] = str(e)
                    print("[напоминания] наблюдение за процессами:", repr(e))
            for f in found:
                k = "proc:" + f["key"]
                if now_ts >= self.st["next"].get(k, 0):
                    high = f["level"] == "high"
                    out.append(Msg(k, 0 if high else 2, f["text"], bypass_gap=high, bypass_fullscreen=high))
                    break
        if c["pro_disk"] and self._checked("disk", DISK_CHECK_S):
            for name, free, _ in self.b.disks():
                if free < c["pro_disk_gb"] and now_ts >= self.st["next"].get("disk:" + name, 0):
                    out.append(Msg("disk:" + name, 1, f"Сэр, на диске {name} осталось {round(free)} гигабайт. Пора почистить."))
                    break
        if c["pro_late"] and (hour >= c["pro_late_hour"] or hour < 5) and now_ts >= self.st["next"].get("late", 0):
            out.append(Msg("late", 2, _pick(f"Сэр, уже {now:%H:%M}. Поздняя работа вредит сну, рекомендую завершать.",
                                             f"Сэр, время позднее, {now:%H:%M}. Предлагаю сохранить работу и отдохнуть.")))
        if awake:
            if c["pro_stretch"] and self._interval_due("stretch", c["pro_stretch_min"], c["pro_stretch_min"]):
                m = round(self._work_min())
                out.append(Msg("stretch", 2, _pick(f"Сэр, вы за компьютером уже {m} минут. Встаньте и разомнитесь.",
                                                    f"Сэр, пора размяться: {m} минут без перерыва.")))
            if c["pro_eyes"] and self._interval_due("eyes", c["pro_eyes_min"], c["pro_eyes_min"]):
                out.append(Msg("eyes", 3, _pick("Сэр, дайте глазам отдохнуть: посмотрите вдаль двадцать секунд.",
                                                 "Сэр, пауза для глаз. Посмотрите в окно на двадцать секунд.")))
            if c["pro_water"] and self._interval_due("water", c["pro_water_min"]):
                out.append(Msg("water", 3, "Сэр, рекомендую выпить стакан воды.", sound=SOUND_KEYS["water"]))
            if c["pro_coffee"]:
                key = self._slot_due("coffee", parse_times(c["pro_coffee_times"]), 30)
                if key:
                    out.append(Msg(key, 4, "Сэр, самое время для кофе или чая.", sound=SOUND_KEYS["coffee"]))
            if c["pro_meal"]:
                key = self._slot_due("meal", parse_times(c["pro_meal_times"]), 40)
                if key:
                    out.append(Msg(key, 4, "Сэр, пора сделать перерыв на еду."))
            if c["pro_walk"]:
                key = self._slot_due("walk", parse_times(c["pro_walk_time"]), 90)
                if key:
                    out.append(Msg(key, 4, "Сэр, время для прогулки или пробежки. Свежий воздух пойдёт на пользу."))
            tasks = None
            for rule, setting, window, prio in (("tasks", "pro_tasks_times", 60, 3), ("endday", "pro_endday_time", 90, 2)):
                enabled = c["pro_tasks"] if rule == "tasks" else c["pro_endday"]
                if not enabled:
                    continue
                key = self._slot_due(rule, parse_times(c[setting]), window)
                if key:
                    tasks = self.b.notes_today(self._day()) if tasks is None else tasks
                    if tasks:
                        n = len(tasks)
                        word = "заметка" if n % 10 == 1 and n % 100 != 11 else "заметки" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "заметок"
                        if rule == "tasks":
                            text = f"Сэр, на сегодня у вас {n} {word}. Скажите «прочитай заметки»."
                        else:
                            text = f"Сэр, рабочий день подходит к концу. Незакрытых заметок: {n}."
                        out.append(Msg(key, prio, text))
                    else:
                        self.st["slots"][key] = True    # заметок нет: день не отмечаем напрасно, слот закрываем
            if c["pro_uptime"] and self._work_min() >= 10 and now_ts >= self.st["next"].get("uptime", 0):
                try:
                    days = (now_ts - self.b.boot_time()) / 86400
                except Exception:       # psutil не установлен
                    days = 0
                if days >= c["pro_uptime_days"]:
                    out.append(Msg("uptime", 5, f"Сэр, компьютер не перезагружался {int(days)} дней. Стоит перезагрузить."))
                else:
                    self.st["next"]["uptime"] = now_ts + 6 * 3600
            if c["pro_summary"] and self._checked("digest", 120):
                p = os.path.join(OUT_DIR, f"digest_{now:%Y-%m-%d}.md")
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    mt = 0
                if mt and mt > self.st["digest"]:
                    out.append(Msg("digest", 5, "Сэр, сводка за сегодня готова."))
            if c["pro_mail"] and self._checked("mail", MAIL_CHECK_S):
                try:
                    sig = self.b.mail_signature()
                except Exception:
                    sig = None
                prev = self.st["mail"]
                if sig is not None:
                    self.st["mail"] = [sig[0], list(sig[1]) if sig[1] else None]
                    if prev is not None and sig[1] and list(sig[1]) != (prev[1] or None):
                        out.append(Msg("mail", 4, f"Сэр, пришло важное письмо от {sig[1][0]}."))
        return out

    def _fired(self, msg, c):
        """Что запомнить после того, как фраза прозвучала."""
        now, n, r = self.now_fn(), self.st["next"], msg.rule
        if "|" in r:                                  # слот по времени
            self.st["slots"][r] = True
        elif r == "water":
            n["water"] = now + self._water_gap(c)
        elif r == "eyes":
            n["eyes"] = now + c["pro_eyes_min"] * 60
        elif r == "stretch":
            n["stretch"] = now + c["pro_stretch_min"] * 60
            n["eyes"] = now + c["pro_eyes_min"] * 60   # разминка заодно отдых для глаз
        elif r == "temp":
            n["temp"] = now + 20 * 60
        elif r.startswith("ev:"):
            n[r] = now + 3600                          # одно и то же событие не чаще раза в час
            try:
                import events
                events.done(r[3:])
            except Exception:
                pass
            if len(n) > 300:
                for k in [k for k, v in n.items() if k.startswith("ev:") and v < now]:
                    del n[k]
        elif r.startswith("proc:"):
            n[r] = now + (3 if r.endswith(":masq") else 6) * 3600     # одно и то же не чаще, чем раз в несколько часов
            if len(n) > 200:                                          # ключи процессов не копим бесконечно
                for k in [k for k, v in n.items() if k.startswith("proc:") and v < now]:
                    del n[k]
        elif r.startswith("disk:"):
            n[r] = now + 12 * 3600
        elif r == "late":
            n["late"] = now + 40 * 60
        elif r == "uptime":
            n["uptime"] = now + 24 * 3600
        elif r == "digest":
            try:
                self.st["digest"] = os.path.getmtime(os.path.join(OUT_DIR, f"digest_{datetime.fromtimestamp(now):%Y-%m-%d}.md"))
            except OSError:
                self.st["digest"] = now

    def tick(self):
        """Один шаг. Возвращает сказанное Msg или None."""
        with self.lock:
            c = self.config()
            now = self.now_fn()
            if not c["pro_enabled"] or now < self.st["snooze_until"] or self.b.locked():
                self.work_start = None
                return None
            if self.b.idle_seconds() >= AWAY_S:           # вы отошли
                self.work_start = None
                if self.away_since is None:
                    self.away_since, self.break_applied = now, False
                if not self.break_applied and now - self.away_since >= BREAK_S - AWAY_S:
                    self.break_applied = True               # отдых засчитан: таймеры начинаются заново
                    n = self.st["next"]
                    n["water"], n["eyes"], n["stretch"] = (now + self._water_gap(c), now + c["pro_eyes_min"] * 60,
                                                           now + c["pro_stretch_min"] * 60)
                    self._save()
                return None
            self.away_since = None
            if self.work_start is None:
                self.work_start = now
            due = sorted(self._rules(c), key=lambda m: m.prio)
            if not due or self.b.busy():
                self._save()
                return None
            msg = due[0]
            if not msg.bypass_gap and now - self.last_spoken < c["pro_min_gap"] * 60:
                self._save()
                return None
            if not msg.bypass_fullscreen and self.b.fullscreen():
                self._save()
                return None
            self.speak_fn(msg)
            self.last_spoken = now
            self._fired(msg, c)
            self._save()
            return msg


engine = None
_thread = None
_stop = threading.Event()


def _loop():
    while not _stop.wait(TICK):
        try:
            engine.tick()
        except Exception as e:
            print("[напоминания] ошибка:", type(e).__name__, e)


def start():
    """Запустить фоновый поток (вызывать из start_reminders() вместо smart_reminders)."""
    global engine, _thread
    if _thread and _thread.is_alive():
        return
    engine = Engine()
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="proactive")
    _thread.start()
    print("[напоминания] движок запущен")
    try:                    # источники событий: активное окно, периодический анализ экрана (vlm, если включён)
        import events

        def gate():
            try:
                b = engine.b
                return not b.locked() and not b.fullscreen() and b.idle_seconds() < AWAY_S and not b.busy()
            except Exception:
                return False
        c = cfg()
        if c.get("pro_events", True):
            events.start_watchers(gate, window=bool(c.get("pro_events_window", True)))
            import vlm
            vlm.start_periodic(gate)
        if c.get("pro_pilot", True):          # «пилот»: подсказки по тому, чем вы заняты (pilot.py)
            import pilot
            pilot.start(engine.b.idle_seconds, engine.b.locked, engine.b.fullscreen)
    except Exception as e:
        print("[напоминания] источники событий не запущены:", repr(e))


def stop():
    _stop.set()


# ---------------- голосовые команды ----------------
def _num(text):
    try:
        from commands import parse_russian_number
        text = parse_russian_number(text)
    except Exception:
        pass
    m = re.search(r"\d+", text)
    return int(m.group(0)) if m else None


def _eng():
    global engine
    if engine is None:
        engine = Engine()
    return engine


def act_snooze(cmd=""):
    low = cmd.lower()
    n = _num(low)
    if "час" in low and "мин" not in low:
        minutes = (n or 1) * 60
    else:
        minutes = n or 60
    minutes = max(1, min(720, minutes))
    _eng().snooze(minutes)
    say_text(f"Хорошо, сэр. Напоминания отложены на {minutes} мин.")


def _set_enabled(on):
    try:
        import settings
        settings.save({"pro_enabled": on})
    except Exception as e:
        print("[напоминания] не удалось сохранить:", repr(e))
        say_text("Не удалось сохранить настройку.")
        return
    say_text("Напоминания включены, сэр." if on else "Напоминания выключены, сэр.")


def act_reminders_on():
    _set_enabled(True)


def act_reminders_off():
    _set_enabled(False)


def act_reminders_status():
    c = cfg()
    e = _eng()
    left = max(0, e.st["snooze_until"] - time.time())
    if not c["pro_enabled"]:
        say_text("Напоминания выключены.")
    elif left:
        say_text(f"Напоминания отложены ещё на {round(left / 60)} мин.")
    else:
        say_text("Напоминания работают, сэр.")


def _ack(kind, reply="Хорошо, сэр, засчитано."):
    def act():
        _eng().ack(kind)
        say_text(reply)
    act.__name__ = f"act_ack_{kind}"
    return act


act_ack_water = _ack("water")
act_ack_stretch = _ack("stretch")
act_ack_eyes = _ack("eyes")
act_ack_walk = _ack("walk", "Отлично, сэр. Засчитано.")

TITLES = {act_snooze: "отложить напоминания", act_reminders_on: "напоминания включены",
          act_reminders_off: "напоминания выключены", act_reminders_status: "статус напоминаний",
          act_ack_water: "вода засчитана", act_ack_stretch: "разминка засчитана",
          act_ack_eyes: "отдых глаз засчитан", act_ack_walk: "прогулка засчитана"}

# ставить В НАЧАЛО списка: «выпил воды» иначе попадёт в старое ["вода","воды"], «напоминания» в «напомни»
COMMANDS = [
    (("отложи", "напомин"), act_snooze),
    (("не", "напоминай"), act_snooze),
    (("напомин", "пауз"), act_snooze),
    (("включи", "напомин"), act_reminders_on),
    (("выключи", "напомин"), act_reminders_off),
    (("отключи", "напомин"), act_reminders_off),
    (("статус", "напомин"), act_reminders_status),
    (["я попил", "я выпил воды", "я выпил воду", "попила", "выпил стакан"], act_ack_water),
    (["я размялся", "я размялась", "я встал", "размялся"], act_ack_stretch),
    (("глаз", "отдохнул"), act_ack_eyes),
    (["я погулял", "я пробежал", "вернулся с прогулки", "погуляла"], act_ack_walk),
]
