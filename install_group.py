"""Установка группы навыков в Jarvis Local Shell.
  python install_group.py system --target C:\\jarvis            показать, что будет скопировано
  python install_group.py system --target C:\\jarvis --apply    скопировать (без перезаписи существующих файлов)
  ... --apply --pip                                              ещё и pip install -r requirements.txt (в активном venv)
  ... --apply --force                                            перезаписать существующие файлы
Потом: в папке Jarvis выполните  python skills_manifest.py --lock  и перезапустите Jarvis."""
import argparse
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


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
    if g.get("pip"):
        print("pip:", ", ".join(g["pip"]))
        if a.apply and a.pip:
            subprocess.call([sys.executable, "-m", "pip", "install", "-r", os.path.join(gdir, "requirements.txt")])
    print("\nГотово. Дальше: cd " + a.target + " && python skills_manifest.py --lock" if a.apply else "\n(пробный прогон: добавьте --apply)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
