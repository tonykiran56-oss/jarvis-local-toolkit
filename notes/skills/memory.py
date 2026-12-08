import re

from jarvis_audio import say_text
import memory_db  # add_fact сам вносит запись и в смысловой индекс (memory_vec), отдельно вызывать не нужно

_QUESTION_WORDS = re.compile(r"\b(что|ты|помнишь|помни|вспомни|мне|напомни|расскажи|пожалуйста)\b")


def act_remember(cmd: str):
    fact = cmd.replace("запомни", "").strip()
    if fact:
        say_text(memory_db.add_fact(fact))
    else:
        say_text("Сэр, что именно запомнить?")


def act_recall(cmd: str = ""):
    """«Что ты помнишь» — последние факты. «Что ты помнишь про кота» — поиск по смыслу."""
    query = " ".join(_QUESTION_WORDS.sub(" ", str(cmd).lower()).split())
    if hasattr(memory_db, "recall_text"):
        say_text("Сэр, " + memory_db.recall_text(query))
        return
    facts = memory_db.get_facts()
    say_text(("Сэр, вот что я помню: " + ". ".join(facts)) if facts else "Сэр, моя память пока пуста.")


def act_note(cmd: str):
    text = cmd.replace("заметка", "").replace("запиши", "").strip()
    if text:
        say_text(memory_db.add_note(text))
    else:
        say_text("Сэр, что записать в заметки?")


def act_read_notes():
    notes = memory_db.get_notes()
    if notes:
        say_text("Сэр, ваши заметки: " + ". ".join(notes))
    else:
        say_text("Сэр, заметок пока нет.")
