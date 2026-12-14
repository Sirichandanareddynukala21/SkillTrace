"""Member accounts and sign-in."""
import hashlib
import hmac
import os
import time

TOKEN_LIFETIME_SECONDS = 3600
PBKDF2_ROUNDS = 200_000


def hash_password(plain: str) -> str:
    """Return salt and digest, so the plain text is never kept."""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", plain.encode(), salt, PBKDF2_ROUNDS)
    return salt.hex() + ":" + digest.hex()


def verify_password(plain: str, stored: str) -> bool:
    """Recompute the digest with the stored salt and compare in constant time."""
    salt_hex, digest_hex = stored.split(":")
    digest = hashlib.pbkdf2_hmac("sha256", plain.encode(), bytes.fromhex(salt_hex), PBKDF2_ROUNDS)
    return hmac.compare_digest(digest.hex(), digest_hex)


def create_session_token(member_id: int, signing_key: bytes) -> str:
    """Sign the member id together with the moment it was issued."""
    issued_at = int(time.time())
    body = f"{member_id}.{issued_at}"
    signature = hmac.new(signing_key, body.encode(), "sha256").hexdigest()
    return f"{body}.{signature}"


def read_session_token(token: str, signing_key: bytes) -> int | None:
    """Return the member id, or None if the token is forged or older than one hour."""
    member_id, issued_at, signature = token.split(".")
    expected = hmac.new(signing_key, f"{member_id}.{issued_at}".encode(), "sha256").hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    if time.time() - int(issued_at) > TOKEN_LIFETIME_SECONDS:
        return None
    return int(member_id)


def require_role(member: dict, role: str) -> None:
    """Stop the request unless the member holds the given role."""
    if role not in member.get("roles", []):
        raise PermissionError(f"This action needs the {role} role")
