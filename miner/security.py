"""Защита OAuth-токенов при хранении.

На Windows используется DPAPI (CryptProtectData): токен можно расшифровать
только тем же пользователем Windows. На других ОС токен сохраняется в base64 —
это не шифрование, а лишь защита от случайного просмотра.
"""

from __future__ import annotations

import base64
import ctypes
import os
from ctypes import wintypes

TOKEN_SCHEME_DPAPI = "dpapi"
TOKEN_SCHEME_PLAIN = "plain"


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.c_void_p)]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.c_void_p)), buffer


def _win_dpapi(data: bytes, *, protect: bool) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    blob_in, _buffer = _blob(data)
    blob_out = _DataBlob()
    description = "TMiner"
    if protect:
        ok = crypt32.CryptProtectData(
            ctypes.byref(blob_in), description, None, None, None, 0, ctypes.byref(blob_out)
        )
    else:
        description_out = wintypes.LPWSTR()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            ctypes.byref(description_out),
            None,
            None,
            None,
            0,
            ctypes.byref(blob_out),
        )
    if not ok:
        raise OSError("DPAPI: не удалось обработать токен")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if blob_out.pbData:
            kernel32.LocalFree(blob_out.pbData)


def protect_token(token: str) -> dict[str, str]:
    """Возвращает словарь для JSON: {"scheme": ..., "value": ...}."""
    if not token:
        return {"scheme": TOKEN_SCHEME_PLAIN, "value": ""}
    raw = token.encode("utf-8")
    if os.name == "nt":
        try:
            encrypted = _win_dpapi(raw, protect=True)
            return {"scheme": TOKEN_SCHEME_DPAPI, "value": base64.b64encode(encrypted).decode("ascii")}
        except OSError:
            pass
    return {"scheme": TOKEN_SCHEME_PLAIN, "value": base64.b64encode(raw).decode("ascii")}


def unprotect_token(payload: object) -> str:
    """Обратная операция. При ошибке возвращает пустую строку."""
    if isinstance(payload, str):
        # Совместимость с простым форматом "token": "..."
        return payload.strip()
    if not isinstance(payload, dict):
        return ""
    scheme = str(payload.get("scheme") or "")
    value = payload.get("value")
    if not isinstance(value, str) or not value:
        return ""
    try:
        raw = base64.b64decode(value.encode("ascii"))
    except (ValueError, UnicodeError):
        return ""
    if scheme == TOKEN_SCHEME_DPAPI:
        if os.name != "nt":
            return ""
        try:
            return _win_dpapi(raw, protect=False).decode("utf-8", errors="replace")
        except OSError:
            return ""
    try:
        return raw.decode("utf-8", errors="replace")
    except UnicodeError:
        return ""


def mask_token(token: str, *, visible: int = 4) -> str:
    token = (token or "").strip()
    if not token:
        return "—"
    if len(token) <= visible * 2:
        return "•" * len(token)
    return f"{token[:visible]}{'•' * 12}{token[-visible:]}"


__all__ = [
    "TOKEN_SCHEME_DPAPI",
    "TOKEN_SCHEME_PLAIN",
    "mask_token",
    "protect_token",
    "unprotect_token",
]
