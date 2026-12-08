import subprocess
import glob
import os
import webbrowser
import sys
import winctl
from jarvis_audio import say_file, say_text
from procutil import INSTANCE_LOCK, NO_WINDOW, kill_pid_tree, lock_active, lock_pid
import threading

# ======================= ПРОГРАММЫ =======================
SPECCY_PATH = r"C:\Program Files\Speccy\Speccy64.exe"
SCRCPY_DIR = r"C:\Program Files\scrcpy-win64-v3.1"
SCRCPY_ARGS = ["--video-bit-rate", "8M", "--turn-screen-off", "--max-size", "1920"]
WPS_EXE = r"C:\Program Files\WPS Office\ksolaunch.exe"
WPS_DIRS = [r"C:\Program Files\WPS Office", r"C:\Program Files (x86)\WPS Office",
            os.path.expandvars(r"%LOCALAPPDATA%\Kingsoft\WPS Office")]
WPS_EXES = ("ksolaunch.exe", "wps.exe", "wpsoffice.exe")
CHROME_PATHS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")]
CHROME_ARGS = ["--profile-directory=Profile 2"]
TELEGRAM_PATHS = [r"E:\program files\Telegram Desktop\Telegram.exe",
                  os.path.expandvars(r"%APPDATA%\Telegram Desktop\Telegram.exe"),
                  os.path.expandvars(r"%LOCALAPPDATA%\Telegram Desktop\Telegram.exe"),
                  r"C:\Program Files\Telegram Desktop\Telegram.exe",
                  r"C:\Program Files (x86)\Telegram Desktop\Telegram.exe"]

VOLUME_STEP = 5

def _first_existing(paths):
    return next((p for p in paths if os.path.exists(p)), None)

def _hidden():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)

# ======================= ОКНА И ЗВУК =======================
def act_minimize_all():
    winctl.show_desktop()
    say_file("ack_gotovo", "Готово, сэр.")

def act_minimize():
    winctl.minimize_current()
    say_file("ack_gotovo", "Готово, сэр.")

def act_volume_up():
    level = winctl.change_volume(+VOLUME_STEP)
    say_file("ack_gotovo", "Готово, сэр.")

def act_volume_down():
    level = winctl.change_volume(-VOLUME_STEP)
    say_file("ack_gotovo", "Готово, сэр.")

def act_sound_on():
    winctl.set_mute(False)
    say_file("ack_gotovo", "Готово, сэр.")

def act_sound_off():
    say_file("ack_gotovo", "Готово, сэр.")
    winctl.set_mute(True)

# ======================= ПРОГРАММЫ =======================
def act_telegram():
    path = _first_existing(TELEGRAM_PATHS)
    try:
        if path:
            os.startfile(path)
        else:
            os.startfile("tg://")
    except OSError as e:
        print("Не удалось запустить Telegram:", e)

def act_temperature():
    if os.path.exists(SPECCY_PATH):
        os.startfile(SPECCY_PATH)
    else:
        print("Speccy не найден:", SPECCY_PATH)

def act_taskmgr():
    #say_text("Открываю диспетчер задач.")
    say_file("Открываю диспетчер задач", "Открываю диспетчер задач.")
    os.startfile("taskmgr")

def act_devmgmt():
    """Открывает Диспетчер устройств."""
    say_file("ack_gotovo", "Открываю диспетчер устройств, сэр.")
    os.startfile("devmgmt.msc")

def act_calc():
    os.startfile("calc.exe")

def act_notepad():
    os.startfile("notepad.exe")

_wps_cache = None

def _find_wps():
    global _wps_cache
    if _wps_cache:
        return _wps_cache
    if os.path.exists(WPS_EXE):
        _wps_cache = WPS_EXE
        return _wps_cache
    for root in WPS_DIRS:
        for name in WPS_EXES:
            hits = glob.glob(os.path.join(root, "**", name), recursive=True)
            if hits:
                _wps_cache = hits[0]
                return _wps_cache
    return None

def act_office():
    exe = _find_wps()
    if exe:
        os.startfile(exe)
        return
    for root in WPS_DIRS:
        if os.path.isdir(root):
            os.startfile(root)
            return

def act_phone():
    exe = os.path.join(SCRCPY_DIR, "scrcpy.exe")
    if not os.path.exists(exe):
        return
    proc = subprocess.Popen([exe, *SCRCPY_ARGS], cwd=SCRCPY_DIR, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                            creationflags=_hidden())

    def watch():
        out, _ = proc.communicate()
        if proc.returncode:
            print("scrcpy завершился с ошибкой:", (out or "").strip()[-400:])

    threading.Thread(target=watch, daemon=True).start()

# ======================= ВЫКЛЮЧЕНИЕ =======================
def act_shutdown_pc(cmd: str):
    import re
    # Важно: переводим слова в числа перед поиском
    from commands import parse_russian_number
    cmd = parse_russian_number(cmd)
    
    match = re.search(r"(\d+)\s*(минут|мин|секунд|сек)", cmd)
    if match:
        amount = int(match.group(1))
        unit = match.group(2)
        seconds = amount * 60 if "мин" in unit else amount
        say_text(f"Сэр, компьютер выключится через {amount} {unit}.")
        subprocess.run(f"shutdown -s -t {seconds}", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        say_text("Сэр, уточните время. Например: 'выключи компьютер через 10 минут'.")

def act_shutdown_cancel():
    subprocess.run("shutdown -a", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    say_text("Сэр, выключение отменено.")
def act_close_window():
    """Закрывает активное окно (эмуляция Alt+F4)."""
    import winctl # Или keyboard, если winctl нет
    try:
        # Используем winctl для эмуляции нажатия Alt+F4
        import ctypes
        ctypes.windll.user32.keybd_event(0x12, 0, 0, 0) # Alt down
        ctypes.windll.user32.keybd_event(0x73, 0, 0, 0) # F4 down
        ctypes.windll.user32.keybd_event(0x73, 0, 2, 0) # F4 up
        ctypes.windll.user32.keybd_event(0x12, 0, 2, 0) # Alt up
        say_file("ack_gotovo", "Окно закрыто.")
    except Exception as e:
        print("Ошибка закрытия окна:", e)
        say_text("Не удалось закрыть окно.")

def act_fullscreen():
    """Переводит активное окно в полноэкранный режим (F11)."""
    try:
        import ctypes
        ctypes.windll.user32.keybd_event(0x7A, 0, 0, 0) # F11 down
        ctypes.windll.user32.keybd_event(0x7A, 0, 2, 0) # F11 up
        say_file("ack_gotovo", "Полноэкранный режим.")
    except Exception as e:
        print("Ошибка полноэкранного режима:", e)
        say_text("Не удалось включить полноэкранный режим.")    