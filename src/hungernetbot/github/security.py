import hashlib
import hmac


_PREFIX = 'sha256='


def verify_signature(secret, payload, signature):
    if not secret or not signature or not signature.startswith(_PREFIX):
        return False
    expected = hmac.new(secret.encode('utf-8'), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature[len(_PREFIX):], expected)
