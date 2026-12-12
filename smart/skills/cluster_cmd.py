"""Голосовое управление режимом «кластер»: статус, включить, выключить, выгрузить модель из памяти.
Сам режим настраивается в cluster.json (рядом с commands.py). «Подумай глубже» использует кластер,
если он включён и второй ПК отвечает; иначе считает локальная 8B."""
try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

import re

import smart_mode

try:
    from skill_registry import background
except Exception:
    import threading

    def background(f):
        def w(*a, **k):
            threading.Thread(target=f, args=a, kwargs=k, daemon=True).start()
        return w

_ASK_PREFIX = re.compile(r"^(джарвис[,\s]+)?(спроси кластер|вопрос кластеру|кластер вопрос)[,:\s]*", re.I)


@background
def act_cluster_status():
    say_text(smart_mode.cluster_status())


@background
def act_cluster_on():
    if not smart_mode.set_cluster_enabled(True):
        say_text("Сэр, не удалось записать настройки кластера.")
        return
    cfg, why = smart_mode.cluster_config()
    say_text("Режим кластер включён." if cfg else f"Режим кластер включён, но пока недоступен: {why}.")


@background
def act_cluster_off():
    smart_mode.smart.cluster_unload()
    say_text("Режим кластер выключен." if smart_mode.set_cluster_enabled(False)
             else "Сэр, не удалось записать настройки кластера.")


@background
def act_cluster_unload():
    smart_mode.smart.cluster_unload()
    say_text("Модель кластера выгружена из памяти.")


@background
def act_cluster_ask(text=""):
    """Вопрос ТОЛЬКО кластеру (большая модель на двух ПК), без отката на локальную 8B. Ответ долгий: минуты."""
    q = _ASK_PREFIX.sub("", (text or "").strip()).strip()
    if len(q) < 3:
        say_text("Какой вопрос задать кластеру, сэр?")
        return
    say_text("Передаю вопрос кластеру. Это займёт несколько минут, сэр.")
    ok, spoken = smart_mode.smart.ask(q, deep=True, cluster_only=True)
    print("[кластер] ответила модель:", smart_mode.smart.last_engine if ok else "никто")
    say_text(spoken)


COMMANDS = [
    (["спроси кластер", "вопрос кластеру", "кластер вопрос"], act_cluster_ask),
    (("кластер", "статус"), act_cluster_status),
    (("кластер", "состояни"), act_cluster_status),
    (("кластер", "выгруз"), act_cluster_unload),
    (("кластер", "выключ"), act_cluster_off),
    (("кластер", "отключ"), act_cluster_off),
    (("кластер", "включ"), act_cluster_on),
]

TITLES = {
    act_cluster_ask: "вопрос кластеру",
    act_cluster_status: "статус кластера",
    act_cluster_on: "включение кластера",
    act_cluster_off: "выключение кластера",
    act_cluster_unload: "выгрузка кластера",
}
