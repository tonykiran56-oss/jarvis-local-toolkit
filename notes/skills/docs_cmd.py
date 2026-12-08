"""Справка по самому Джарвису: «как у меня сделан звук», «где у меня лежат модели».
Ищет в индексе документации (index_docs.py) и зачитывает самый подходящий фрагмент.
Найденный текст только читается вслух, как справка: он не выполняется и не передаётся модели."""
from skill_registry import background
import re
import threading

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

PREFIX = re.compile(r"^(джарвис[,\s]+)?(как у меня|где у меня|что у меня|по документации|в документации|справка)\s*", re.I)


@background
def act_docs_help(text=""):
    q = PREFIX.sub("", (text or "").strip()).strip() or (text or "").strip()
    try:
        import index_docs
        found = index_docs.search(q, k=2)
    except Exception as e:
        print("[справка] индекс недоступен:", repr(e))
        say_text("Сэр, индекс документации недоступен. Запустите index_docs build.")
        return
    if not found:
        say_text("В документации ничего подходящего не нашёл, сэр.")
        return
    for f in found:
        print(f"[справка] {f['source']} ({f['score']:.2f}): {f['text']}")
    say_text(found[0]["text"][:350])
    print("[справка] источник:", found[0]["source"])


COMMANDS = [
    (["как у меня", "где у меня", "что у меня в документации", "по документации", "в документации", "справка по"],
     act_docs_help),
]
TITLES = {act_docs_help: "справка по документации"}
