"""Ускорение локальной модели на видеокарте (RX 550 через llama-server с Vulkan).
«включи ускорение», «выключи ускорение», «ускорение статус». Настройки: gpu.json рядом с commands.py.
Если llama-server не запускается или не хватает видеопамяти, Джарвис сам откатывается на KoboldCpp (процессор)."""
from skill_registry import background
import smart_mode

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)


@background
def act_gpu_on():
    if smart_mode.set_gpu_enabled(True):
        smart_mode.smart.local_unload()          # следующий ответ загрузит модель уже на видеокарте
        say_text("Ускорение на видеокарте включено, сэр. Модель загрузится при следующем вопросе.")
    else:
        say_text("Сэр, не удалось записать настройки ускорения.")


@background
def act_gpu_off():
    if smart_mode.set_gpu_enabled(False):
        smart_mode.smart.local_unload()
        say_text("Ускорение выключено, сэр. Считаю на процессоре.")
    else:
        say_text("Сэр, не удалось записать настройки ускорения.")


def act_gpu_status():
    say_text(smart_mode.smart.gpu_status())


COMMANDS = [
    (("ускорени", "включ"), act_gpu_on),
    (("ускорени", "выключ"), act_gpu_off),
    (("ускорени", "отключ"), act_gpu_off),
    (("ускорени", "статус"), act_gpu_status),
    (("ускорени", "состояни"), act_gpu_status),
]
TITLES = {act_gpu_on: "ускорение включено", act_gpu_off: "ускорение выключено", act_gpu_status: "статус ускорения"}
