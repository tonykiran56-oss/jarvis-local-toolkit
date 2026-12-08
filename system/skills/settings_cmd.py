"""Голосовая команда «открой настройки»: окно настроек запускается отдельным процессом."""
import os
import subprocess
import sys

from jarvis_audio import say_text

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def act_open_settings():
    exe = sys.executable
    if exe.lower().endswith("python.exe") and os.path.exists(exe[:-len("python.exe")] + "pythonw.exe"):
        exe = exe[:-len("python.exe")] + "pythonw.exe"  # без чёрного окна консоли
    try:
        subprocess.Popen([exe, os.path.join(BASE_DIR, "settings_window.py")], cwd=BASE_DIR)
        say_text("Открываю настройки, сэр.")
    except OSError as e:
        print("[!] Не удалось открыть настройки:", type(e).__name__)
        say_text("Не получилось открыть настройки.")
