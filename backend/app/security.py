import hashlib
import secrets

from pwdlib import PasswordHash


password_hasher = PasswordHash.recommended()
# A process-local dummy hash keeps unknown-email login attempts on the same Argon2 work path.
DUMMY_PASSWORD_HASH = password_hasher.hash(secrets.token_urlsafe(32))


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
