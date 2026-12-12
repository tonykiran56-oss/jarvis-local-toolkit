"""Анализ экрана лёгкой локальной Vision-моделью (по умолчанию выключен: vlm.json).
  «опиши экран» / «что ты видишь на экране» / «что у меня открыто»   -> одна фраза о том, что на экране
  «включи анализ экрана» / «выключи анализ экрана» / «анализ экрана статус»
Снимок только в памяти, окна паролей и банков не анализируются, ответ модели только озвучивается."""
try:
    from skill_registry import background
except Exception:
    import threading

    def background(f):
        def w(*a, **k):
            threading.Thread(target=f, args=a, kwargs=k, daemon=True).start()
        return w

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

import vlm as V


def _title():
    try:
        import events
        return events.foreground_title()
    except Exception:
        return ""


@background
def act_describe_screen(cmd=""):
    text, why = V.describe_screen(_title())
    say_text("Сэр, " + (text or why) if text else "Сэр. " + why)


def act_vlm_on(cmd=""):
    V.set_enabled(True)
    say_text("Анализ экрана включён. Модель загрузится при первом запросе.")


def act_vlm_off(cmd=""):
    V.set_enabled(False)
    V.vlm.stop()
    say_text("Анализ экрана выключен.")


def act_vlm_status(cmd=""):
    cfg = V.config()
    state = "включён" if cfg["enabled"] else "выключен"
    loaded = "сейчас работает" if V.vlm.running() else "готова"
    per = "периодический режим включён" if cfg["periodic"] else "только по команде"
    say_text(f"Сэр. Анализ экрана {state}, модель {loaded}, {per}.")


TITLES = {act_describe_screen: "описание экрана", act_vlm_on: "включение анализа экрана",
          act_vlm_off: "выключение анализа экрана", act_vlm_status: "статус анализа экрана"}
COMMANDS = [
    (("анализ", "экран", "статус"), act_vlm_status),
    (("включ", "анализ", "экран"), act_vlm_on),
    (("выключ", "анализ", "экран"), act_vlm_off),
    (("отключ", "анализ", "экран"), act_vlm_off),
    (["опиши экран", "что ты видишь", "что у меня открыто", "опиши окно"], act_describe_screen),
]
