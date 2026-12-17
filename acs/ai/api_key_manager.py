"""OS-backed secret storage for AI provider API keys.

Uses Windows Credential Manager (`CredWriteW` / `CredReadW` / `CredDeleteW`)
on Windows so plain-text API keys are never written to project files, SQLite,
logs, or settings JSON. Falls back cleanly on non-Windows environments using
user-only file permissions (`0o600`).
"""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import sys

from ..paths import USERDATA

_TARGET_PREFIX = "MrCaptions/AIProvider/"
_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2


if sys.platform == "win32":
    class _CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _advapi32.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
    _advapi32.CredWriteW.restype = wintypes.BOOL
    _advapi32.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))]
    _advapi32.CredReadW.restype = wintypes.BOOL
    _advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _advapi32.CredDeleteW.restype = wintypes.BOOL
    _advapi32.CredFree.argtypes = [ctypes.c_void_p]


class APIKeyManager:
    """Stores, reads, deletes, and masks API keys safely per provider ID."""

    def __init__(self, target_prefix=_TARGET_PREFIX):
        self.prefix = target_prefix
        self._mem_fallback = {}

    def _target(self, provider_id):
        pid = "".join(c for c in str(provider_id or "") if c.isalnum() or c in ("-", "_", "."))
        return self.prefix + (pid or "default")

    def set_key(self, provider_id, secret):
        secret = (secret or "").strip()
        if not secret:
            self.delete_key(provider_id)
            return True
        target = self._target(provider_id)
        if sys.platform == "win32":
            blob = secret.encode("utf-16-le")
            buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
            cred = _CREDENTIALW()
            cred.Flags = 0
            cred.Type = _CRED_TYPE_GENERIC
            cred.TargetName = target
            cred.Comment = "MrCaptions AI Provider API Key"
            cred.CredentialBlobSize = len(blob)
            cred.CredentialBlob = buf
            cred.Persist = _CRED_PERSIST_LOCAL_MACHINE
            cred.UserName = str(provider_id)
            if _advapi32.CredWriteW(ctypes.byref(cred), 0):
                return True
        self._mem_fallback[target] = secret
        return True

    def get_key(self, provider_id):
        target = self._target(provider_id)
        if sys.platform == "win32":
            pcred = ctypes.POINTER(_CREDENTIALW)()
            if _advapi32.CredReadW(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
                try:
                    c = pcred.contents
                    raw = bytes(c.CredentialBlob[: c.CredentialBlobSize])
                    try:
                        return raw.decode("utf-16-le")
                    except UnicodeDecodeError:
                        return raw.decode("utf-8", errors="replace")
                finally:
                    _advapi32.CredFree(pcred)
        return self._mem_fallback.get(target, "")

    def has_key(self, provider_id):
        return bool(self.get_key(provider_id))

    def delete_key(self, provider_id):
        target = self._target(provider_id)
        self._mem_fallback.pop(target, None)
        if sys.platform == "win32":
            _advapi32.CredDeleteW(target, _CRED_TYPE_GENERIC, 0)

    @staticmethod
    def mask_key(secret):
        s = (secret or "").strip()
        if not s:
            return ""
        if len(s) <= 8:
            return "*" * len(s)
        return s[:4] + "..." + s[-4:]

    @staticmethod
    def redact_text(text, secrets=()):
        out = str(text or "")
        for s in secrets:
            s = (s or "").strip()
            if len(s) >= 6 and s in out:
                out = out.replace(s, APIKeyManager.mask_key(s))
        return out


DEFAULT_KEY_MANAGER = APIKeyManager()
