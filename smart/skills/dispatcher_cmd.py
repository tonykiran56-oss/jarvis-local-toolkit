"""Диспетчер: быстрая модель отвечает на болтовню, а сложное передаёт 4B/8B.
«включи диспетчер», «выключи диспетчер», «диспетчер статус». Настройки: dispatcher.json."""
from skill_registry import background
import dispatcher
import smart_mode

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)


@background
def act_disp_on():
    if dispatcher.set_enabled(True):
        say_text("Диспетчер включён, сэр. Загрузится при первом вопросе.")
    else:
        say_text("Сэр, не удалось записать настройки диспетчера.")


@background
def act_disp_off():
    if dispatcher.set_enabled(False):
        if smart_mode.smart.disp:
            smart_mode.smart.disp.stop()
        say_text("Диспетчер выключен, сэр.")
    else:
        say_text("Сэр, не удалось записать настройки диспетчера.")


def act_disp_status():
    say_text(smart_mode.smart.disp.status() if smart_mode.smart.disp else "Диспетчер недоступен, сэр.")


COMMANDS = [
    (("диспетчер", "включ"), act_disp_on),
    (("диспетчер", "выключ"), act_disp_off),
    (("диспетчер", "отключ"), act_disp_off),
    (("диспетчер", "статус"), act_disp_status),
    (("диспетчер", "состояни"), act_disp_status),
]
TITLES = {act_disp_on: "диспетчер включён", act_disp_off: "диспетчер выключен", act_disp_status: "статус диспетчера"}
