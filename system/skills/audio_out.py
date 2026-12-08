"""Переключение устройства вывода звука по голосу (белый список псевдонимов).

«наушники» / «колонки» / «звук на монитор»  — переключает устройство воспроизведения по умолчанию.
«устройства звука» — перечисляет активные устройства вывода (и печатает их в консоль).

Устройства задаются псевдонимами: подстрока имени (без регистра) -> ищется только среди АКТИВНЫХ
устройств ВЫВОДА. Свои псевдонимы: audio_devices.json рядом с этим файлом в папке Джарвиса:
    {"наушники": ["usbaudio2.0"], "колонки": ["speakers (high definition"], "монитор": ["mi monitor"]}
Переключение идёт через недокументированный интерфейс Windows IPolicyConfig (comtypes), как в
большинстве утилит смены звука. Системные импорты ленивые: если что-то не так, Джарвис всё равно запустится.
"""
import json
import os

try:
    from skill_registry import background
except Exception:                       # запасной вариант без реестра: просто отдельный поток
    import threading
    def background(f):
        def w(*a, **k):
            threading.Thread(target=f, args=a, kwargs=k, daemon=True).start()
        return w

try:
    from jarvis_audio import say_text
except Exception:
    def say_text(t, *a, **k):
        print("Джарвис:", t)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(BASE_DIR, "audio_devices.json")

DEFAULT_ALIASES = {
    "наушники": ["usbaudio2.0", "usb audio"],
    "колонки": ["speakers (high definition", "speakers (realtek"],
    "монитор": ["mi monitor"],
}
ROLES = (0, 1, 2)  # console, multimedia, communications


def load_aliases(path=None):
    aliases = {k: list(v) for k, v in DEFAULT_ALIASES.items()}
    try:
        with open(path or CONFIG, encoding="utf-8") as f:
            data = json.load(f)
        for k, v in data.items():
            if isinstance(k, str) and isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v):
                aliases[k.lower()] = [x.lower() for x in v]
    except FileNotFoundError:
        pass
    except Exception as e:
        print("audio_devices.json не читается:", e)
    return aliases


# ---------------- работа с Windows ----------------
class WinBackend:
    """Список устройств вывода и смена устройства по умолчанию (подменяется в тестах)."""

    def list_render(self):
        """[(id, имя)] активных устройств ВЫВОДА."""
        import comtypes
        try:
            comtypes.CoInitialize()
        except Exception:
            pass
        from pycaw.pycaw import AudioUtilities
        out = []
        for d in AudioUtilities.GetAllDevices():
            if not getattr(d, "FriendlyName", None) or not _is_active(d):
                continue
            did = str(getattr(d, "id", ""))
            if did.startswith("{0.0.1."):   # {0.0.1.…} = ввод (микрофоны), {0.0.0.…} = вывод
                continue
            out.append((did, d.FriendlyName))
        return out

    def set_default(self, device_id):
        import comtypes
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
        from ctypes import c_int, c_void_p, c_wchar_p, POINTER
        try:
            comtypes.CoInitialize()
        except Exception:
            pass

        def _stub(name):
            return COMMETHOD([], HRESULT, name)

        class IPolicyConfig(IUnknown):
            _iid_ = GUID("{f8679f50-850a-41cf-9c72-430f290290c8}")
            # порядок методов важен (vtable); до SetDefaultEndpoint вызываются только заглушки-места
            _methods_ = tuple(_stub(n) for n in (
                "GetMixFormat", "GetDeviceFormat", "ResetDeviceFormat", "SetDeviceFormat",
                "GetProcessingPeriod", "SetProcessingPeriod", "GetShareMode", "SetShareMode",
                "GetPropertyValue", "SetPropertyValue")) + (
                COMMETHOD([], HRESULT, "SetDefaultEndpoint",
                          (["in"], c_wchar_p, "wszDeviceId"), (["in"], c_int, "eRole")),
                _stub("SetEndpointVisibility"),
            )

        policy = comtypes.CoCreateInstance(GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}"),
                                           IPolicyConfig, comtypes.CLSCTX_ALL)
        for role in ROLES:
            policy.SetDefaultEndpoint(device_id, role)


def _is_active(d):
    st = getattr(d, "state", None)
    v = getattr(st, "value", st)
    try:
        return int(v) == 1
    except (TypeError, ValueError):
        return "active" in str(st).lower()


backend = WinBackend()


# ---------------- логика ----------------
def find_device(devices, needles):
    """Первое устройство, в имени которого есть любая из подстрок."""
    for needle in needles:
        for did, name in devices:
            if needle.lower() in name.lower():
                return did, name
    return None


def switch_to(alias, be=None):
    """Возвращает (статус, имя): 'ok' | 'not_found' | 'error'."""
    be = be or backend
    try:
        devices = be.list_render()
    except Exception as e:
        print("Звук: не удалось получить список устройств:", repr(e))
        return "error", None
    found = find_device(devices, load_aliases().get(alias, []))
    if not found:
        print(f"Звук: устройство «{alias}» не найдено среди активных. Есть:",
              [n for _, n in devices])
        return "not_found", None
    try:
        be.set_default(found[0])
    except Exception as e:
        print("Звук: не удалось переключить:", repr(e))
        return "error", found[1]
    return "ok", found[1]


def _act(alias, ok_text, nf_text):
    status, name = switch_to(alias)
    if status == "ok":
        print("Звук переключён на:", name)
        say_text(ok_text)
    elif status == "not_found":
        say_text(nf_text)
    else:
        say_text("Сэр, не удалось переключить звук, подробности в консоли.")


@background
def act_audio_headphones():
    _act("наушники", "Переключаю звук на наушники, сэр.", "Сэр, не вижу активных наушников.")


@background
def act_audio_speakers():
    _act("колонки", "Переключаю звук на колонки, сэр.", "Сэр, не вижу активных колонок.")


@background
def act_audio_monitor():
    _act("монитор", "Переключаю звук на монитор, сэр.", "Сэр, не вижу активного монитора со звуком.")


@background
def act_audio_list():
    try:
        devices = backend.list_render()
    except Exception as e:
        print("Звук: не удалось получить список:", repr(e))
        say_text("Сэр, не удалось получить список устройств.")
        return
    for _, name in devices:
        print("  устройство вывода:", name)
    say_text(f"Активных устройств вывода звука: {len(devices)}. Список в консоли.")


COMMANDS = [
    (("устройств", "звук"), act_audio_list),
    (["наушник"], act_audio_headphones),
    (["колонк"], act_audio_speakers),
    (("звук", "монитор"), act_audio_monitor),
]

TITLES = {
    act_audio_headphones: "звук в наушники",
    act_audio_speakers: "звук в колонки",
    act_audio_monitor: "звук на монитор",
    act_audio_list: "список устройств звука",
}
