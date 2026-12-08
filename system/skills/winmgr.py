"""Управление окнами: развернуть, восстановить, переключить (Alt+Tab и «на <программа>»),
поверх всех окон, прижать влево/вправо, на другой монитор. Закрыть/свернуть уже есть (system.py, winctl.py).
Только Windows (pywin32 + ctypes). Рабочий стол и панель задач не трогаем."""
import os
import re

try:
    from jarvis_audio import say_file, say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

    def say_file(n, t="", *a, **k):
        print("Джарвис:", t or n)

PROTECTED = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow"}

# «что сказали» -> имена процессов. Нет в списке: ищем окно, в заголовке которого есть это слово.
APP_ALIASES = {
    "хром": ("chrome.exe",), "браузер": ("chrome.exe",), "гугл": ("chrome.exe",),
    "телеграм": ("telegram.exe",), "блокнот": ("notepad.exe",),
    "проводник": ("explorer.exe",), "диспетчер": ("taskmgr.exe",),
    "калькулятор": ("calculatorapp.exe", "calculator.exe", "calc.exe"),
    "код": ("code.exe",), "студи": ("code.exe",), "стим": ("steam.exe",),
    "офис": ("wps.exe", "ksolaunch.exe", "wpsoffice.exe"), "терминал": ("windowsterminal.exe", "cmd.exe"),
}
FILLER = {"на", "в", "во", "к", "окно", "окне", "программу", "приложение", "пожалуйста", "джарвис"}


# ---------------- слой Windows (подменяется в тестах) ----------------
class WinApi:
    SW_RESTORE, SW_MAXIMIZE = 9, 3

    def foreground(self):
        import win32gui
        return win32gui.GetForegroundWindow()

    def class_name(self, hwnd):
        import win32gui
        return win32gui.GetClassName(hwnd)

    def show(self, hwnd, cmd):
        import win32gui
        win32gui.ShowWindow(hwnd, cmd)

    def is_minimized(self, hwnd):
        import win32gui
        return bool(win32gui.IsIconic(hwnd))

    def is_topmost(self, hwnd):
        import win32con
        import win32gui
        return bool(win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOPMOST)

    def set_topmost(self, hwnd, on):
        import win32con
        import win32gui
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST if on else win32con.HWND_NOTOPMOST, 0, 0, 0, 0,
                              win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)

    def windows(self):
        """[(hwnd, заголовок, имя процесса в нижнем регистре)] видимых окон верхнего уровня."""
        import psutil
        import win32gui
        import win32process
        out = []

        def cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd)
            if not title or win32gui.GetClassName(hwnd) in PROTECTED:
                return
            try:
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                exe = psutil.Process(pid).name().lower()
            except Exception:
                exe = ""
            out.append((hwnd, title, exe))

        win32gui.EnumWindows(cb, None)
        return out

    def bring_front(self, hwnd):
        import ctypes
        import win32gui
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, self.SW_RESTORE)
        u = ctypes.windll.user32
        u.keybd_event(0x12, 0, 0, 0)       # короткое нажатие Alt снимает запрет Windows на смену фокуса
        u.keybd_event(0x12, 0, 2, 0)
        win32gui.SetForegroundWindow(hwnd)

    def keys(self, *vks):
        import ctypes
        u = ctypes.windll.user32
        for k in vks:
            u.keybd_event(k, 0, 0, 0)
        for k in reversed(vks):
            u.keybd_event(k, 0, 2, 0)


api = WinApi()
VK_ALT, VK_TAB, VK_WIN, VK_SHIFT, VK_LEFT, VK_RIGHT = 0x12, 0x09, 0x5B, 0x10, 0x25, 0x27


# ---------------- логика ----------------
def target_window(hwnd_getter=None):
    """Активное окно, если с ним можно работать; иначе None."""
    hwnd = (hwnd_getter or api.foreground)()
    if not hwnd or api.class_name(hwnd) in PROTECTED:
        return None
    return hwnd


def parse_target(cmd):
    """«переключись на хром» -> «хром»; пусто, если цели нет."""
    words = [w for w in re.findall(r"[\w\-\.]+", cmd.lower())
             if w not in FILLER and not w.startswith(("переключ", "перейд", "покаж", "откро", "верни"))]
    return " ".join(words).strip()


def find_window(target, wins):
    """Лучшее окно для цели: по псевдониму программы, затем по слову в заголовке."""
    if not target:
        return None
    exes = ()
    for stem, names in APP_ALIASES.items():
        if target.startswith(stem[:max(3, len(stem) - 2)]):
            exes = names
            break
    if exes:
        hits = [w for w in wins if w[2] in exes]
        if hits:
            return hits[0]
    if len(target) >= 3:
        stem = target[:max(3, len(target) - 2)]  # «блокнота» -> «блокн»
        for w in wins:
            if stem in w[1].lower():
                return w
    return None


def _ok():
    say_file("ack_gotovo", "Готово, сэр.")


def _no_window():
    say_text("Не вижу подходящего окна, сэр.")


def act_maximize():
    h = target_window()
    if not h:
        return _no_window()
    api.show(h, WinApi.SW_MAXIMIZE)
    _ok()


def act_restore():
    h = target_window()
    if not h:
        return _no_window()
    api.show(h, WinApi.SW_RESTORE)
    _ok()


def act_alt_tab():
    api.keys(VK_ALT, VK_TAB)
    _ok()


def act_switch_to(cmd=""):
    target = parse_target(cmd)
    if not target:
        say_text("На какое окно переключиться?")
        return
    hit = find_window(target, api.windows())
    if not hit:
        say_text(f"Не нахожу открытого окна «{target}».")
        return
    try:
        api.bring_front(hit[0])
    except Exception as e:
        print("[окна] не удалось переключить:", repr(e))
        say_text("Windows не дала переключить окно.")
        return
    _ok()


def act_topmost_on():
    h = target_window()
    if not h:
        return _no_window()
    api.set_topmost(h, True)
    _ok()


def act_topmost_off():
    h = target_window()
    if not h:
        return _no_window()
    api.set_topmost(h, False)
    _ok()


def act_snap_left():
    api.keys(VK_WIN, VK_LEFT)
    _ok()


def act_snap_right():
    api.keys(VK_WIN, VK_RIGHT)
    _ok()


def act_next_monitor():
    api.keys(VK_WIN, VK_SHIFT, VK_RIGHT)
    _ok()


TITLES = {act_maximize: "развернуть окно", act_restore: "восстановить окно", act_alt_tab: "переключить окно",
          act_switch_to: "переход к окну", act_topmost_on: "окно поверх всех", act_topmost_off: "окно не поверх всех",
          act_snap_left: "окно влево", act_snap_right: "окно вправо", act_next_monitor: "окно на другой монитор"}

# Ставьте В НАЧАЛО списка (COMMANDS[:0] = ...): старое «разверни» -> F11 не должно перехватывать «разверни окно».
COMMANDS = [
    (("поверх", "убери"), act_topmost_off),
    (("поверх", "сними"), act_topmost_off),
    (("поверх", "отмен"), act_topmost_off),
    (("поверх", "отключ"), act_topmost_off),
    (("поверх", "выключ"), act_topmost_off),
    (("поверх", "всех"), act_topmost_on),
    (("разверни", "окн"), act_maximize),
    (["максимизируй"], act_maximize),
    (("восстанови", "окн"), act_restore),
    (("верни", "размер"), act_restore),
    (["переключи окно", "следующее окно", "смени окно", "альт таб", "alt tab"], act_alt_tab),
    (("переключись", "на"), act_switch_to),
    (("перейди", "на"), act_switch_to),
    (("покажи", "окно"), act_switch_to),
    (("окно", "влев"), act_snap_left),
    (("окно", "вправ"), act_snap_right),
    (["на второй монитор", "на другой монитор", "перенеси окно"], act_next_monitor),
]
