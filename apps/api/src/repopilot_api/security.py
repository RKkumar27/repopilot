import hashlib
import hmac

_SIGNATURE_PREFIX = "sha256="


def verify_github_signature(raw_body: bytes, signature_header: str | None, secret: str) -> bool:
    """Verify a GitHub X-Hub-Signature-256 header using constant-time HMAC-SHA256.

    Fails closed when the secret is empty or the header is missing/malformed.
    """
    if not secret or not signature_header:
        return False
    if not signature_header.startswith(_SIGNATURE_PREFIX):
        return False

    provided_digest = signature_header.removeprefix(_SIGNATURE_PREFIX)
    if not provided_digest:
        return False

    expected_digest = hmac.new(
        secret.encode("utf-8"),
        msg=raw_body,
        digestmod=hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected_digest, provided_digest)
