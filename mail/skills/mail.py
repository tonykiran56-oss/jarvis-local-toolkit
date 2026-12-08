"""Gmail, только чтение: сколько новых писем, от кого, темы. По IMAP, без отправки и без удаления.

Безопасность:
- вход только по паролю приложения Google (хранится в secrets_store, не в коде и не в settings.json);
- ящик открывается readonly, письма не помечаются прочитанными (BODY.PEEK), загружаются ТОЛЬКО заголовки
  FROM/SUBJECT/DATE; тела писем, вложения и ссылки Джарвис не читает;
- текст отправителей и тем — чужие данные: он только зачитывается и НИКОГДА не передаётся модели как инструкция;
- адреса VIP проверяются регулярным выражением, в поисковый запрос попадает только оно.
"""
import email
import email.policy
import imaplib
import re
import threading
import time
from email.utils import parseaddr

try:
    from netutil import online
except Exception:
    def online(*a, **k):
        return True
try:
    from skill_registry import background
except Exception:
    def background(f):
        def w(*a, **k):
            threading.Thread(target=f, args=a, kwargs=k, daemon=True).start()
        return w
try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

HOST, PORT, TIMEOUT = "imap.gmail.com", 993, 12
CACHE_SEC = 60
MAX_LIST = 5
VOICE_SUBJECTS = 3
QUERY = {
    "important": "is:unread is:important in:inbox",
    "primary": "is:unread category:primary in:inbox",
    "all": "is:unread in:inbox",
}
LABEL = {"important": "Новых важных писем", "primary": "Новых основных писем", "all": "Новых писем"}
VIP_OK = re.compile(r"^[\w.+\-]+@[\w.\-]+\.\w{2,}$")
_CTRL = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e]")


class MailError(Exception):
    def __init__(self, kind, detail=""):
        super().__init__(kind)
        self.kind, self.detail = kind, detail


MESSAGES = {
    "config": "Почта не настроена: откройте настройки, вкладка «Подключения».",
    "auth": "Не удалось войти в почту. Проверьте адрес и пароль приложения в настройках.",
    "net": "Нет связи с почтой, сэр. Похоже, нет интернета.",
    "proto": "Почтовый сервер ответил неожиданно.",
}


# ---------------- настройки ----------------
def _cfg():
    try:
        import settings
        mode = settings.get("mail_filter")
        subj = settings.get("mail_subjects")
        vip_raw = settings.get("mail_vip")
    except Exception:
        mode, subj, vip_raw = "important", True, ""
    vip = [v for v in re.split(r"[,\s;]+", vip_raw or "") if VIP_OK.match(v)]
    return (mode if mode in QUERY else "important"), bool(subj), vip[:20]


def _creds():
    import secrets_store
    addr, pw = secrets_store.get("MAIL_ADDRESS"), secrets_store.get("MAIL_APP_PASSWORD").replace(" ", "")
    if not addr or not pw:
        raise MailError("config")
    return addr, pw


def _connect():
    return imaplib.IMAP4_SSL(HOST, PORT, timeout=TIMEOUT)


# ---------------- IMAP ----------------
def _clean(s, n=70):
    s = _CTRL.sub(" ", s or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _search(imap, raw):
    typ, data = imap.uid("SEARCH", "X-GM-RAW", '"' + raw + '"')
    if typ != "OK":
        raise MailError("proto")
    return [int(x) for x in (data[0] or b"").split()]


def _parse_headers(blob):
    msg = email.message_from_bytes(blob, policy=email.policy.default)   # раскодирует и =?utf-8?..?=, и сырой UTF-8
    name, addr = parseaddr(str(msg.get("From", "")))
    sender = _clean(name or addr.split("@")[0] or "неизвестный", 40)
    return {"sender": sender, "addr": addr.lower(), "subject": _clean(str(msg.get("Subject", "")) or "без темы"),
            "date": _clean(str(msg.get("Date", "")), 40)}


def fetch_unread(mode=None, vip=None, factory=None):
    """-> (total, [{sender, addr, subject, date, vip}]) новейшие первыми. Только чтение."""
    cmode, _, cvip = _cfg()
    mode, vip = mode or cmode, cvip if vip is None else vip
    addr, pw = _creds()
    try:
        imap = (factory or _connect)()
    except OSError as e:
        raise MailError("net", repr(e))
    try:
        try:
            imap.login(addr, pw)
        except imaplib.IMAP4.error as e:
            raise MailError("auth", str(e))
        typ, _ = imap.select("INBOX", readonly=True)
        if typ != "OK":
            raise MailError("proto")
        uids = set(_search(imap, QUERY[mode]))
        if vip:
            uids |= set(_search(imap, "is:unread in:inbox (" + " OR ".join("from:" + v for v in vip) + ")"))
        ordered = sorted(uids, reverse=True)
        items = []
        for uid in ordered[:MAX_LIST]:
            typ, data = imap.uid("FETCH", str(uid), "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            if typ != "OK" or not data or not isinstance(data[0], tuple):
                continue
            h = _parse_headers(data[0][1])
            h["vip"] = h["addr"] in [v.lower() for v in vip]
            items.append(h)
        return len(ordered), items
    except (OSError, imaplib.IMAP4.abort) as e:
        raise MailError("net", repr(e))
    finally:
        try:
            imap.logout()
        except Exception:
            pass


_cache = None
_lock = threading.Lock()


def unread(force=False):
    """С кэшем на минуту: повторные команды не ходят в сеть."""
    global _cache
    key = _cfg()
    with _lock:
        if not force and _cache and _cache[1] == key and time.time() - _cache[0] < CACHE_SEC:
            return _cache[2]
        if not online():                       # нет интернета: сразу отказ, без ожидания таймаутов
            raise MailError("net", "нет интернета")
        res = fetch_unread()
        _cache = (time.time(), key, res)
        return res


def test_connection(factory=None):
    """Для кнопки в настройках: (ok, сообщение). Показывает число непрочитанных во входящих."""
    try:
        total, _ = fetch_unread(mode="all", vip=[], factory=factory)
        return True, f"Вход выполнен. Непрочитанных во входящих: {total}."
    except MailError as e:
        return False, MESSAGES.get(e.kind, "Ошибка почты.")


# ---------------- тексты ----------------
def _senders(items, limit=4):
    seen = []
    for it in items:
        if it["sender"] not in seen:
            seen.append(it["sender"])
    return seen[:limit]


def text_count(total, items, mode):
    if total == 0:
        return {"important": "Новых важных писем нет.", "primary": "Новых основных писем нет.",
                "all": "Новых писем нет."}[mode]
    s = f"{LABEL[mode]}: {total}."
    names = _senders(items)
    if names:
        more = total - len(items)
        s += " От: " + ", ".join(names) + (f" и ещё {more}." if more > 0 else ".")
    return s


def text_senders(total, items, mode):
    if total == 0:
        return text_count(0, [], mode)
    names = _senders(items)
    more = total - len(items)
    return "Пишут: " + ", ".join(names) + (f" и ещё {more}." if more > 0 else ".")


def text_subjects(total, items, mode):
    if total == 0:
        return text_count(0, [], mode)
    parts = [f"{it['sender']}: {it['subject']}" for it in items[:VOICE_SUBJECTS]]
    more = total - len(parts)
    return "Темы: " + "; ".join(parts) + (f". Ещё {more}." if more > 0 else ".")


def summary_text():
    """Подробный текст для Telegram и проактивных уведомлений (с датами)."""
    mode, _, _ = _cfg()
    total, items = unread()
    if total == 0:
        return text_count(0, [], mode)
    lines = [f"{LABEL[mode]}: {total}"]
    for it in items:
        lines.append(f"• {it['sender']} — {it['subject']}" + (f" ({it['date']})" if it["date"] else ""))
    if total > len(items):
        lines.append(f"…и ещё {total - len(items)}")
    return "\n".join(lines)


# ---------------- действия ----------------
def _run(builder):
    mode, subjects_ok, _ = _cfg()
    try:
        total, items = unread()
    except MailError as e:
        print("[почта]", e.kind, e.detail)
        say_text(MESSAGES.get(e.kind, "Ошибка почты."))
        return
    if builder is text_subjects and not subjects_ok and total:
        say_text(text_senders(total, items, mode) + " Чтение тем отключено в настройках.")
        return
    say_text(builder(total, items, mode))


@background
def act_mail_count():
    _run(text_count)


@background
def act_mail_senders():
    _run(text_senders)


@background
def act_mail_subjects():
    _run(text_subjects)


TITLES = {act_mail_count: "проверка почты", act_mail_senders: "отправители писем", act_mail_subjects: "темы писем"}

# ставить В НАЧАЛО списка
COMMANDS = [
    (("тем", "письм"), act_mail_subjects),
    (("тем", "писем"), act_mail_subjects),
    (("письм", "чем"), act_mail_subjects),
    (("писем", "чем"), act_mail_subjects),
    (("от", "кого", "письм"), act_mail_senders),
    (("кто", "пишет"), act_mail_senders),
    (("нов", "письм"), act_mail_count),
    (("нов", "писем"), act_mail_count),
    (("сколько", "письм"), act_mail_count),
    (("сколько", "писем"), act_mail_count),
    (("важн", "письм"), act_mail_count),
    (("важн", "писем"), act_mail_count),
    (("есть", "письм"), act_mail_count),
    (("проверь", "почт"), act_mail_count),
    (("что", "почт"), act_mail_count),
]
