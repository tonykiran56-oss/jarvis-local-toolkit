"""Лёгкая локальная Vision-модель (VLM) для анализа активного окна. ВЫКЛЮЧЕНО по умолчанию (vlm.json).
llama-mtmd-cli на процессоре (видеопамять занята моделью 4B), запускается на каждый запрос (~8 с) и ничего не держит в памяти. Снимок уменьшается, на миг кладётся в output/_vlm_*.jpg (нужен CLI) и сразу удаляется,
на диск и в сеть не уходит. Окна паролей/банков и браузеры/мессенджеры (SKIP_TITLES) не анализируются.
Ответ модели это ДАННЫЕ: он только озвучивается/пишется в контекст, как команда никогда не выполняется.

Режимы:
  по команде      «опиши экран» (vlm_cmd.py)
  периодически    "periodic": true: раз в interval_s секунд (минимум 60), если окно не менялось stable_s секунд,
                  вы за ПК, не игра, процессор занят меньше max_cpu_pct %. Спрашивает «есть ли ошибка/предупреждение?»
                  и при ответе ДА кладёт событие в шину (говорит proactive.py, раз в час на окно)."""
import io
import json
import os
import re
import subprocess
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(BASE_DIR, "vlm.json")
OUT_DIR = os.path.join(BASE_DIR, "output")
DEFAULT = {
    "enabled": False,
    "exe": os.path.join(BASE_DIR, "llama", "llama-mtmd-cli.exe"),      # путь к llama-mtmd-cli (скачать отдельно)
    "model": os.path.join(BASE_DIR, "models", "SmolVLM-500M-Instruct-Q8_0.gguf"),
    "mmproj": os.path.join(BASE_DIR, "models", "mmproj-SmolVLM-500M-Instruct-Q8_0.gguf"),
    "port": 5005,
    "threads": 4,
    "ctx": 2048,
    "load_timeout": 120,
    "request_timeout": 120,
    "idle_unload_s": 300,
    "max_side": 768,
    "max_tokens": 80,
    "periodic": False,
    "interval_s": 180,
    "stable_s": 20,
    "max_cpu_pct": 60,
    "describe_prompt": "Опиши по-русски одним коротким предложением, что открыто на экране: приложение и что в нём происходит.",
    "alert_prompt": "Есть ли на экране окно с сообщением об ошибке или предупреждением? Ответь по-русски: НЕТ, "
                    "или ДА и через двоеточие кратко какое сообщение.",
}
_BLOCK = re.compile(r"keepass|bitwarden|1password|lastpass|password|парол|банк|bank|wallet|кошел|sber|сбер|privat|приват|"
                    r"monobank|paypal|кредит", re.I)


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
        print("[vlm] vlm.json не прочитан, беру стандартный:", e)
    cfg["interval_s"] = max(60, int(cfg["interval_s"]))
    return cfg


def set_enabled(flag):
    try:
        with open(CFG, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = dict(DEFAULT)
    d["enabled"] = bool(flag)
    tmp = CFG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CFG)


def blocked(title):
    return bool(_BLOCK.search(title or ""))


def grab_jpeg(max_side=768):
    """Снимок основного экрана в памяти: уменьшен, JPEG. Возвращает bytes."""
    from PIL import ImageGrab
    img = ImageGrab.grab().convert("RGB")
    w, h = img.size
    k = max_side / max(w, h)
    if k < 1:
        img = img.resize((int(w * k), int(h * k)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return buf.getvalue()


def clean_answer(text, limit=200):
    t = " ".join((text or "").replace("*", " ").replace("#", " ").split())
    return t[:limit].rsplit(" ", 1)[0] if len(t) > limit else t


def parse_alert(text):
    """Ответ на alert_prompt -> текст сообщения или None. Небольшие модели отвечают нестрого: ищем ДА в начале."""
    t = clean_answer(text, 160)
    m = re.match(r"^\W*(?:да|yes)\b[\s:,.\-—]*(.*)$", t, re.I)
    if not m:
        return None
    return m.group(1).strip() or "сообщение на экране"


class VLM:
    """Запуск llama-mtmd-cli на каждый запрос (сервер не нужен: dev-сборка llama-server путает проектор с моделью).
    Модель 500M грузится за пару секунд, между запросами память не занята."""

    def __init__(self):
        self.busy = False
        self.fail_until = 0.0
        self.last_used = 0.0
        self.lock = threading.Lock()

    def running(self):
        return self.busy

    def stop(self):
        pass

    def idle_check(self, cfg=None):
        pass

    def ask_image(self, jpeg, prompt, cfg=None):
        """-> текст ответа или None. Всё локально; временный jpeg удаляется сразу после запроса."""
        cfg = cfg or config()
        if time.time() < self.fail_until:
            return None
        for key in ("exe", "model", "mmproj"):
            if not os.path.exists(cfg[key]):
                print(f"[vlm] не найден файл ({key}): {cfg[key]}")
                self.fail_until = time.time() + 600
                return None
        if not self.lock.acquire(blocking=False):
            return None                      # уже идёт запрос
        self.busy = True
        os.makedirs(OUT_DIR, exist_ok=True)
        tmp = os.path.join(OUT_DIR, f"_vlm_{os.getpid()}_{int(time.time() * 1000) % 10**9}.jpg")
        try:
            with open(tmp, "wb") as f:
                f.write(jpeg)
            cmd = [cfg["exe"], "-m", cfg["model"], "--mmproj", cfg["mmproj"], "--image", tmp, "-p", prompt,
                   "-ngl", "0", "--no-mmproj-offload", "-t", str(cfg["threads"]), "-c", str(cfg["ctx"]),
                   "-n", str(cfg["max_tokens"]), "--temp", "0.1"]
            try:
                from procutil import BELOW_NORMAL, NO_WINDOW
                flags = NO_WINDOW | BELOW_NORMAL
            except Exception:
                flags = 0
            try:
                r = subprocess.run(cmd, cwd=os.path.dirname(cfg["exe"]), stdin=subprocess.DEVNULL,
                                   capture_output=True, timeout=cfg["request_timeout"], creationflags=flags)
            except subprocess.TimeoutExpired:
                print("[vlm] время вышло")
                return None
            except OSError as e:
                print(f"[vlm] не запустился ({type(e).__name__})")
                self.fail_until = time.time() + 600
                return None
            out = r.stdout.decode("utf-8", "replace")
            if r.returncode != 0 or not out.strip():
                tail = r.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
                print("[vlm] нет ответа:", " | ".join(tail)[:300])
                self.fail_until = time.time() + 120
                return None
            self.last_used = time.time()
            return clean_answer(out)
        finally:
            self.busy = False
            self.lock.release()
            try:
                os.remove(tmp)
            except OSError:
                pass


vlm = VLM()


def describe_screen(title=""):
    """-> (текст или None, причина_отказа или None). Вызывается по голосовой команде."""
    cfg = config()
    if not cfg["enabled"]:
        return None, "Анализ экрана выключен. Скажите: включи анализ экрана."
    if blocked(title):
        return None, "Это окно с паролями или банком, я его не анализирую."
    try:
        jpeg = grab_jpeg(cfg["max_side"])
    except Exception as e:
        return None, f"Не получилось сделать снимок экрана: {type(e).__name__}."
    text = vlm.ask_image(jpeg, cfg["describe_prompt"], cfg)
    return (text, None) if text else (None, "Модель зрения не ответила.")


# ---------- периодический анализ ----------
_stop = threading.Event()
_started = False


def periodic_step(state, gate, cpu_pct, title, since, post, now=None):
    """Один шаг (для потока и тестов). state: last_run, last_title. Возвращает True, если анализ выполнялся."""
    cfg = config()
    now = now or time.time()
    vlm.idle_check(cfg)
    if not (cfg["enabled"] and cfg["periodic"]) or not gate():
        return False
    if not title or blocked(title):
        return False
    try:
        from events import SKIP_TITLES
        if SKIP_TITLES.search(title):
            return False
    except Exception:
        pass
    if now - since < cfg["stable_s"] or now - state.get("last_run", 0) < cfg["interval_s"]:
        return False
    if state.get("last_title") == title and now - state.get("last_run", 0) < cfg["interval_s"] * 5:
        return False                      # то же окно уже смотрели недавно
    if cpu_pct() >= cfg["max_cpu_pct"]:
        return False
    state.update(last_run=now, last_title=title)
    try:
        jpeg = grab_jpeg(cfg["max_side"])
    except Exception:
        return True
    ans = vlm.ask_image(jpeg, cfg["alert_prompt"], cfg)
    msg = parse_alert(ans or "")
    if msg:
        post("vlm_alert", f"vlm{abs(hash((title, msg))) % 10**8}",
             f"Сэр, на экране, похоже, сообщение: {msg[:80]}.", "mid")
    return True


def start_periodic(gate):
    """Поток периодического анализа (по умолчанию он ничего не делает: periodic = false)."""
    global _started
    if _started:
        return
    _started = True

    def cpu():
        try:
            import psutil
            return psutil.cpu_percent(None)
        except Exception:
            return 100.0

    def loop():
        import events
        state = {}
        while not _stop.wait(5):
            try:
                periodic_step(state, gate, cpu, events.window_state["title"], events.window_state["since"], events.post)
            except Exception as e:
                print("[vlm] периодический анализ:", repr(e))
    threading.Thread(target=loop, daemon=True, name="vlm-periodic").start()


def stop():
    _stop.set()
    vlm.stop()
