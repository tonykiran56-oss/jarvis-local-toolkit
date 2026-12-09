"""
Управление Джарвисом из Telegram (бот отвечает только вам).

Команды боту:
  /status      состояние: умный режим, модель, рабочий режим, сводка, память
  /digest [N]  главное из свежей сводки (по умолчанию 8 пунктов)
  /file        прислать файл сводки целиком
  /run         запустить рабочий режим (сбор и разбор новостей), /cancel отменить
  /ask вопрос  спросить локальную модель (обычный текст без «/» тоже считается вопросом)
  /smart_on    включить умный режим,  /smart_off  выключить и освободить память
  /code вопрос    код и технические вопросы (Qwen3 8B), полный ответ приходит файлом
  /deep вопрос    «подумай глубже»: 8B с рассуждением, несколько минут (без вопроса: повтор прошлого)
  /stop           прервать идущий ответ модели и озвучку на ПК
  /last           прислать файл последнего длинного ответа
  /remember факт  запомнить;  /recall [о чём]  вспомнить;  /note текст  заметка;  /notes  заметки
  /find название  найти файл на ПК (только поиск, ничего не открывается и не отправляется)
  /settings       безопасные настройки;  /set ключ значение  изменить одну из них
  /say текст   Джарвис произнесёт фразу на ПК (в тихие часы: /say! текст)
  /alerts      срочные оповещения: /alerts now (проверить сейчас), on, off
  /help        список команд
  Уточнения («а завтра?», «а в Киеве?», «подробней») понимают предыдущий вопрос и ответ, в том числе заданные голосом на ПК.
  Голосовое сообщение: распознаётся Whisper и уходит модели как вопрос; короткие
  «статус» и «сводка» выполняются как команды. Нужно: pip install faster-whisper

Безопасность:
  • Бот слушает только ваш личный чат: сообщение принимается, если и чат, и отправитель
    совпадают с TG_CHAT_ID. Остальным бот не отвечает вообще.
  • Никаких произвольных команд: только фиксированный список выше. Ответы модели
    отправляются как текст и никогда не выполняются.
  • При запуске накопившиеся старые сообщения пропускаются (чтобы «/run» из вчерашнего
    дня не сработал после перезапуска).
  • Токен берётся из переменной среды и нигде не печатается.

Подключение (один раз): в точке запуска Джарвиса, после start_reminders(), добавьте
    import tg_control; tg_control.start()
Переменные среды те же, что у work_mode.py: TG_BOT_TOKEN и TG_CHAT_ID.
"""

import glob
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime

import requests

try:
    import secrets_store; secrets_store.load_env()
except Exception:
    pass
try:
    from smart_mode import smart
except Exception as _e:  # модуль можно использовать и без умного режима
    smart = None
    print("[tg] умный режим недоступен:", type(_e).__name__)
try:
    from procutil import (INSTANCE_LOCK, NO_WINDOW, available_ram_gb, kill_pid_tree,
                          lock_active, lock_pid)
except Exception as _e:
    INSTANCE_LOCK = None
    NO_WINDOW = 0
    available_ram_gb = lambda: None  # noqa: E731
    kill_pid_tree = lambda pid: None  # noqa: E731
    lock_active = lambda path: False  # noqa: E731
    lock_pid = lambda path: None  # noqa: E731
    print("[tg] procutil недоступен:", type(_e).__name__)

try:
    import memory_db
except Exception as _e:
    memory_db = None
    print("[tg] память недоступна:", type(_e).__name__)
try:
    import context as ctx          # общий контекст диалога (голос, окно, Telegram)
    import followup_core as fu     # правила уточнений: «а завтра», «подробней»
except Exception as _e:
    ctx = fu = None
    print("[tg] общий контекст недоступен:", type(_e).__name__)
try:
    import settings
except Exception as _e:
    settings = None
    print("[tg] настройки недоступны:", type(_e).__name__)
try:
    from skills.files import parse_query as _parse_file_query, search as _search_files
except Exception as _e:
    _search_files = None
    print("[tg] поиск файлов недоступен:", type(_e).__name__)
try:
    import alerts
except Exception as _e:
    alerts = None
    print("[tg] срочные оповещения недоступны:", type(_e).__name__)
try:
    from jarvis_audio import say_text, stop_speaking
except Exception as _e:  # на машине без звука /say просто сообщит об этом
    say_text = None
    stop_speaking = None
    print("[tg] озвучка недоступна:", type(_e).__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE_DIR, "output")
SEEN_FILE = os.path.join(BASE_DIR, "seen.json")
WORK_SCRIPT = os.path.join(BASE_DIR, "work_mode.py")

TOKEN = os.environ.get("TG_BOT_TOKEN", "")
try:
    CHAT_ID = int(os.environ.get("TG_CHAT_ID", ""))
except ValueError:
    CHAT_ID = 0

POLL_TIMEOUT = 30          # секунд ожидания новых сообщений за один запрос
MIN_GAP = 1.0              # не чаще одной команды в секунду
MAX_MSG = 3900             # лимит Telegram 4096 знаков
DIGEST_MAX_AGE_DAYS = 2    # сводка старше считается устаревшей
ASK_MAX_CHARS = 600        # длиннее вопрос не принимаем (контекст модели небольшой)
BIG_MAX_CHARS = 2000       # код и «подумай глубже»: вопросы могут быть длиннее
FACT_MAX_CHARS = 300
NOTE_MAX_CHARS = 1000
# Настройки, которые можно менять из Telegram. Промпты, пути, токены и сам tg_enabled сюда не входят:
# отключить бота или подменить промпт удалённо нельзя.
REMOTE_SETTINGS = ("idle_minutes", "reply_style", "send_long_tg", "smart_autostart",
                   "alerts_enabled", "alerts_interval_min", "sync_enabled", "work_send_tg")
SAY_MAX_CHARS = 300        # длиннее фразу Джарвис не произносит
VOICE_MAX_SEC = 120        # более длинные голосовые не обрабатываем
WHISPER_MODEL = "small"    # "base" быстрее и легче, "small" точнее (около 1 ГБ ОЗУ)
WHISPER_IDLE_SEC = 600     # столько простоя, и модель распознавания выгружается из памяти

MENU = [
    ("status", "состояние Джарвиса"),
    ("digest", "главное из сводки"),
    ("file", "файл сводки"),
    ("run", "запустить сбор сводки"),
    ("cancel", "отменить сбор"),
    ("ask", "спросить модель"),
    ("smart_on", "включить умный режим"),
    ("smart_off", "выключить умный режим"),
    ("code", "код и технические вопросы (8B)"),
    ("deep", "подумай глубже (8B, долго)"),
    ("stop", "прервать ответ"),
    ("last", "файл последнего длинного ответа"),
    ("remember", "запомнить факт"),
    ("recall", "вспомнить"),
    ("note", "добавить заметку"),
    ("notes", "последние заметки"),
    ("find", "найти файл на ПК"),
    ("settings", "настройки"),
    ("set", "изменить настройку"),
    ("say", "Джарвис произнесёт фразу"),
    ("alerts", "срочные оповещения"),
    ("help", "список команд"),
]

_stop = threading.Event()
_thread = None
_ask_busy = threading.Lock()
_last_cmd = 0.0
_rejected = 0


# ---------- Telegram API ----------
def _api(method, files=None, http_timeout=40, **params):
    """Вызов метода Bot API. Возвращает result или None. Ошибки без URL: в нём токен.
    http_timeout: сколько ждать ответ сервера; params (в том числе timeout для long polling) уходят в Telegram."""
    try:
        r = requests.post(f"https://api.telegram.org/bot{TOKEN}/{method}", data=params,
                          files=files, timeout=http_timeout)
        data = r.json()
        if not data.get("ok"):
            print(f"[tg] {method}: ошибка {data.get('error_code')}")
            return None
        return data.get("result")
    except (requests.RequestException, ValueError) as e:
        print(f"[tg] {method}: {type(e).__name__}")
        return None


def _split(text, limit=MAX_MSG):
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip("\n")
    if text.strip():
        parts.append(text)
    return parts or [""]


def send(text):
    for part in _split(text):
        _api("sendMessage", chat_id=CHAT_ID, text=part, disable_web_page_preview="true")


# ---------- сводка ----------
def latest_digest():
    files = sorted(glob.glob(os.path.join(OUT_DIR, "digest_*.md")))
    return files[-1] if files else None


def parse_digest(path):
    """Возвращает {'date', 'total', 'items'}; items: score, title, source, why, link, category."""
    m = re.search(r"digest_(\d{4}-\d{2}-\d{2})\.md$", path)
    date = datetime.strptime(m.group(1), "%Y-%m-%d").date() if m else None
    items, cat, total = [], "", 0
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return {"date": date, "total": 0, "items": []}
    head = re.compile(r"^\*\*\[(\d)/5\] (.+)\*\* \((.+)\)\s*$")
    for i, line in enumerate(lines):
        t = re.match(r"Проанализировано записей: (\d+)", line)
        if t:
            total = int(t.group(1))
        if line.startswith("## "):
            cat = line[3:].strip()
        h = head.match(line)
        if h:
            why = lines[i + 1].strip() if i + 1 < len(lines) else ""
            link = lines[i + 2].strip() if i + 2 < len(lines) else ""
            items.append({"score": int(h.group(1)), "title": h.group(2), "source": h.group(3),
                          "why": why, "link": link if link.startswith("http") else "", "category": cat})
    return {"date": date, "total": total, "items": items}


def seen_count():
    try:
        with open(SEEN_FILE, encoding="utf-8") as f:
            return len(json.load(f))
    except (OSError, ValueError):
        return None


def _age_text(date):
    if not date:
        return "дата неизвестна"
    days = (datetime.now().date() - date).days
    return {0: "сегодня", 1: "вчера"}.get(days, f"{days} дн. назад")


# ---------- команды ----------
def cmd_help(_arg):
    send("Команды:\n" + "\n".join(f"/{c} — {d}" for c, d in MENU) +
         "\n\nОбычный текст без «/» тоже уходит модели как вопрос.")


def cmd_status(_arg):
    lines = []
    if smart is not None:
        lines.append("Умный режим: " + ("включён" if smart.enabled else "выключен") +
                     (", модель загружена" if smart.is_running() else ", модель не загружена"))
    lines.append("Рабочий режим: " + ("выполняется" if INSTANCE_LOCK and lock_active(INSTANCE_LOCK)
                                      else "не запущен"))
    path = latest_digest()
    if path:
        d = parse_digest(path)
        age = (datetime.now().date() - d["date"]).days if d["date"] else 99
        fresh = "свежая" if age <= DIGEST_MAX_AGE_DAYS else "устаревшая"
        lines.append(f"Сводка: {fresh}, {d['date']:%d.%m.%Y} ({_age_text(d['date'])}), "
                     f"записей {d['total']}, важных {sum(1 for i in d['items'] if i['score'] >= 4)}")
    else:
        lines.append("Сводка: файлов пока нет")
    n = seen_count()
    lines.append("Просмотренных записей в памяти: " + (str(n) if n is not None else "нет файла seen.json"))
    ram = available_ram_gb()
    if ram is not None:
        lines.append(f"Свободно ОЗУ: {ram:.1f} ГБ")
    send("\n".join(lines))


def cmd_digest(arg):
    path = latest_digest()
    if not path:
        send("Сводки пока нет. Запустите /run.")
        return
    try:
        n = max(1, min(20, int(arg))) if arg.strip() else 8
    except ValueError:
        n = 8
    d = parse_digest(path)
    items = sorted(d["items"], key=lambda i: -i["score"])
    top = [i for i in items if i["score"] >= 4] or items
    top = top[:n]
    if not top:
        send(f"В сводке за {d['date']:%d.%m.%Y} важных записей нет.")
        return
    head = f"Сводка за {d['date']:%d.%m.%Y} ({_age_text(d['date'])}), записей {d['total']}"
    if d["date"] and (datetime.now().date() - d["date"]).days > DIGEST_MAX_AGE_DAYS:
        head += "\nВнимание: сводка устарела, /run соберёт новую."
    blocks = [head]
    for k, i in enumerate(top, 1):
        b = f"{k}. [{i['score']}/5] {i['category']}: {i['title']} ({i['source']})"
        if i["why"]:
            b += f"\n{i['why']}"
        if i["link"]:
            b += f"\n{i['link']}"
        blocks.append(b)
    blocks.append("Оценки поставила маленькая модель: проверяйте важное по первоисточнику.")
    send("\n\n".join(blocks))


def cmd_file(_arg):
    path = latest_digest()
    if not path:
        send("Файлов сводки пока нет.")
        return
    with open(path, "rb") as f:
        _api("sendDocument", files={"document": (os.path.basename(path), f)}, http_timeout=60,
             chat_id=CHAT_ID, caption=os.path.basename(path))


def cmd_run(_arg):
    if INSTANCE_LOCK and lock_active(INSTANCE_LOCK):
        send("Рабочий режим уже выполняется.")
        return
    if not os.path.isfile(WORK_SCRIPT):
        send("Не найден work_mode.py рядом с tg_control.py.")
        return
    proc = subprocess.Popen([sys.executable, WORK_SCRIPT], cwd=BASE_DIR, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    send("Запустил рабочий режим. Обычно 15–30 минут, готовую сводку пришлёт сам скрипт.")

    def watch():
        code = proc.wait()
        if code != 0:
            send(f"Рабочий режим завершился с ошибкой (код {code}). Подробности: output\\work_mode.log")

    threading.Thread(target=watch, daemon=True).start()


def cmd_cancel(_arg):
    pid = lock_pid(INSTANCE_LOCK) if INSTANCE_LOCK else None
    if pid and lock_active(INSTANCE_LOCK):
        kill_pid_tree(pid)
        send("Рабочий режим остановлен.")
    else:
        send("Рабочий режим сейчас не запущен.")


def cmd_smart_on(_arg):
    if smart is None:
        send("Умный режим недоступен.")
        return
    smart.enabled = True
    if smart.is_running():
        send("Умный режим уже включён, модель загружена.")
        return
    send("Загружаю модель, это до минуты…")

    def warm():
        if smart.start():
            send("Умный режим включён.")
        else:
            send("Не запустился: " + (smart.error or "неизвестная ошибка"))

    threading.Thread(target=warm, daemon=True).start()


def cmd_smart_off(_arg):
    if smart is None:
        send("Умный режим недоступен.")
        return
    smart.enabled = False
    smart.stop()
    send("Умный режим выключен, память освобождена.")


def _with_context(question):
    """Уточнения («а завтра?», «а в Киеве?», «подробней») получают прошлый вопрос и ответ из общего контекста.
    Только запрос к модели: команды ПК из Telegram по уточнению не выполняются. Без контекста вопрос уходит как есть."""
    if ctx is None or fu is None:
        return question
    low = " ".join(question.lower().split())
    try:
        turns = ctx.recent(1)
        if not turns:
            return question
        if low in fu.MORE_WORDS or low.rstrip("?!. ") in fu.MORE_WORDS:
            return fu.compose_prompt(turns[-1], "раскрой предыдущий ответ подробнее")
        trig, lead = fu.trigger_of(question)
        if trig:
            return fu.compose_prompt(turns[-1], lead)
    except Exception as e:
        print("[tg] контекст:", type(e).__name__)
    return question


def _run_model(question, mode):
    """mode: chat (4B), code (8B, код), deep (8B с рассуждением). Ответ модели только отправляется как текст."""
    question = question.strip()
    if mode == "deep" and not question and smart is not None:
        question = (getattr(smart, "last_question", "") or "").strip()  # «подумай глубже» без вопроса: повтор прошлого
    if not question:
        send({"chat": "Напишите вопрос после команды: /ask как приготовить яблочный пирог",
              "code": "Напишите задачу: /code функция на Python, которая сортирует список словарей по ключу",
              "deep": "Напишите вопрос: /deep почему растёт курс TON? (или просто /deep: повтор прошлого вопроса)"}[mode])
        return
    if smart is None:
        send("Умный режим недоступен.")
        return
    limit = ASK_MAX_CHARS if mode == "chat" else BIG_MAX_CHARS
    if len(question) > limit:
        send(f"Вопрос слишком длинный (больше {limit} знаков).")
        return
    if not _ask_busy.acquire(blocking=False):
        send("Модель ещё отвечает на предыдущий вопрос. Отменить: /stop")
        return

    def work():
        try:
            if mode != "chat":
                smart.set_profile("code")
            if not smart.ready():
                send("Загружаю модель 8B, это 1–2 минуты…" if mode != "chat" else "Загружаю модель, это до минуты…")
            if mode == "deep":
                send("Думаю глубоко, это может занять несколько минут.")
            full = _with_context(question) if mode == "chat" else question
            ok, answer = smart.ask(full, deep=(mode == "deep"))
            if ok:
                if ctx is not None:
                    try:
                        ctx.note_user(question, "telegram")
                        ctx.note_answer(answer)
                    except Exception:
                        pass
                try:
                    smart.log_chat("[Telegram] " + question, answer)
                except Exception:
                    pass
                if mode != "chat" and getattr(smart, "last_file", ""):
                    answer += "\n\nПолный ответ файлом: /last"
            send(answer)
        finally:
            _ask_busy.release()

    threading.Thread(target=work, daemon=True).start()


def cmd_ask(arg):
    _run_model(arg, "chat")


def cmd_code(arg):
    _run_model(arg, "code")


def cmd_deep(arg):
    _run_model(arg, "deep")


def cmd_stop(_arg):
    """Прервать идущий ответ модели и озвучку на ПК."""
    did = []
    if smart is not None:
        smart.abort()
        did.append("ответ модели")
    if stop_speaking is not None:
        try:
            stop_speaking()
            did.append("озвучка")
        except Exception:
            pass
    send("Прервал: " + ", ".join(did) + "." if did else "Прерывать нечего.")


def cmd_last(_arg):
    """Файл последнего длинного ответа (только из папки output)."""
    path = getattr(smart, "last_file", "") if smart is not None else ""
    if not path or not os.path.isfile(path):
        send("Длинных ответов пока не было.")
        return
    real, root = os.path.realpath(path), os.path.realpath(OUT_DIR)
    if os.path.commonpath([real, root]) != root:
        send("Файл вне папки output, не отправляю.")
        return
    with open(real, "rb") as f:
        _api("sendDocument", files={"document": (os.path.basename(real), f)}, http_timeout=60,
             chat_id=CHAT_ID, caption=os.path.basename(real))


# ---------- память ----------
def cmd_remember(arg):
    fact = " ".join(arg.split())
    if not fact:
        send("Напишите, что запомнить: /remember у меня кот Барсик")
    elif len(fact) > FACT_MAX_CHARS:
        send(f"Слишком длинно для факта (больше {FACT_MAX_CHARS} знаков). Для длинного есть /note.")
    elif memory_db is None:
        send("Память недоступна.")
    else:
        send(memory_db.add_fact(fact))


def cmd_recall(arg):
    if memory_db is None:
        send("Память недоступна.")
        return
    q = arg.strip()
    if hasattr(memory_db, "recall_text"):
        send(memory_db.recall_text(q))
        return
    facts = memory_db.get_facts(10)
    send("Помню: " + "; ".join(facts) if facts else "Память пока пуста.")


def cmd_note(arg):
    text = arg.strip()
    if not text:
        send("Напишите заметку: /note купить фильтр для воды")
    elif len(text) > NOTE_MAX_CHARS:
        send(f"Заметка длиннее {NOTE_MAX_CHARS} знаков.")
    elif memory_db is None:
        send("Память недоступна.")
    else:
        send(memory_db.add_note(text))


def cmd_notes(_arg):
    if memory_db is None:
        send("Память недоступна.")
        return
    notes = memory_db.get_notes(10)
    send("Заметки:\n" + "\n".join(notes) if notes else "Заметок пока нет.")


# ---------- файлы ----------
def cmd_find(arg):
    """Только поиск по заданным папкам (skills/files.py). Файлы не открываются и не отправляются."""
    if _search_files is None:
        send("Поиск файлов недоступен (нет skills/files.py).")
        return
    query, exts = _parse_file_query(arg)
    if not query:
        send("Напишите название: /find отчёт за октябрь pdf")
        return

    def work():
        found = _search_files(query, exts)
        send("Нашёл:\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(found, 1)) if found
             else "Ничего похожего не нашёл.")

    threading.Thread(target=work, daemon=True).start()


# ---------- настройки ----------
def cmd_settings(_arg):
    if settings is None:
        send("Настройки недоступны.")
        return
    lines = [f"{k} = {settings.get(k)}" for k in REMOTE_SETTINGS if k in settings.SCHEMA]
    send("Настройки, доступные отсюда:\n" + "\n".join(lines) +
         "\n\nИзменить: /set ключ значение, например /set idle_minutes 5 или /set alerts_enabled выкл")


def cmd_set(arg):
    if settings is None:
        send("Настройки недоступны.")
        return
    key, _, value = arg.strip().partition(" ")
    key, value = key.lower(), value.strip()
    if key not in REMOTE_SETTINGS or key not in settings.SCHEMA:
        send("Такую настройку отсюда менять нельзя. Список: /settings")
        return
    if not value:
        send(f"{key} = {settings.get(key)}")
        return
    try:
        settings.save({key: value})
    except Exception as e:
        print("[tg] /set:", type(e).__name__)
        send("Не удалось сохранить настройку.")
        return
    if key.startswith("alerts_") and alerts is not None:
        try:
            alerts.apply_settings()
        except Exception:
            pass
    send(f"{key} = {settings.get(key)} (сохранено; промпты, голос и расписание меняются только в окне настроек)")


def cmd_say(arg, force=False):
    """Джарвис произносит фразу вслух на ПК. В тихие часы только через /say! (force)."""
    text = arg.strip()
    if not text:
        send("Напишите фразу после команды: /say Обед готов")
        return
    if len(text) > SAY_MAX_CHARS:
        send(f"Фраза слишком длинная (больше {SAY_MAX_CHARS} знаков).")
        return
    if say_text is None:
        send("Озвучка на ПК недоступна.")
        return
    quiet = alerts.in_quiet_hours() if alerts is not None else False
    if quiet and not force:
        send("Сейчас тихие часы, Джарвис промолчит. Чтобы всё равно произнести: /say! " + text[:40])
        return
    threading.Thread(target=say_text, args=(text,), daemon=True).start()
    send("Передал Джарвису.")


def cmd_alerts(arg):
    if alerts is None:
        send("Модуль оповещений недоступен (нет alerts.py).")
        return
    a = arg.strip().lower()
    if a == "off":
        alerts.enabled = False
        send("Срочные оповещения выключены до перезапуска Джарвиса. /alerts on включит снова.")
    elif a == "on":
        alerts.enabled = True
        send("Срочные оповещения включены.")
    elif a == "now":
        send("Проверяю свежие заголовки…")

        def work():
            msgs = alerts.check_once(send=True)
            if not msgs:
                send("Ничего срочного нет.")

        threading.Thread(target=work, daemon=True).start()
    else:
        state = "включены" if alerts.enabled else "выключены"
        send(f"Срочные оповещения {state}: проверка раз в {alerts.CHECK_INTERVAL_MIN} мин, "
             f"тихие часы {alerts.QUIET_HOURS[0]:02d}:00–{alerts.QUIET_HOURS[1]:02d}:00.\n"
             "/alerts now: проверить сейчас, /alerts off, /alerts on")


# ---------- голосовые сообщения ----------
_whisper = None
_whisper_lock = threading.Lock()
_whisper_used = 0.0
_whisper_watch_started = False


def _unload_whisper_later():
    """Освобождает память, если голосовые давно не присылали."""
    global _whisper
    while True:
        time.sleep(60)
        with _whisper_lock:
            if _whisper is not None and time.time() - _whisper_used > WHISPER_IDLE_SEC:
                _whisper = None
                print("[tg] модель распознавания речи выгружена из памяти")


def _fix_av():
    """faster-whisper 1.2.x зовёт av.open(..., metadata_errors=...), а новые PyAV (19.x) этот параметр не принимают:
    TypeError. Убираем только его и только при такой ошибке; другие ошибки проходят как есть."""
    try:
        import av
    except ImportError:
        return
    orig = av.open
    if getattr(orig, "_jarvis_patched", False):
        return

    def _open(*a, **k):
        try:
            return orig(*a, **k)
        except TypeError as e:
            if "metadata_errors" in k and "metadata_errors" in str(e):
                k.pop("metadata_errors")
                return orig(*a, **k)
            raise
    _open._jarvis_patched = True
    av.open = _open


def transcribe(path):
    """Текст голосового сообщения. None, если faster-whisper не установлен."""
    global _whisper, _whisper_used, _whisper_watch_started
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    _fix_av()
    with _whisper_lock:
        if _whisper is None:
            _whisper = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8", cpu_threads=4)
            if not _whisper_watch_started:
                _whisper_watch_started = True
                threading.Thread(target=_unload_whisper_later, daemon=True).start()
        segments, _info = _whisper.transcribe(path, language="ru", beam_size=1, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments).strip()
        _whisper_used = time.time()
    return text


def _download_voice(file_id):
    info = _api("getFile", file_id=file_id)
    if not info or not info.get("file_path"):
        return None
    try:
        r = requests.get(f"https://api.telegram.org/file/bot{TOKEN}/{info['file_path']}", timeout=40)
        r.raise_for_status()
    except requests.RequestException as e:
        print("[tg] скачивание голосового:", type(e).__name__)
        return None
    import tempfile
    with tempfile.NamedTemporaryFile(delete=False, suffix=".ogg") as f:
        f.write(r.content)
        return f.name


def _route_voice(text):
    """Короткие «статус» и «сводка» выполняем как команды (только чтение), остальное идёт модели."""
    words = re.findall(r"\w+", text.lower())
    if len(words) <= 3:
        joined = " ".join(words)
        if joined in ("статус", "состояние", "как дела"):
            return cmd_status("")
        if joined in ("сводка", "дайджест", "что нового", "покажи сводку"):
            return cmd_digest("")
    low = text.lower().strip()
    for prefix, handler in (("запомни", cmd_remember), ("заметка", cmd_note), ("найди файл", cmd_find),
                            ("подумай глубже", cmd_deep), ("напиши код", cmd_code), ("код", cmd_code)):
        if low.startswith(prefix):
            rest = text[len(prefix):].strip(" ,:")
            if handler is cmd_remember:
                rest = re.sub(r"^что\s+", "", rest, flags=re.I)  # «запомни, что у меня кот»
            return handler(rest)
    cmd_ask(text)


def _handle_voice(voice):
    if voice.get("duration", 0) > VOICE_MAX_SEC:
        send(f"Голосовое длиннее {VOICE_MAX_SEC} секунд, я такое не обрабатываю.")
        return
    send("Распознаю голосовое…")
    path = _download_voice(voice.get("file_id", ""))
    if not path:
        send("Не удалось скачать голосовое сообщение.")
        return
    try:
        text = transcribe(path)
    except Exception as e:
        print("[tg] распознавание:", repr(e))
        send("Не получилось распознать голосовое.")
        return
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if text is None:
        send("Для голосовых нужен пакет: pip install faster-whisper (в окружении Джарвиса).")
    elif not text:
        send("Ничего не расслышал, попробуйте ещё раз.")
    else:
        send(f"Распознано: «{text}»")
        _route_voice(text)


COMMANDS = {
    "start": cmd_help, "help": cmd_help, "status": cmd_status, "digest": cmd_digest,
    "file": cmd_file, "run": cmd_run, "cancel": cmd_cancel, "ask": cmd_ask,
    "code": cmd_code, "deep": cmd_deep, "stop": cmd_stop, "last": cmd_last,
    "remember": cmd_remember, "recall": cmd_recall, "note": cmd_note, "notes": cmd_notes,
    "find": cmd_find, "settings": cmd_settings, "set": cmd_set,
    "smart_on": cmd_smart_on, "smart_off": cmd_smart_off,
    "say": cmd_say, "say!": lambda arg: cmd_say(arg, force=True), "alerts": cmd_alerts,
}


def handle_message(msg):
    """Разбирает одно входящее сообщение. Возвращает False, если оно проигнорировано."""
    global _last_cmd, _rejected
    chat = (msg.get("chat") or {}).get("id")
    sender = (msg.get("from") or {}).get("id")
    if chat != CHAT_ID or sender != CHAT_ID:
        _rejected += 1
        if _rejected in (1, 10, 100):
            print(f"[tg] сообщение от постороннего проигнорировано (всего {_rejected})")
        return False
    text = (msg.get("text") or "").strip()
    voice = msg.get("voice")
    if not text and not voice:
        return False
    now = time.time()
    if now - _last_cmd < MIN_GAP:
        return False
    _last_cmd = now
    if voice and not text:
        threading.Thread(target=_handle_voice, args=(voice,), daemon=True).start()
        return True
    if text.startswith("/"):
        head, _, arg = text.partition(" ")
        name = head[1:].split("@", 1)[0].lower()
        handler = COMMANDS.get(name)
        if handler is None:
            send("Не знаю такой команды. /help покажет список.")
            return True
    else:
        handler, arg = cmd_ask, text
    try:
        handler(arg)
    except Exception as e:
        print("[tg] ошибка команды:", type(e).__name__)
        send("Что-то пошло не так при выполнении команды.")
    return True


# ---------- цикл приёма ----------
def _poll_loop():
    offset = None
    # пропускаем всё, что накопилось, пока Джарвис был выключен
    res = _api("getUpdates", http_timeout=15, offset=-1, timeout=0)
    if res:
        offset = res[-1]["update_id"] + 1
    fails = 0
    while not _stop.is_set():
        params = {"timeout": POLL_TIMEOUT, "allowed_updates": json.dumps(["message"])}
        if offset is not None:
            params["offset"] = offset
        res = _api("getUpdates", http_timeout=POLL_TIMEOUT + 15, **params)
        if res is None:
            fails += 1
            _stop.wait(min(60, 2 ** fails))
            continue
        fails = 0
        for upd in res:
            offset = upd["update_id"] + 1
            if "message" in upd:
                handle_message(upd["message"])


def start():
    """Запускает бота в фоне. Без токена или chat id тихо ничего не делает."""
    global _thread
    if _thread and _thread.is_alive():
        return _thread
    if not TOKEN or not CHAT_ID:
        print("[tg] управление из Telegram выключено: не заданы TG_BOT_TOKEN и TG_CHAT_ID")
        return None
    _stop.clear()

    def _boot():
        # setMyCommands раньше шёл в главном потоке и без интернета держал запуск до 40 с
        _api("setMyCommands", http_timeout=8,
             commands=json.dumps([{"command": c, "description": d} for c, d in MENU]))
        _poll_loop()

    _thread = threading.Thread(target=_boot, daemon=True, name="tg_control")
    _thread.start()
    print("[tg] управление из Telegram включено")
    if alerts is not None:
        alerts.start_loop()  # срочные оповещения (без модели), выключаются командой /alerts off
    return _thread

def stop():
    _stop.set()
