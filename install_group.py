"""Установка группы навыков в Jarvis Local Shell.
  python install_group.py system --target C:\\jarvis            показать, что будет скопировано
  python install_group.py system --target C:\\jarvis --apply    скопировать (без перезаписи существующих файлов)
  ... --apply --pip                                              ещё и pip install -r requirements.txt (в активном venv)
  ... --apply --force                                            перезаписать существующие файлы
С --apply установщик также добавляет навыки группы в skills_enabled.json (копия .bak) и известные
пересечения команд в tests\\known_overlaps.txt. Запускайте в активированном venv Jarvis.
Потом: cd <папка Jarvis> ; python skills_manifest.py --lock ; python tests\\test_phrases.py"""
import argparse
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CORE_ENABLED = ["selftest", "status_cmd", "followup_cmd", "ctx_cmd", "more_cmd", "memory_review", "@macros", "scenario_cmd"]


def update_enabled(target, g, apply):
    """Добавляет навыки группы в skills_enabled.json (first/last) без дублей."""
    path = os.path.join(target, "skills_enabled.json")
    en = g.get("enable") or {}
    if not os.path.exists(path):
        # файла нет (чистая копия ядра): создаём со списком навыков-ядра, как в examples\\skills_enabled.example.json
        print("skills_enabled.json не найден: " + ("создаю" if apply else "будет создан") + " со стандартным списком ядра")
        data = {"first": list(CORE_ENABLED), "last": [], "ignore": ["hwctl", "security"], "verify": "warn"}
        created = True
    else:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        created = False
    present = set(data.get("first", [])) | set(data.get("last", [])) | set(data.get("ignore", []))
    present |= {x.lstrip("@") for x in present}
    changed = False
    for key in ("first", "last"):
        for name in en.get(key, []):
            if name in present:
                continue
            print(f"skills_enabled.json: +{name} ({key})")
            data.setdefault(key, []).append(name)
            present.add(name)
            changed = True
    if (changed or created) and apply:
        if not created:
            shutil.copy2(path, path + ".bak")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")


def update_overlaps(target, g, apply):
    """Дописывает известные пересечения группы в tests/known_overlaps.txt."""
    lines = g.get("overlaps") or []
    if not lines:
        return
    path = os.path.join(target, "tests", "known_overlaps.txt")
    old = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = f.read().splitlines()
    have = set(old)
    new = [ln for ln in lines if ln not in have]
    for ln in new:
        print("known_overlaps.txt: +" + ln)
    if new and apply:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not old:
            old = ["# известные пересечения: фраза => владелец | перехватчик (создано --accept)"]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(old + new) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("group")
    ap.add_argument("--target", required=True, help="папка Jarvis Local Shell (где main.py)")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--pip", action="store_true")
    a = ap.parse_args()
    gdir = os.path.join(HERE, a.group)
    meta = os.path.join(gdir, "group.json")
    if not os.path.exists(meta):
        print("Нет такой группы:", a.group)
        return 2
    if not os.path.exists(os.path.join(a.target, "main.py")) or not os.path.isdir(os.path.join(a.target, "skills")):
        print("В --target не видно Jarvis (нужны main.py и папка skills):", a.target)
        return 2
    with open(meta, encoding="utf-8") as f:
        g = json.load(f)
    todo = []
    for root, _dirs, files in os.walk(gdir):
        for fn in files:
            if fn in ("group.json", "README.md", "requirements.txt"):
                continue
            src = os.path.join(root, fn)
            rel = os.path.relpath(src, gdir)
            todo.append((src, os.path.join(a.target, rel)))
    for src, dst in todo:
        exists = os.path.exists(dst)
        print(("ПЕРЕЗАПИСЬ " if exists and a.force else "ЕСТЬ, пропуск " if exists else "новый ") + os.path.relpath(dst, a.target))
        if a.apply and (not exists or a.force):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    update_enabled(a.target, g, a.apply)
    update_overlaps(a.target, g, a.apply)
    if g.get("pip"):
        print("pip:", ", ".join(g["pip"]))
        if a.apply and a.pip and sys.prefix == sys.base_prefix:
            print("ВНИМАНИЕ: venv не активирован, пакеты пойдут в глобальный Python")
        if a.apply and a.pip:
            subprocess.call([sys.executable, "-m", "pip", "install", "-r", os.path.join(gdir, "requirements.txt")])
    print("\nГотово. Дальше: cd " + a.target + " && python skills_manifest.py --lock && python tests\\test_phrases.py" if a.apply else "\n(пробный прогон: добавьте --apply)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
