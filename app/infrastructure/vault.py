from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class VaultError(Exception):
    pass


class FernetVault:
    def __init__(self, key: str):
        try:
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        except Exception as exc:
            raise VaultError("invalid encryption key") from exc

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, encrypted: str) -> str:
        try:
            return self._fernet.decrypt(encrypted.encode()).decode()
        except InvalidToken as exc:
            raise VaultError("could not decrypt secret") from exc
