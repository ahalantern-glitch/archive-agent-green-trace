import hashlib
def opaque(real_id: str) -> str:
    return "rec-" + hashlib.sha1(real_id.encode()).hexdigest()[:6]
