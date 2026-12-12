r"""
Рабочий режим v4: ежедневный сбор новостей и проектов + разбор моделью Qwen3 8B.

Что делает:
  1. Скачивает RSS-ленты по категориям (обычный код, без ИИ). Если по адресу
     не RSS, а обычный сайт, ищет ссылку на ленту в коде страницы.
  2. Оставляет свежие и ещё не виденные записи, фильтрует по ключевым словам.
  3. Берёт новые пулы TON из GeckoTerminal (бесплатный API без ключа).
  4. Освобождает память от умного режима Джарвиса и запускает KoboldCpp с Qwen3 8B:
     оценка важности 1-5 для каждой записи.
  5. Пишет output/digest_ГГГГ-ММ-ДД.md и (если настроено) шлёт в Telegram.
  6. Закрывает KoboldCpp целиком (вместе с дочерним процессом).

С Джарвисом не пересекается: другой порт (5002), своя папка моделей, блокировки в
procutil.py (Джарвис не грузит свою модель, пока работает рабочий режим, и наоборот).
Ничего не публикуется. Модель только генерирует текст, команды из её ответов не выполняются.

Установка:  pip install requests
Положите: koboldcpp*.exe в папку скрипта, модель Qwen3-8B (*.gguf) в models\work\
Запуск вручную:  python work_mode.py   (или голосом: «Джарвис, рабочий режим»)
Журнал при запуске по расписанию: output\work_mode.log

Telegram (по желанию), переменные среды Windows (cmd, один раз):
  setx TG_BOT_TOKEN "токен_от_BotFather"
  setx TG_CHAT_ID "ваш_числовой_id"
Потом откройте новое окно cmd. Боту нужно один раз написать /start.
Если переменных нет, Telegram просто не используется. Токен нигде не печатается.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

import requests

from procutil import (BELOW_NORMAL, INSTANCE_LOCK, MODEL_LOCK, NO_WINDOW, acquire_lock,
                      attach_to_job, available_ram_gb, kill_tree, release_lock)

# ---------- Настройки (меняйте под себя) ----------
# Категория -> {"keywords": фильтр по словам или None, "feeds": {название: адрес}}
# Адрес может быть и обычным сайтом: скрипт попробует найти RSS сам.
# Ключевое слово с "$" на конце ищется как целое слово (например "ton$").
CATEGORIES = {
    "Новости": {
        "keywords": ["toncoin", "ton$", "telegram", "bitcoin", "ethereum", "etf$",
                     "hack", "exploit", "airdrop", "depin", "launch", "listing",
                     "sec$", "токен", "биткоин", "эфир", "взлом", "аирдроп",
                     "листинг", "запуск"],
        "feeds": {
            "Cointelegraph": "https://cointelegraph.com/rss",
            "CoinDesk": "https://www.coindesk.com/arc/outboundfeeds/rss/",
            "CryptoSlate": "https://cryptoslate.com/feed/",
            "ForkLog": "https://forklog.com/feed",
            "Bits.media": "https://bits.media/",
        },
    },
    "Аналитика": {
        "keywords": None,
        "feeds": {
            "Messari": "https://messari.io/rss",
            "Glassnode Insights": "https://insights.glassnode.com/",
        },
    },
    "TON": {
        "keywords": None,
        "feeds": {  # у блога ton.org нет RSS, берём Medium-теги
            "Medium: ton": "https://medium.com/feed/tag/ton",
            "Medium: toncoin": "https://medium.com/feed/tag/toncoin",
        },
    },
    "TON-приложения": {
        "keywords": None,
        "feeds": {
            "rss.app: новые приложения TON": "https://rss.app/feeds/ySeqb8zAnBdSNt28.xml",
        },
    },
    "Новые проекты": {
        "keywords": None,
        "feeds": {
            "rss.app: новые проекты": "https://rss.app/feeds/DJ7QjzmqQLEkko6w.xml",
        },
    },
    "Airdrops": {
        "keywords": None,
        "feeds": {
            "rss.app: свежие раздачи": "https://rss.app/feeds/5dReXUxacUGp6R1T.xml",
            "AirdropAlert": "https://airdropalert.com/",
            "Airdrops.io": "https://airdrops.io/",
        },
    },
    "DePIN": {
        "keywords": None,
        "feeds": {
            "Medium: depin": "https://medium.com/feed/tag/depin",
            "DePIN Hub": "https://depinhub.io/",
        },
    },
}

# Какие категории идут в какой черновик поста
POST_GROUPS = {
    "Новости": ["Новости", "Аналитика"],
    "Проекты": ["TON", "TON-приложения", "Новые проекты", "Airdrops", "DePIN"],
}

MAX_AGE_HOURS = 30
MAX_PER_CATEGORY = 8      # максимум записей на категорию (влияет на время работы)
MIN_SCORE_IN_DIGEST = 3   # ниже этой оценки в сводку не попадает
THREADS = 10              # потоки CPU для модели (10 из 14 ядер: ПК остаётся отзывчивым)
CONTEXT = 4096
MIN_FREE_RAM_GB = 7       # Qwen3 8B Q4 занимает около 6 ГБ: меньше свободной памяти не стартуем
WAIT_JARVIS_SECONDS = 240  # сколько ждать, пока Джарвис выгрузит свою модель (порт 5001)
JARVIS_URL = "http://127.0.0.1:5001"

# Новые пулы TON (GeckoTerminal). Данные показываются как есть, без модели.
POOLS_ENABLED = True
POOLS_MIN_LIQUIDITY_USD = 5000
POOLS_MAX = 15

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
KOBOLD_EXE = ""   # пусто = искать koboldcpp*.exe рядом со скриптом
MODEL_FILE = ""   # пусто = искать Qwen3 8B в models\\work, затем в models
PORT = 5002  # отличается от порта Джарвиса (5001), чтобы не конфликтовать
URL = f"http://127.0.0.1:{PORT}"
OUT_DIR = os.path.join(BASE_DIR, "output")
SEEN_FILE = os.path.join(BASE_DIR, "seen.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; WorkMode/3.0)"}
ATOM = "{http://www.w3.org/2005/Atom}"

TG_TOKEN = os.environ.get("TG_BOT_TOKEN", "")
TG_CHAT = os.environ.get("TG_CHAT_ID", "")

# ---------- Вывод и журнал ----------
class Tee(object):
    def __init__(self, *files):
        self.files = files
    def write(self, obj):
        for f in self.files:
            try:
                f.write(obj)
            except UnicodeEncodeError:  # консоль cp1251/cp866 не знает часть символов (ñ, эмодзи)
                enc = getattr(f, "encoding", None) or "utf-8"
                f.write(obj.encode(enc, "replace").decode(enc, "replace"))
            f.flush()
    def flush(self):
        for f in self.files:
            f.flush()

# ---------- Вывод и журнал ----------
def setup_output():
    os.makedirs(OUT_DIR, exist_ok=True)
    log_path = os.path.join(OUT_DIR, "work_mode.log")
    log_file = open(log_path, "a", encoding="utf-8", buffering=1)
    
    # Проверяем: если запущено из консоли (cmd), пишем и в консоль, и в файл
    if sys.stdout is not None and sys.stdout.isatty():
        sys.stdout = Tee(sys.__stdout__, log_file)
        sys.stderr = Tee(sys.__stderr__, log_file)
    else:
        # Если запущено Джарвисом в фоне — пишем только в файл
        sys.stdout = sys.stderr = log_file
        

def find_kobold():
    if KOBOLD_EXE and os.path.isfile(KOBOLD_EXE):
        return KOBOLD_EXE
    exact = os.path.join(BASE_DIR, "koboldcpp.exe")
    if os.path.isfile(exact):
        return exact
    hits = sorted(f for f in os.listdir(BASE_DIR) if f.lower().startswith("koboldcpp") and f.lower().endswith(".exe"))
    return os.path.join(BASE_DIR, hits[0]) if hits else None


def find_model():
    if MODEL_FILE and os.path.isfile(MODEL_FILE):
        return MODEL_FILE
    # models\\work — отдельная папка: умный режим Джарвиса её не просматривает и 8B случайно не загрузит
    for folder in (os.path.join(BASE_DIR, "models", "work"), os.path.join(BASE_DIR, "models")):
        if os.path.isdir(folder):
            for f in sorted(os.listdir(folder)):
                if f.lower().endswith(".gguf") and "8b" in f.lower() and "mmproj" not in f.lower():
                    return os.path.join(folder, f)
    return None


# ---------- Сбор ----------
def strip_html(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def parse_date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_feed(content, name):
    """Разбирает RSS и Atom. Возвращает список записей или None, если не лента."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return None
    items = []
    for it in root.iter("item"):  # RSS
        items.append((it.findtext("title"), (it.findtext("link") or "").strip(),
                      it.findtext("description"), it.findtext("pubDate")))
    for it in root.iter(ATOM + "entry"):  # Atom
        link_el = it.find(ATOM + "link")
        link = link_el.get("href", "") if link_el is not None else ""
        items.append((it.findtext(ATOM + "title"), link,
                      it.findtext(ATOM + "summary") or it.findtext(ATOM + "content"),
                      it.findtext(ATOM + "published") or it.findtext(ATOM + "updated")))
    if not items and root.tag not in ("rss", ATOM + "feed",
                                      "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF"):
        return None
    out = []
    for title, link, desc, date in items:
        title = strip_html(title)
        if title and link:
            out.append({"source": name, "title": title, "link": link,
                        "desc": strip_html(desc)[:500], "date": parse_date(date)})
    return out


def discover_feed_urls(html, base):
    tags = re.findall(r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]*>', html, re.I)
    result = []
    for tag in tags:
        m = re.search(r'href=["\']([^"\']+)', tag)
        if m:
            result.append(urljoin(base, m.group(1)))
    return result


def fetch_feed(name, url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
        items = parse_feed(r.content, name)
        if items is None:  # не лента: ищем ссылку на ленту на странице
            candidates = discover_feed_urls(r.text, url)
            candidates += [urljoin(url, p) for p in ("feed/", "rss/", "feed", "rss")]
            for cand in candidates:
                try:
                    rr = requests.get(cand, headers=HEADERS, timeout=20)
                    if rr.ok:
                        items = parse_feed(rr.content, name)
                        if items is not None:
                            break
                except requests.RequestException:
                    continue
        if items is None:
            print(f"[!] {name}: RSS не найден, источник пропущен")
            return []
    except requests.RequestException as e:
        print(f"[!] {name}: не удалось загрузить ({type(e).__name__})")
        return []
    print(f"[+] {name}: {len(items)} записей")
    return items


def load_seen():
    try:
        with open(SEEN_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return set()


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen)[-8000:], f)


def kw_match(text, kws):
    for k in kws:
        if k.endswith("$"):
            pat = r"(?<!\w)" + re.escape(k[:-1]) + r"(?!\w)"
        else:
            pat = r"(?<!\w)" + re.escape(k)
        if re.search(pat, text):
            return True
    return False


def collect():
    seen = load_seen()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=MAX_AGE_HOURS)
    result = {}
    taken = set()  # одна и та же запись в двух категориях оценивается моделью только один раз
    for cat, cfg in CATEGORIES.items():
        fresh = []
        for name, url in cfg["feeds"].items():
            for it in fetch_feed(name, url):
                uid = hashlib.md5(it["link"].encode()).hexdigest()
                it["uid"], it["category"] = uid, cat
                if uid in seen or uid in taken:
                    continue
                if it["date"] and it["date"] < cutoff:
                    continue
                text = (it["title"] + " " + it["desc"]).lower()
                if cfg["keywords"] and not kw_match(text, cfg["keywords"]):
                    continue
                fresh.append(it)
                taken.add(uid)
        fresh.sort(key=lambda x: x["date"] or datetime.min.replace(tzinfo=timezone.utc),
                   reverse=True)
        result[cat] = fresh[:MAX_PER_CATEGORY]
    return result, seen


def fetch_ton_pools(seen):
    """Новые пулы TON из GeckoTerminal. Возвращает список словарей."""
    if not POOLS_ENABLED:
        return []
    try:
        r = requests.get("https://api.geckoterminal.com/api/v2/networks/ton/new_pools",
                         headers={"accept": "application/json", **HEADERS}, timeout=20)
        r.raise_for_status()
        data = r.json().get("data", [])
    except (requests.RequestException, ValueError) as e:
        print(f"[!] GeckoTerminal: не удалось загрузить ({type(e).__name__})")
        return []
    pools = []
    for p in data:
        a = p.get("attributes", {})
        addr = a.get("address") or p.get("id", "")
        uid = "pool:" + addr
        try:
            liq = float(a.get("reserve_in_usd") or 0)
        except ValueError:
            liq = 0
        if uid in seen or liq < POOLS_MIN_LIQUIDITY_USD:
            continue
        vol = (a.get("volume_usd") or {}).get("h24")
        pools.append({"uid": uid, "name": a.get("name", "?"), "liq": liq,
                      "vol": vol, "fdv": a.get("fdv_usd"),
                      "created": a.get("pool_created_at", ""), "addr": addr})
    pools.sort(key=lambda x: -x["liq"])
    print(f"[+] GeckoTerminal TON: {len(pools)} новых пулов выше порога ликвидности")
    return pools[:POOLS_MAX]


# ---------- Модель ----------
proc = None


def jarvis_model_alive():
    try:
        return requests.get(JARVIS_URL + "/api/v1/model", timeout=1).ok
    except requests.RequestException:
        return False


def prepare_memory():
    """Модели Джарвиса (4B) и рабочего режима (8B) не должны быть в памяти одновременно."""
    deadline = time.time() + WAIT_JARVIS_SECONDS
    waited = False
    while jarvis_model_alive() and time.time() < deadline:
        if not waited:
            print("Жду, пока Джарвис выгрузит свою модель...")
            waited = True
        time.sleep(5)
    if jarvis_model_alive():
        sys.exit("Модель Джарвиса не выгрузилась. Рабочий режим отменён, чтобы не забить память.")
    free = available_ram_gb()
    if free is not None and free < MIN_FREE_RAM_GB:
        sys.exit(f"Свободно {free:.1f} ГБ памяти, нужно не меньше {MIN_FREE_RAM_GB}. "
                 "Закройте тяжёлые программы (браузеры) и запустите снова.")


def start_model(model_path):
    global proc
    exe = find_kobold()
    cmd = [exe, "--model", model_path, "--port", str(PORT), "--host", "127.0.0.1",
           "--quiet", "--contextsize", str(CONTEXT)]
    if THREADS:
        cmd += ["--threads", str(THREADS)]
    proc = subprocess.Popen(cmd, cwd=BASE_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=NO_WINDOW | BELOW_NORMAL)
    attach_to_job(proc.pid)  # если скрипт убит или закрыт, Windows сама завершит и модель
    for _ in range(300):  # до 5 минут на загрузку с HDD
        if proc.poll() is not None:
            break
        try:
            if requests.get(URL + "/api/v1/model", timeout=1).ok:
                return
        except requests.RequestException:
            pass
        time.sleep(1)
    stop_model()
    sys.exit("Модель не запустилась.")


def stop_model():
    global proc
    kill_tree(proc)  # убивает всё дерево процессов koboldcpp, иначе 6 ГБ остаются в памяти
    proc = None


def ask(system, user, max_tokens=120):
    """Запрос к модели в формате ChatML. Пустой блок think отключает рассуждения Qwen3:
    ответ приходит быстрее и не обрезается на середине размышлений."""
    prompt = (f"<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n"
              "<|im_start|>assistant\n<think>\n\n</think>\n\n")
    try:
        r = requests.post(URL + "/api/v1/generate", json={
            "prompt": prompt, "max_context_length": CONTEXT, "max_length": max_tokens,
            "temperature": 0.3, "top_p": 0.8, "top_k": 20, "rep_pen": 1.05,
            "stop_sequence": ["<|im_end|>", "<|im_start|>"],
        }, timeout=600)
        text = r.json()["results"][0]["text"]
    except (requests.RequestException, KeyError, IndexError, ValueError):
        return ""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


RATE_SYSTEM = ("Ты аналитик крипто-новостей. Оцени важность записи для "
               "инвестора и автора крипто-канала. Если это похоже на скам "
               "(просит seed-фразу, обещает гарантированный доход, подозрительная "
               "раздача), ставь 1 и пиши 'риск скама'. Ответ строго в двух строках:\n"
               "ОЦЕНКА: число от 1 до 5 (5 = очень важно, 1 = шум, реклама или скам)\n"
               "ПОЧЕМУ: одно короткое предложение по-русски.")

POST_SYSTEM = ("Ты автор крипто-канала. Напиши короткий черновик поста по-русски "
               "(до 700 знаков) по списку записей. Только факты из заголовков, "
               "ничего не выдумывай, без призывов покупать или участвовать, "
               "без цен и прогнозов.")


def rate(item):
    user = (f"Категория: {item['category']}\nИсточник: {item['source']}\n"
            f"Заголовок: {item['title']}\nОписание: {item['desc']}")
    for tokens in (120, 220):  # если формат ответа не распознан, один повтор с большим лимитом
        out = ask(RATE_SYSTEM, user, max_tokens=tokens)
        m = re.search(r"ОЦЕНКА\D*([1-5])", out)
        if m:
            break
    why = re.search(r"ПОЧЕМУ:\s*(.+)", out)
    item["score"] = int(m.group(1)) if m else 0  # 0 = модель так и не дала оценку
    item["why"] = why.group(1).strip() if why else "(модель не дала пояснения)"


# ---------- Результат ----------
def money(v):
    try:
        return f"${float(v):,.0f}"
    except (TypeError, ValueError):
        return "н/д"


def write_digest(by_cat, pools):
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"digest_{datetime.now():%Y-%m-%d}.md")
    total = sum(len(v) for v in by_cat.values())
    unrated = sum(1 for v in by_cat.values() for i in v if i["score"] == 0)
    lines = [f"# Сводка {datetime.now():%Y-%m-%d}", "",
             f"Проанализировано записей: {total}" + (f" (без оценки: {unrated})" if unrated else ""), "",
             "> Оценки поставила локальная модель (Qwen3 8B). Это подсказка, а не совет. "
             "Важное проверяйте по первоисточнику. Раздачи и новые токены "
             "часто оказываются скамом: никогда не вводите seed-фразу.", ""]

    for cat, items in by_cat.items():
        good = sorted((i for i in items if i["score"] >= MIN_SCORE_IN_DIGEST),
                      key=lambda x: -x["score"])
        lines += [f"## {cat}", ""]
        if not good:
            lines += ["Ничего важного.", ""]
        for i in good:
            lines += [f"**[{i['score']}/5] {i['title']}** ({i['source']})",
                      i["why"], i["link"], ""]

    if pools:
        lines += ["## Новые пулы TON (данные GeckoTerminal, без оценки модели)", "",
                  "Новые токены чаще всего рискованны или мошеннические. "
                  "Это не рекомендация.", "",
                  "| Пара | Ликвидность | Объём 24ч | FDV | Создан |",
                  "|---|---|---|---|---|"]
        for p in pools:
            lines.append(f"| {p['name']} | {money(p['liq'])} | {money(p['vol'])} | "
                         f"{money(p['fdv'])} | {p['created'][:16]} |")
        lines.append("")

    lines += ["---", "## Черновики постов (проверьте перед публикацией)", ""]
    for title, cats in POST_GROUPS.items():
        good = sorted((i for c in cats for i in by_cat.get(c, [])
                       if i["score"] >= MIN_SCORE_IN_DIGEST),
                      key=lambda x: -x["score"])[:6]
        if not good:
            continue
        top = "\n".join(f"- {i['title']}" for i in good)
        post = ask(POST_SYSTEM, f"Тема: {title}\nЗаписи:\n" + top, max_tokens=350)
        lines += [f"### {title}", "", post or "(модель не ответила)", ""]

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def _tg_error(r):
    try:
        return r.json().get("description", "")
    except ValueError:
        return ""


def send_telegram_text(text):
    """Короткая сводка сообщением: .md-файл в Telegram на телефоне не открывается как текст."""
    if not (TG_TOKEN and TG_CHAT):
        return
    try:
        r = requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                          data={"chat_id": TG_CHAT, "text": text[:3900],
                                "disable_web_page_preview": "true"}, timeout=30)
        print("[+] Telegram: сообщение отправлено" if r.ok
              else f"[!] Telegram: ошибка {r.status_code} {_tg_error(r)}")
    except requests.RequestException as e:
        print(f"[!] Telegram: не удалось отправить сообщение ({type(e).__name__})")


def send_telegram(path, caption):
    """Отправляет файл сводки в ваш чат с ботом. Токен нигде не печатается."""
    if not (TG_TOKEN and TG_CHAT):
        return
    try:
        with open(path, "rb") as f:
            r = requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendDocument",
                              data={"chat_id": TG_CHAT, "caption": caption[:900]},
                              files={"document": (os.path.basename(path), f)},
                              timeout=60)
        print("[+] Telegram: файл отправлен" if r.ok
              else f"[!] Telegram: ошибка {r.status_code} {_tg_error(r)}")
    except (requests.RequestException, OSError) as e:
        print(f"[!] Telegram: не удалось отправить файл ({type(e).__name__})")


def main():
    setup_output()
    t0 = time.time()
    print(f"\n=== Запуск {datetime.now():%Y-%m-%d %H:%M} ===")

    exe, model = find_kobold(), find_model()
    if not exe or not model:
        sys.exit("Не найден koboldcpp*.exe или файл модели Qwen3-8B (*.gguf) в models\\work.")
    if not acquire_lock(INSTANCE_LOCK):
        sys.exit("Рабочий режим уже запущен.")
        
    try:
        by_cat, seen = collect()
        pools = fetch_ton_pools(seen)
        items = [i for v in by_cat.values() for i in v]
        
        if not items and not pools:
            print("Новых подходящих записей нет.")
            return
            
        if items:
            acquire_lock(MODEL_LOCK)  # Джарвис выгрузит умный режим и не загрузит его, пока мы работаем
            try:
                prepare_memory()
                print(f"К анализу: {len(items)} записей. Запускаю модель...")
                start_model(model)
                try:
                    for n, it in enumerate(items, 1):
                        rate(it)
                        print(f"  {n}/{len(items)}  [{it['score']}] {it['category']}: {it['title'][:60]}")
                        seen.add(it["uid"])
                    path = write_digest(by_cat, pools)
                finally:
                    stop_model()
            finally:
                release_lock(MODEL_LOCK)
        else:
            print("Новых записей нет, только пулы TON: модель не нужна.")
            path = write_digest(by_cat, pools)
            
        for p in pools:
            seen.add(p["uid"])
        save_seen(seen)
        minutes = (time.time() - t0) / 60
        print(f"Готово за {minutes:.1f} мин: {path}")

        top = sorted((i for i in items if i["score"] >= MIN_SCORE_IN_DIGEST), key=lambda x: -x["score"])[:5]
        text = (f"Сводка {datetime.now():%Y-%m-%d}: записей {len(items)}, пулов {len(pools)}, "
                f"время {minutes:.0f} мин\n\n"
                + ("\n\n".join(f"[{i['score']}/5] {i['title']}\n{i['link']}" for i in top)
                   if top else "Важного нет."))
                   
        send_telegram_text(text)
        send_telegram(path, f"Сводка {datetime.now():%Y-%m-%d}")
        
    except Exception as e:
        print(f"[!] Критическая ошибка во время работы: {e}")
        sys.exit(1)  # Завершаем с кодом ошибки, чтобы Джарвис понял
    finally:
        # Эти две строки теперь гарантированно удалят блокировки при любом исходе
        release_lock(MODEL_LOCK)
        release_lock(INSTANCE_LOCK)


if __name__ == "__main__":
    main()
