"""«Не беспокоить» в Windows: на время записи уведомления не всплывают.

Открытого способа у Windows нет, поэтому пользуемся тем же переключателем, что и
центр уведомлений. Если Windows его уберёт, Джарвис просто скажет, что не вышло.
"""
from ctypes import POINTER, c_wchar_p

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

PROFILE = "Microsoft.QuietHoursProfile."
ON, OFF = PROFILE + "PriorityOnly", PROFILE + "Unrestricted"


class _QuietHours(IUnknown):
    _iid_ = GUID("{6bff4732-81ec-4ffb-ae67-b6c1bc29631f}")
    _methods_ = [COMMETHOD([], HRESULT, "get", (["out"], POINTER(c_wchar_p), "profile")),
                 COMMETHOD([], HRESULT, "put", (["in"], c_wchar_p, "profile"))]


def _settings():
    return comtypes.CoCreateInstance(GUID("{f53321fa-34f8-4b7f-b9a3-361877cb94cf}"),
                                     _QuietHours, comtypes.CLSCTX_LOCAL_SERVER)


def current():
    """Что включено сейчас. Пусто, если узнать нельзя."""
    try:
        return _settings().get() or ""
    except OSError:
        return ""


def switch(profile):
    """Включает профиль. False, если Windows не дала."""
    try:
        _settings().put(profile)
        return current() == profile
    except OSError:
        return False
