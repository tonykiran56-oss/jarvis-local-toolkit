"""HUD поверх экрана (Windows, только ctypes): «прицельные» уголки вокруг найденных элементов и подпись рядом.
Окно прозрачное для мыши и не забирает фокус. Координаты физические (как у UI Automation и снимка экрана).

  overlay.show(items, seconds=4)  -> True/False. Вызывать из фонового потока.
  item = (left, top, right, bottom)                          просто рамка (как раньше)
       | {"rect": (l,t,r,b), "label": "кнопка: Сохранить",   подпись (необязательно)
          "color": "alert" | "action" | "info"}               красный / жёлтый / голубой (по умолчанию info)
Уголки слегка «дышат». Подписи только из названий элементов; пароли сюда не попадают (name пустой)."""
import ctypes
import time
from ctypes import wintypes as w

_CLASS = "JarvisOverlay"
_KEY = 0x00FF00FF      # пурпурный (BGR) = прозрачный цвет
_RED = 0x000000FF      # красный (BGR); оставлен для совместимости
LABEL_MAX = 40
COLORS = {"alert": (255, 64, 64), "action": (255, 190, 0), "info": (0, 229, 255)}
_LABEL_BG = (8, 16, 24)
_BAD_LABEL = ("парол", "password", "token", "токен", "секрет", "secret", "cvv")


def rgb(c):
    """(r, g, b) -> COLORREF."""
    return c[0] | (c[1] << 8) | (c[2] << 16)


def normalize(items):
    """Разные формы входа -> [{'rect', 'label', 'color'}]; плохие прямоугольники отбрасываются."""
    out = []
    for it in items or []:
        if isinstance(it, dict):
            rect, label, color = it.get("rect"), it.get("label") or "", it.get("color") or "info"
        else:
            rect, label, color = it, "", "info"
        try:
            l, t, r, b = (int(x) for x in rect)
        except (TypeError, ValueError):
            continue
        if r - l < 4 or b - t < 4:
            continue
        label = " ".join(str(label).split())
        if any(bad in label.lower() for bad in _BAD_LABEL):
            label = ""
        if len(label) > LABEL_MAX:
            label = label[:LABEL_MAX - 1].rstrip() + "…"
        out.append({"rect": (l, t, r, b), "label": label, "color": color if color in COLORS else "info"})
    return out


def corner_rects(rect, thick, arm=None):
    """8 прямоугольников уголков для рамки rect (толщина thick, длина плеча arm)."""
    l, t, r, b = rect
    arm = arm or max(10, min(28, (r - l) // 3, (b - t) // 3))
    return [(l, t, l + arm, t + thick), (l, t, l + thick, t + arm),
            (r - arm, t, r, t + thick), (r - thick, t, r, t + arm),
            (l, b - thick, l + arm, b), (l, b - arm, l + thick, b),
            (r - arm, b - thick, r, b), (r - thick, b - arm, r, b)]


def layout_labels(items, sizes, bounds, gap=6):
    """Позиции подписей (x, y) для items с непустым label. sizes[i] = (ширина, высота) текста с полями.
    Подпись над рамкой, а если не влезает: под рамкой; пересекающиеся сдвигаются вниз. bounds = (l, t, r, b)."""
    bl, bt, br, bb = bounds
    placed, out = [], {}
    for i, it in enumerate(items):
        if not it["label"]:
            continue
        tw, th = sizes[i]
        l, t, r, b = it["rect"]
        x = min(max(l, bl), max(bl, br - tw))
        y = t - th - gap
        if y < bt:
            y = b + gap
        y = min(max(y, bt), bb - th)
        for _ in range(12):
            hit = next((p for p in placed if x < p[2] and x + tw > p[0] and y < p[3] and y + th > p[1]), None)
            if hit is None:
                break
            y = hit[3] + 2
            if y + th > bb:
                y = max(bt, hit[1] - th - 2)
                break
        placed.append((x, y, x + tw, y + th))
        out[i] = (x, y)
    return out


def show(items, seconds=4.0, thickness=4):
    items = normalize(items)
    if not items:
        return False
    u = ctypes.WinDLL("user32", use_last_error=True)
    g = ctypes.WinDLL("gdi32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HANDLE),
                    ("hCursor", w.HANDLE), ("hbrBackground", w.HANDLE), ("lpszMenuName", w.LPCWSTR),
                    ("lpszClassName", w.LPCWSTR)]

    class PAINTSTRUCT(ctypes.Structure):
        _fields_ = [("hdc", w.HDC), ("fErase", w.BOOL), ("rcPaint", w.RECT), ("fRestore", w.BOOL),
                    ("fIncUpdate", w.BOOL), ("rgbReserved", ctypes.c_byte * 32)]

    u.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    u.DefWindowProcW.restype = LRESULT
    u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    u.CreateWindowExW.restype = w.HWND
    u.BeginPaint.argtypes = [w.HWND, ctypes.POINTER(PAINTSTRUCT)]
    u.BeginPaint.restype = w.HDC
    u.EndPaint.argtypes = [w.HWND, ctypes.POINTER(PAINTSTRUCT)]
    u.FillRect.argtypes = [w.HDC, ctypes.POINTER(w.RECT), w.HBRUSH]
    u.FrameRect.argtypes = [w.HDC, ctypes.POINTER(w.RECT), w.HBRUSH]
    u.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    u.SetLayeredWindowAttributes.argtypes = [w.HWND, w.COLORREF, w.BYTE, w.DWORD]
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
    u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    u.InvalidateRect.argtypes = [w.HWND, ctypes.c_void_p, w.BOOL]
    u.DestroyWindow.argtypes = [w.HWND]
    u.PeekMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]
    u.DispatchMessageW.argtypes = [ctypes.POINTER(w.MSG)]
    g.CreateSolidBrush.argtypes = [w.COLORREF]
    g.CreateFontW.argtypes = [ctypes.c_int] * 5 + [w.DWORD] * 8 + [w.LPCWSTR]
    g.CreateFontW.restype = w.HANDLE
    g.SelectObject.argtypes = [w.HDC, w.HANDLE]
    g.SelectObject.restype = w.HANDLE
    g.SetBkMode.argtypes = [w.HDC, ctypes.c_int]
    g.SetTextColor.argtypes = [w.HDC, w.COLORREF]
    g.TextOutW.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, w.LPCWSTR, ctypes.c_int]
    g.GetTextExtentPoint32W.argtypes = [w.HDC, w.LPCWSTR, ctypes.c_int, ctypes.POINTER(w.SIZE)]
    g.CreateSolidBrush.restype = w.HBRUSH
    g.DeleteObject.argtypes = [w.HANDLE]
    k.GetModuleHandleW.argtypes = [w.LPCWSTR]
    k.GetModuleHandleW.restype = w.HINSTANCE

    try:   # физические пиксели в этом потоке (PER_MONITOR_AWARE_V2)
        u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass

    vx, vy = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
    vw, vh = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
    key_brush = g.CreateSolidBrush(_KEY)
    brushes = {n: g.CreateSolidBrush(rgb(c)) for n, c in COLORS.items()}
    bg_brush = g.CreateSolidBrush(rgb(_LABEL_BG))
    font = g.CreateFontW(-18, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")   # ANTIALIASED, Cyrillic ok
    local = [dict(it, rect=(it["rect"][0] - vx, it["rect"][1] - vy, it["rect"][2] - vx, it["rect"][3] - vy))
             for it in items]
    phase = [0]

    def proc(hwnd, msg, wp, lp):
        if msg == 0x000F:  # WM_PAINT
            ps = PAINTSTRUCT()
            hdc = u.BeginPaint(hwnd, ctypes.byref(ps))
            rc = w.RECT()
            u.GetClientRect(hwnd, ctypes.byref(rc))
            u.FillRect(hdc, ctypes.byref(rc), key_brush)
            thick = thickness - 1 + (2 if phase[0] % 2 else 0)        # «дыхание» уголков
            for it in local:
                br_ = brushes[it["color"]]
                l, t, r, b = it["rect"]
                u.FrameRect(hdc, ctypes.byref(w.RECT(l - 1, t - 1, r + 1, b + 1)), br_)     # тонкая рамка
                for cl, ct, cr, cb in corner_rects((l - 2, t - 2, r + 2, b + 2), thick):
                    u.FillRect(hdc, ctypes.byref(w.RECT(cl, ct, cr, cb)), br_)
            if any(it["label"] for it in local):
                old_font = g.SelectObject(hdc, font)
                g.SetBkMode(hdc, 1)
                sizes = []
                for it in local:
                    sz = w.SIZE()
                    g.GetTextExtentPoint32W(hdc, it["label"] or " ", len(it["label"] or " "), ctypes.byref(sz))
                    sizes.append((sz.cx + 14, sz.cy + 6))
                pos = layout_labels(local, sizes, (0, 0, vw, vh))
                for i, (x, y) in pos.items():
                    it, (tw, th) = local[i], sizes[i]
                    u.FillRect(hdc, ctypes.byref(w.RECT(x, y, x + tw, y + th)), bg_brush)
                    u.FrameRect(hdc, ctypes.byref(w.RECT(x, y, x + tw, y + th)), brushes[it["color"]])
                    g.SetTextColor(hdc, rgb(COLORS[it["color"]]))
                    g.TextOutW(hdc, x + 7, y + 3, it["label"], len(it["label"]))
                g.SelectObject(hdc, old_font)
            u.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == 0x0014:  # WM_ERASEBKGND
            return 1
        return u.DefWindowProcW(hwnd, msg, wp, lp)

    cb = WNDPROC(proc)
    hinst = k.GetModuleHandleW(None)
    wc = WNDCLASSW()
    wc.lpfnWndProc = cb
    wc.hInstance = hinst
    wc.lpszClassName = _CLASS
    u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    u.RegisterClassW(ctypes.byref(wc))   # повторная регистрация вернёт 0: не страшно
    # LAYERED | TOPMOST | TRANSPARENT | TOOLWINDOW | NOACTIVATE
    ex = 0x00080000 | 0x00000008 | 0x00000020 | 0x00000080 | 0x08000000
    hwnd = u.CreateWindowExW(ex, _CLASS, "Jarvis", 0x80000000, vx, vy, vw, vh, None, None, hinst, None)
    if not hwnd:
        for h in (key_brush, bg_brush, font, *brushes.values()):
            g.DeleteObject(h)
        raise OSError(f"CreateWindowEx: {ctypes.get_last_error()}")
    try:
        u.SetLayeredWindowAttributes(hwnd, _KEY, 255, 0x1)  # LWA_COLORKEY
        u.ShowWindow(hwnd, 4)                               # SW_SHOWNOACTIVATE
        u.SetWindowPos(hwnd, w.HWND(-1), vx, vy, vw, vh, 0x0010 | 0x0040)  # TOPMOST, NOACTIVATE|SHOWWINDOW
        u.InvalidateRect(hwnd, None, True)
        msg, end = w.MSG(), time.time() + seconds
        nxt = 0.0
        while time.time() < end:
            while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                u.DispatchMessageW(ctypes.byref(msg))
            if time.time() >= nxt:
                phase[0] += 1
                u.InvalidateRect(hwnd, None, True)
                nxt = time.time() + 0.35
            time.sleep(0.03)
    finally:
        u.DestroyWindow(hwnd)
        for h in (key_brush, bg_brush, font, *brushes.values()):
            g.DeleteObject(h)
    return True
