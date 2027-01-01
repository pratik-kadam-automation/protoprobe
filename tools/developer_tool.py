"""The developer's own tool: opens the records that ProtoProbe copies lock for him. The private key stays with him, outside the repository: never commit it, never send it.

    python tools/developer_tool.py new-key --key E:\\protoprobe-developer-key.pem        once; asks for a password; best on a USB stick, with a second copy kept safe
    python tools/developer_tool.py open RECORD.txt --key E:\\protoprobe-developer-key.pem   shows which copy made it and the text, on the screen only"""
import argparse
import base64
import getpass
import gzip
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

import sealed


def new_key(path, module, password):
    if os.path.exists(path):
        raise SystemExit("%s already exists. Records already made depend on it: nothing changed." % path)
    if len(password) < 10:
        raise SystemExit("Use a password of at least 10 characters.")
    key = X25519PrivateKey.generate()
    with open(module, encoding="utf-8", newline="") as f:
        text, n = re.subn(r'PUBLIC_KEY = "[^"]*"', 'PUBLIC_KEY = "%s"' % base64.b64encode(key.public_key().public_bytes_raw()).decode(), f.read())
    assert n == 1, "PUBLIC_KEY line not found"
    with open(path, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(password.encode())))
    with open(module, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def open_record(record, path, password):
    with open(path, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password.encode())
    with open(record, "rb") as f:
        raw = f.read()
    return sealed.unseal((gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("utf-8"), key)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("new-key", "open"):
        s = sub.add_parser(name)
        if name == "open":
            s.add_argument("record")
        s.add_argument("--key", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "new-key":
        password = getpass.getpass("Password for the developer key: ")
        if password != getpass.getpass("Again: "):
            raise SystemExit("The two do not match.")
        new_key(a.key, os.path.join(ROOT, "developer_key.py"), password)
        print("Private key: %s\nKeep a second copy somewhere safe: without it no record can be opened. The public half is in developer_key.py." % a.key)
        return
    try:
        text, who = open_record(a.record, a.key, getpass.getpass("Password of the developer key: "))
    except ValueError as exc:
        raise SystemExit(str(exc))
    print("Made by copy %s on machine %s\n\n%s" % (who["fingerprint"], who["machine"], text))


if __name__ == "__main__":
    main()
