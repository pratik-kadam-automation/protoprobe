"""support_send.py -- send the diagnostics report to the dashboard (POST /api/support-reports of the private backend).

Only what the person has read and agreed to in the Send window is sent: the report text, the app name and the version. The dashboard address is
typed by the person (it is a private VPN address: never written into this public repository) and remembered in prefs.json; the optional support code
is never remembered. Failures come back as words. The network call is a parameter so tests never touch a network."""
import json
import re
import urllib.error
import urllib.request

PATH = "/api/support-reports"
MAX_BYTES = 200 * 1024


def endpoint(address):
    """'http://host:3000' (or 'host:3000', or with a trailing slash) -> the full URL; raises ValueError in words for an empty or odd address."""
    a = (address or "").strip().rstrip("/")
    if not a:
        raise ValueError("Type the dashboard address first (the address you open the dashboard with, for example http://<server>:3000).")
    bare = not re.match(r"^https?://", a, re.I)
    if bare:
        a = "http://" + a
        if not re.match(r"^http://[^/:]+(/|$)", a):       # no port typed: the dashboard listens on 3000
            pass
        else:
            host, _, rest = a[len("http://"):].partition("/")
            a = "http://" + host + ":3000" + ("/" + rest if rest else "")
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?(/.*)?", a):
        raise ValueError("That does not look like a web address (http://host:port).")
    if a.lower().endswith(PATH):
        a = a[: -len(PATH)]
    return a + PATH


def build(app, version, text):
    body = json.dumps({"app": app, "version": version, "text": text}).encode("utf-8")
    if len(body) > MAX_BYTES:
        raise ValueError("The report is larger than 200 KB, which the dashboard refuses. Use Help > Export diagnostics and send the file another way.")
    return body


def _post(url, body, headers, timeout=15):
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def send(address, app, version, text, code="", post=_post):
    """-> the report id the dashboard gave. Raises ValueError with a plain-words reason."""
    url, body = endpoint(address), build(app, version, text)
    headers = {"Content-Type": "application/json", "User-Agent": "ProtoProbe-diagnostics"}
    if code:
        headers["X-Support-Code"] = code
    try:
        status, reply = post(url, body, headers)
    except urllib.error.HTTPError as exc:
        reasons = {403: "The dashboard refused it: the support code is missing or wrong.",
                   413: "The dashboard refused it: the report is too large.",
                   429: "The dashboard has had too many reports from this PC in the last hour. Try again later."}
        raise ValueError(reasons.get(exc.code, f"The dashboard answered with an error ({exc.code}).")) from None
    except (urllib.error.URLError, OSError) as exc:
        raise ValueError("Could not reach the dashboard. Is the VPN connected, and is the address right? "
                         f"({getattr(exc, 'reason', exc) or exc.__class__.__name__})") from None
    try:
        return int(json.loads(reply)["id"])
    except (ValueError, KeyError, TypeError):
        raise ValueError("The dashboard answered, but not in the expected way (is this the right address?).") from None
