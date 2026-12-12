"""Режим кода (Qwen3 8B) и «подумай глубже».
Модель только пишет текст: код сохраняется в output\\think_*.md и уходит в Telegram. Джарвис его не запускает."""
import re
import threading

from jarvis_audio import say_text
from smart_mode import smart

# «подумай (ещё) глубже / хорошенько / над этим ...»: вопрос может стоять и до, и после
_TRIGGER = re.compile(r"подума\w*(?:\s+(?:глубж\w*|глубоко|лучше|хорошенько|тщательно|ещё|еще|над\s+этим|как следует))*")


def _extract_question(cmd: str) -> str:
    cmd = " ".join(str(cmd).split())
    m = _TRIGGER.search(cmd)
    if not m:
        return re.sub(r"\bглубж\w*\b", " ", cmd).strip(" ,.:")
    return " ".join((cmd[:m.start()] + " " + cmd[m.end():]).split()).strip(" ,.:")


def act_code_on(cmd: str = ""):
    smart.enabled = True
    smart.set_profile("code")
    if smart.ready():
        say_text("Режим кода включён, сэр.")
        return
    say_text("Включаю режим кода. Большая модель грузится дольше, подождите.")

    def warmup():
        if smart.start():
            say_text("Режим кода готов, сэр.")
        else:
            say_text(smart.error or "Режим кода не запустился.")

    threading.Thread(target=warmup, daemon=True).start()


def act_code_off(cmd: str = ""):
    smart.set_profile("chat")
    if smart.is_running() and smart.proc_profile == "code":
        threading.Thread(target=smart.stop, daemon=True).start()  # выгрузка не должна задерживать микрофон
        smart.enabled = True
    say_text("Режим кода выключен, сэр. Остаётся обычный умный режим.")


def act_deep(cmd: str = ""):
    """«Подумай глубже [вопрос]». Без вопроса: повторяет последний, но с рассуждением на 8B."""
    from commands import ask_smart  # позже, чтобы не было круговой загрузки модулей
    question = _extract_question(cmd) or smart.last_question
    if not question:
        say_text("Сэр, о чём подумать? Скажите: подумай глубже, и сам вопрос.")
        return
    smart.enabled = True
    ask_smart(question, deep=True)
