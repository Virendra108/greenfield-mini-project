"""Password hashing with scrypt from the standard library (no extra package).

A stored hash looks like

    scrypt$16384$8$1$<salt>$<hash>

so the cost settings travel with the hash: if they are raised later, old
hashes still verify and can be upgraded at the next login (needs_rehash).
"""

import base64
import hashlib
import hmac
import secrets

# scrypt cost: ~50 ms per check on a laptop, slow enough to make guessing
# expensive, quick enough that logging in doesn't feel slow
N, R, P = 2 ** 14, 8, 1
SALT_BYTES = 16
KEY_BYTES = 32
MIN_LENGTH = 8


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          maxmem=128 * n * r * 2, dklen=KEY_BYTES)


def hash_password(password: str) -> str:
    """Salted hash of a password, ready to store."""
    salt = secrets.token_bytes(SALT_BYTES)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(_scrypt(password, salt, N, R, P))}"


def verify_password(password: str, stored: str) -> bool:
    """True if the password matches the stored hash. Never raises on a bad hash."""
    try:
        scheme, n, r, p, salt, expected = stored.split("$")
        if scheme != "scrypt":
            return False
        actual = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    # constant-time compare, so the time taken says nothing about the hash
    return hmac.compare_digest(actual, base64.b64decode(expected))


def needs_rehash(stored: str) -> bool:
    """True if the hash was made with older (cheaper) settings than today's."""
    try:
        _, n, r, p, _, _ = stored.split("$")
        return (int(n), int(r), int(p)) != (N, R, P)
    except ValueError:
        return True


def password_problems(password: str, username: str = "") -> list[str]:
    """Rules for a new password; an empty list means it is fine."""
    problems = []
    if len(password) < MIN_LENGTH:
        problems.append(f"Password must be at least {MIN_LENGTH} characters")
    if password.isalpha() or password.isdigit():
        problems.append("Password must mix letters with numbers or symbols")
    if username and username.lower() in password.lower():
        problems.append("Password must not contain the username")
    return problems


# made once and used when a username doesn't exist, so a login for an
# unknown user takes as long as one with a wrong password
DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
