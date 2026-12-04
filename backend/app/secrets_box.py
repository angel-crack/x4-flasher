"""Encryption of stored secrets (refresh tokens of connections, API keys)."""

from cryptography.fernet import Fernet, InvalidToken


class SecretBox:
    def __init__(self, key: str):
        # Development without TOKEN_KEY: a throwaway key (secrets die with the process).
        self._fernet = Fernet(key.encode() if key else Fernet.generate_key())

    def seal(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def open(self, value: str) -> str | None:
        try:
            return self._fernet.decrypt(value.encode()).decode()
        except (InvalidToken, ValueError):
            return None

