"""sealed.py -- a record that only the developer can open, with the fingerprint of the ProtoProbe copy that made it.

A new key for every record (X25519 + HKDF + ChaCha20-Poly1305), signed by the copy (Ed25519). ProtoProbe itself cannot open it again. The copy's private key is in
copy-key.json under locked.py. The fingerprint tells records of one copy apart; who that copy is, the developer knows from the machine ID of its licence."""
import base64
import hashlib
import json
import os

import developer_key
import locked

HEAD = "PROTOPROBE LOCKED RECORD 1\n"
COPY_FILE = "copy-key.json"
b64, unb64 = (lambda b: base64.b64encode(b).decode()), base64.b64decode


def ready():
    return bool(developer_key.PUBLIC_KEY)


def copy_key(folder):
    """This copy's signing key, made at first use."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    path = os.path.join(folder, COPY_FILE)
    try:
        return Ed25519PrivateKey.from_private_bytes(unb64(json.loads(locked.read_text(path))["key"]))
    except (OSError, ValueError, KeyError, TypeError):
        key = Ed25519PrivateKey.generate()
        os.makedirs(folder, exist_ok=True)
        locked.write_text(path, json.dumps({"key": b64(key.private_bytes_raw())}))
        return key


def fingerprint(public_raw):
    h = hashlib.sha256(public_raw).hexdigest()[:16].upper()
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def _cipher(shared, one_time, developer):
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return ChaCha20Poly1305(HKDF(SHA256(), 32, one_time + developer, b"protoprobe record 1").derive(shared))


def _signed(d):
    return json.dumps({k: v for k, v in d.items() if k != "sig"}, sort_keys=True).encode()


def seal(text, folder, machine, public=None):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
    developer, one = unb64(public or developer_key.PUBLIC_KEY), X25519PrivateKey.generate()
    key, one_raw = copy_key(folder), one.public_key().public_bytes_raw()
    d = {"machine": machine, "copy": b64(key.public_key().public_bytes_raw()), "once": b64(one_raw),
         "data": b64(_cipher(one.exchange(X25519PublicKey.from_public_bytes(developer)), one_raw, developer).encrypt(bytes(12), text.encode("utf-8"), None))}     # the key is used once
    d["sig"] = b64(key.sign(_signed(d)))
    return HEAD + json.dumps(d) + "\n"


def unseal(text, private):
    """(text, {"machine", "fingerprint"}) with the developer's X25519 private key. ValueError in words."""
    from cryptography.exceptions import InvalidSignature, InvalidTag
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    if not text.startswith(HEAD):
        raise ValueError("This is not a locked ProtoProbe record.")
    try:
        d = json.loads(text[len(HEAD):])
        copy, one = unb64(d["copy"]), unb64(d["once"])
        Ed25519PublicKey.from_public_bytes(copy).verify(unb64(d["sig"]), _signed(d))
    except (InvalidSignature, ValueError, KeyError, TypeError):
        raise ValueError("This record was changed after ProtoProbe wrote it.")
    try:
        shared = private.exchange(X25519PublicKey.from_public_bytes(one))
        out = _cipher(shared, one, private.public_key().public_bytes_raw()).decrypt(bytes(12), unb64(d["data"]), None)
    except (InvalidTag, ValueError):
        raise ValueError("This developer key does not open it: the record was made for another key.")
    return out.decode("utf-8"), {"machine": d.get("machine", ""), "fingerprint": fingerprint(copy)}
