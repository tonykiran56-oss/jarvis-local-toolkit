"""Скриншоты: весь экран, активное окно, в буфер обмена. Только локально, в Telegram не уходят.
Файлы: C:\\jarvis\\output\\screenshots\\shot_ГГГГ-ММ-ДД_ЧЧ-ММ-СС.png (хранятся последние KEEP штук).
Нужны Pillow и pywin32 (уже установлены)."""
from skill_registry import background
import glob
import io
import os
import subprocess
import time

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT_DIR = os.path.join(BASE_DIR, "output", "screenshots")
KEEP = 200
MIN_WINDOW = 50  # окно меньше 50 px считаем не окном (например, пустой рабочий стол)


# ---------- получение изображения (подменяется в тестах) ----------
def grab_screen():
    from PIL import ImageGrab
    return ImageGrab.grab(all_screens=True)  # все мониторы одной картинкой


def _active_rect():
    """(left, top, right, bottom) активного окна без невидимой тени Windows 10/11."""
    import ctypes
    from ctypes import wintypes
    import win32gui
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd or not win32gui.IsWindowVisible(hwnd):
        return None
    rect = wintypes.RECT()
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        return l, t, r, b
    return rect.left, rect.top, rect.right, rect.bottom


def grab_window():
    """Снимок активного окна или None. Берём кадр всех экранов и вырезаем окно (работает и с Chrome/играми в окне)."""
    rect = _active_rect()
    if not rect:
        return None
    l, t, r, b = rect
    if r - l < MIN_WINDOW or b - t < MIN_WINDOW:
        return None
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True)
    # координаты Windows считаются от главного монитора; у снимка всех экранов начало смещено
    try:
        import win32api
        xs = [m[2][0] for m in win32api.EnumDisplayMonitors()]
        ys = [m[2][1] for m in win32api.EnumDisplayMonitors()]
        ox, oy = min(xs), min(ys)
    except Exception:
        ox = oy = 0
    box = (max(0, l - ox), max(0, t - oy), min(img.width, r - ox), min(img.height, b - oy))
    if box[2] - box[0] < MIN_WINDOW or box[3] - box[1] < MIN_WINDOW:
        return None
    return img.crop(box)


def to_clipboard(img):
    import win32clipboard
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "BMP")
    data = buf.getvalue()[14:]  # без заголовка файла BMP остаётся DIB
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
    finally:
        win32clipboard.CloseClipboard()


# ---------- сохранение ----------
def _unique_path(folder):
    base = os.path.join(folder, "shot_" + time.strftime("%Y-%m-%d_%H-%M-%S"))
    path, n = base + ".png", 1
    while os.path.exists(path):
        n += 1
        path = f"{base}_{n}.png"
    return path


def prune(folder=None, keep=KEEP):
    files = sorted(glob.glob(os.path.join(folder or SHOT_DIR, "shot_*.png")), key=os.path.getmtime)
    for old in files[:-keep] if keep > 0 else files:
        try:
            os.remove(old)
        except OSError:
            pass


def save(img):
    os.makedirs(SHOT_DIR, exist_ok=True)
    path = _unique_path(SHOT_DIR)
    img.save(path, "PNG")
    prune()
    return path


# ---------- действия ----------
def _run(grab, what):
    try:
        img = grab()
    except Exception as e:
        print("[скриншот] ошибка:", repr(e))
        say_text("Не удалось сделать снимок.")
        return None
    if img is None:
        say_text("Не вижу активного окна.")
        return None
    try:
        path = save(img)
    except OSError as e:
        print("[скриншот] не сохранён:", repr(e))
        say_text("Не удалось сохранить снимок.")
        return None
    print("[скриншот]", path)
    say_text(f"{what} сохранён, сэр.")
    return path


@background
def act_screenshot():
    _run(grab_screen, "Снимок экрана")


@background
def act_screenshot_window():
    _run(grab_window, "Снимок окна")


@background
def act_screenshot_clipboard():
    try:
        to_clipboard(grab_screen())
        say_text("Снимок экрана в буфере обмена, сэр.")
    except Exception as e:
        print("[скриншот] буфер:", repr(e))
        say_text("Не удалось скопировать снимок в буфер.")


def act_screenshot_folder():
    os.makedirs(SHOT_DIR, exist_ok=True)
    subprocess.Popen(["explorer", SHOT_DIR])  # открыть папку, а не файл
    say_text("Открываю папку со снимками.")


TITLES = {act_screenshot: "скриншот", act_screenshot_window: "скриншот окна",
          act_screenshot_clipboard: "скриншот в буфер", act_screenshot_folder: "папка скриншотов"}

# порядок важен: частные случаи раньше общего
COMMANDS = [
    (("скриншот", "папк"), act_screenshot_folder),
    (("снимк", "папк"), act_screenshot_folder),
    (("скриншот", "буфер"), act_screenshot_clipboard),
    (("скриншот", "окн"), act_screenshot_window),
    (("скриншот", "активн"), act_screenshot_window),
    (["скриншот", "скрин", "снимок экрана", "сфотографируй экран"], act_screenshot),
]
