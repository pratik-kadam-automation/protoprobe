"""The owner's signing tool. The private key stays on the owner's PC, outside the repository: never commit it, never send it.

    python tools/licence_tool.py new-key                                   once: makes the key pair, puts the public half in licence_key.py
    python tools/licence_tool.py sign this --days 0 --admin                this PC: written straight into ProtoProbe's folder
    python tools/licence_tool.py sign MACHINE-ID --name ela --days 90      another PC: send them the file. --days 0 = no end date"""
import argparse
import base64
import datetime
import getpass
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import lease

DEFAULT_KEY = os.path.join(os.path.expanduser("~"), "protoprobe-signing-key.pem")


def new_key(path, key_module, password):
    if os.path.exists(path):
        raise SystemExit("%s already exists. Licences already issued depend on it: nothing changed." % path)
    key = Ed25519PrivateKey.generate()
    enc = serialization.BestAvailableEncryption(password.encode()) if password else serialization.NoEncryption()
    with open(path, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, enc))
    public = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
    with open(key_module, encoding="utf-8", newline="") as f:
        text = f.read()
    text, n = re.subn(r'PUBLIC_KEY = "[^"]*"', 'PUBLIC_KEY = "%s"' % public, text)
    assert n == 1, "PUBLIC_KEY line not found"
    with open(key_module, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return public


def sign(path, password, machine, name, days, today=None, admin=False):
    if not re.fullmatch(r"[0-9A-F]{4}(-[0-9A-F]{4}){3}", machine.upper()):
        raise SystemExit("A machine ID looks like 1A2B-3C4D-5E6F-7A8B.")
    with open(path, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password.encode() if password else None)
    today = today or datetime.date.today()
    data = {"machine": machine.upper(), "name": name, "issued": today.isoformat(), "expires": (today + datetime.timedelta(days=days)).isoformat() if days else ""}
    if admin:
        data["admin"] = True                  # may take screenshots
    return {"licence": data, "sig": base64.b64encode(key.sign(lease.canonical(data).encode("utf-8"))).decode()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", default=DEFAULT_KEY)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("new-key")
    s = sub.add_parser("sign")
    s.add_argument("machine")
    s.add_argument("--name", default="")
    s.add_argument("--days", type=int, default=90)
    s.add_argument("--out")
    s.add_argument("--admin", action="store_true", help="your own PC only: screenshots and screen sharing stay allowed")
    a = ap.parse_args(argv)
    if a.cmd == "new-key":
        password = getpass.getpass("Password for the new key (Enter for none): ")
        if password != getpass.getpass("Again: "):
            raise SystemExit("The two do not match.")
        new_key(a.key, os.path.join(ROOT, "licence_key.py"), password)
        print("Private key: %s\nBack it up somewhere safe. Public key written to licence_key.py: copies built from it now ask for a licence after the trial." % a.key)
        return
    here = a.machine.lower() == "this"
    if here:
        import app_licence
        import workspace
        a.machine = app_licence.machine_id()
        a.out = a.out or os.path.join(os.path.dirname(workspace.default_path()), app_licence.LICENCE_FILE)
        os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.key, "rb") as f:
        locked = b"ENCRYPTED" in f.read()
    result = sign(a.key, getpass.getpass("Key password: ") if locked else "", a.machine, a.name, a.days, admin=a.admin)
    out = a.out or "licence-%s.json" % a.machine.upper()
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print("Wrote %s (%s)" % (os.path.abspath(out), "until " + result["licence"]["expires"] if a.days else "no end date"))


if __name__ == "__main__":
    main()
