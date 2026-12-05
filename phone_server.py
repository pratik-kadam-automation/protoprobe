"""phone_server.py -- the phone page. A tiny web server on THIS laptop that the site engineer's phone opens (scan the QR code or type the address) to send photos, video, voice
notes and short answers straight into the visit folder, and to stamp events with the laptop's clock. Nothing leaves the local network: the phone talks to the laptop only (same
Wi-Fi, the phone's hotspot, or the laptop's hotspot), and the laptop can stay on its VPN as it is. It never serves files back, needs the random token in the address, refuses
clients that are not on a private network, caps file sizes, and stops when the person presses Stop or closes ProtoProbe. The checklist logic stays in guided.py."""
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import guided

LABELS = [("hmi_running", "HMI while the machine runs"), ("hmi_stopped", "HMI after it stops"), ("alarm", "Alarm list / alarm screen"),
          ("nameplate", "Nameplate or PLC label"), ("drawing", "Electrical drawing page"), ("machine", "Machine, sensors, lamp, buttons"), ("voice", "Operator voice note"),
          ("other", "Something else")]
WANTED = [("hmi_running", "a photo of the HMI while the machine runs"), ("hmi_stopped", "a photo of the HMI right after it stops"),
          ("alarm", "the alarm list or an alarm screen"), ("nameplate", "the nameplate or PLC label")]
MAX_FILE_MB = 1024
MAX_NOTE = 20000


def is_private(host):
    """Only phones on this laptop's own network (private, link-local or loopback addresses) may use the page."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def drain(rfile, length, limit=64 * 1024 * 1024):
    left = min(max(length, 0), limit)
    while left > 0:
        chunk = rfile.read(min(1 << 20, left))
        if not chunk:
            break
        left -= len(chunk)


def clean_label(label):
    key = re.sub(r"[^a-z_]", "", str(label or "").lower())
    return key if key in dict(LABELS) else "other"


def lan_urls(adapters, port, token):
    """Addresses the phone could type, best first (home / office ranges before odd ones). adapters: [(ip, mask)] from netcheck.local_adapters()."""
    ips = []
    for ip, _mask in adapters or []:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_private and not a.is_link_local and not a.is_loopback:
            ips.append(ip)
    ips.sort(key=lambda s: (0 if s.startswith("192.168.") else 1 if s.startswith("10.") else 2, s))
    return [f"http://{ip}:{port}/?t={token}" for ip in ips]


def wanted_now(counts):
    return [text for key, text in WANTED if not counts.get(key)]


class PhoneServer:
    def __init__(self, folder_fn, on_file=None, on_event=None, token=None, port=0, host="0.0.0.0", allow=is_private, max_file_mb=MAX_FILE_MB, now=time.time):
        self.folder_fn, self.on_file, self.on_event = folder_fn, on_file or (lambda *a: None), on_event or (lambda *a: None)
        self.token = token or secrets.token_urlsafe(9)
        self.host, self.port, self.allow, self.max_bytes, self.now = host, port, allow, int(max_file_mb * 1024 * 1024), now
        self.counts, self.kinds, self.events = {}, {}, []
        self._httpd = None
        self._lock = threading.Lock()

    # ---- life -------------------------------------------------------------------------------------------------------
    def start(self):
        srv = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "ProtoProbePhone"

            def log_message(self, *a):
                return

            def _ok(self):
                host = self.client_address[0]
                if not srv.allow(host):
                    self._send(403, {"error": "This page only works on the laptop's own network."})
                    return None
                q = parse_qs(urlparse(self.path).query)
                if not hmac.compare_digest(str((q.get("t") or [""])[0]), srv.token):
                    self._send(403, {"error": "Wrong or missing code. Scan the QR code on the laptop again."})
                    return None
                return q

            def _send(self, code, obj=None, html=None):
                body = (html if html is not None else json.dumps(obj)).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8" if html is not None else "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urlparse(self.path).path
                if path not in ("/", "/api/status") or self._ok() is None:
                    if path not in ("/", "/api/status"):
                        self._send(404, {"error": "not found"})
                    return
                if path == "/":
                    self._send(200, html=PAGE)
                else:
                    self._send(200, srv.status())

            def do_POST(self):
                q = self._ok()
                if q is None:
                    return
                path = urlparse(self.path).path
                try:
                    length = int(self.headers.get("Content-Length", "-1"))
                except ValueError:
                    length = -1
                if length < 0:
                    self._send(411, {"error": "length required"})
                    return
                if path == "/api/file":
                    code, obj = srv.receive_file(self.rfile, length, (q.get("label") or [""])[0], (q.get("name") or [""])[0])
                elif path in ("/api/note", "/api/event"):
                    if length > MAX_NOTE:
                        self.rfile.read(min(length, 1 << 20))
                        self._send(413, {"error": "too long"})
                        return
                    try:
                        data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                    except ValueError:
                        data = {}
                    code, obj = srv.receive_note(data) if path == "/api/note" else srv.receive_event(data)
                else:
                    self.rfile.read(min(length, 1 << 20))
                    code, obj = 404, {"error": "not found"}
                self._send(code, obj)

        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self._httpd.daemon_threads = True
        self.port = self._httpd.server_address[1]
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        return self.port

    def running(self):
        return self._httpd is not None

    def stop(self):
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None

    # ---- what the phone sends ------------------------------------------------------------------------------------------------
    def status(self):
        with self._lock:
            return {"visit": os.path.basename(os.path.dirname(self.folder_fn() or "")) or "", "kinds": dict(self.kinds), "labels": dict(self.counts),
                    "wanted": wanted_now(self.counts), "events": self.events[-8:], "labels_list": LABELS}

    def receive_file(self, rfile, length, label, name):
        root = self.folder_fn()
        if not root:
            return 409, {"error": "The laptop has no visit folder yet. On the laptop open Guided checklist > Photos and press Create folders."}
        if length <= 0 or length > self.max_bytes:
            drain(rfile, length)                                    # read it off so the phone sees our message, not a dropped connection
            return 413, {"error": f"File too big (limit {self.max_bytes // (1024 * 1024)} MB). Record at 720p / 30 fps or a shorter clip."}
        label = clean_label(label)
        base = guided.safe_name(os.path.basename(name or "")) or "file"
        kind = guided.file_kind(base)
        folder = os.path.join(root, kind)
        try:
            os.makedirs(folder, exist_ok=True)
            stamp = time.strftime("%H%M%S", time.localtime(self.now()))
            stem, ext = os.path.splitext(f"{label}_{stamp}_{base}")
            dest, n = os.path.join(folder, stem + ext), 2
            while os.path.exists(dest):
                dest, n = os.path.join(folder, f"{stem}_{n}{ext}"), n + 1
            part, got = dest + ".part", 0
            with open(part, "wb") as f:
                while got < length:
                    chunk = rfile.read(min(1 << 20, length - got))
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
            if got != length:
                os.remove(part)
                return 400, {"error": "The upload was cut off. Try again."}
            os.replace(part, dest)
        except OSError as exc:
            return 500, {"error": f"Could not save on the laptop: {exc}"}
        with self._lock:
            self.counts[label] = self.counts.get(label, 0) + 1
            self.kinds[kind] = self.kinds.get(kind, 0) + 1
        self.on_file(dest, kind, label, length)
        return 200, {"saved": os.path.basename(dest), "kind": kind}

    def receive_note(self, data):
        root = self.folder_fn()
        text = str(data.get("text") or "").strip()
        if not root:
            return 409, {"error": "The laptop has no visit folder yet."}
        if not text:
            return 400, {"error": "Nothing to save."}
        label = clean_label(data.get("label"))
        folder = os.path.join(root, "logs")
        try:
            os.makedirs(folder, exist_ok=True)
            stem = f"note_{label}_{time.strftime('%H%M%S', time.localtime(self.now()))}"
            dest, n = os.path.join(folder, stem + ".txt"), 2
            while os.path.exists(dest):
                dest, n = os.path.join(folder, f"{stem}_{n}.txt"), n + 1
            with open(dest, "w", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError as exc:
            return 500, {"error": f"Could not save on the laptop: {exc}"}
        with self._lock:
            self.kinds["logs"] = self.kinds.get("logs", 0) + 1
        self.on_file(dest, "logs", label, len(text))
        return 200, {"saved": os.path.basename(dest)}

    def receive_event(self, data):
        what = str(data.get("what") or "")
        if what not in guided.EVENT_BUTTONS:
            return 400, {"error": "unknown event"}
        note = str(data.get("note") or "")[:200]
        with self._lock:
            self.events.append({"clock": time.strftime("%H:%M:%S", time.localtime(self.now())), "what": what})
        self.on_event(what, note)
        return 200, {"ok": True}


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ProtoProbe phone page</title><style>
body{font-family:system-ui,sans-serif;margin:0;padding:14px;background:#10151c;color:#e8edf3}
h1{font-size:20px;margin:4px 0 10px} h2{font-size:15px;margin:18px 0 6px;color:#9fb0c3}
select,textarea,button,label.btn{width:100%;box-sizing:border-box;font-size:17px;padding:14px;margin:5px 0;border-radius:10px;border:1px solid #33425a;background:#1b2431;color:#e8edf3}
label.btn{display:block;text-align:center;background:#f2a900;color:#111;font-weight:600;border:0} input[type=file]{display:none}
.row{display:flex;gap:8px;flex-wrap:wrap} .row button{width:auto;flex:1 1 40%}
#need{background:#2a2412;border:1px solid #6b5a1c;border-radius:10px;padding:10px;display:none} #log div{font-size:14px;padding:3px 0;color:#9fb0c3}
.ok{color:#5fd38d} .bad{color:#ff7b72} progress{width:100%}
</style></head><body>
<h1>ProtoProbe: phone page</h1>
<div id="where" style="color:#9fb0c3;font-size:14px">Files go to the laptop only.</div>
<h2>1. What are you sending?</h2><select id="label"></select>
<h2>2. Take or choose</h2>
<label class="btn">Take a photo<input type="file" accept="image/*" capture="environment" multiple data-go></label>
<label class="btn">Record a short video (720p, under 1 min)<input type="file" accept="video/*" capture="environment" data-go></label>
<label class="btn">Record a voice note<input type="file" accept="audio/*" capture data-go></label>
<label class="btn" style="background:#2b3a52;color:#e8edf3">Choose existing files<input type="file" multiple data-go></label>
<progress id="bar" max="100" value="0" style="display:none"></progress><div id="msg"></div>
<h2>3. Machine events (stamped with the laptop clock)</h2><div class="row" id="events"></div>
<h2>4. A short note or answer</h2><textarea id="note" rows="3" placeholder="For example: alarm 12 means the guard door is open"></textarea>
<button id="sendnote">Send note</button>
<h2>Still needed</h2><div id="need"></div><h2>Sent so far</h2><div id="log"></div>
<script>
var T=new URLSearchParams(location.search).get("t")||"";
function $(i){return document.getElementById(i)}
function say(t,c){var m=$("msg");m.textContent=t;m.className=c||""}
function api(path,opts){return fetch(path+(path.indexOf("?")<0?"?":"&")+"t="+encodeURIComponent(T),opts).then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||"error");return j})})}
function refresh(){api("/api/status").then(function(s){
 var sel=$("label");if(!sel.options.length){s.labels_list.forEach(function(l){var o=document.createElement("option");o.value=l[0];o.textContent=l[1];sel.appendChild(o)});
  ["Stop","Restart","Product change","Tool change","Alarm","Shift start","Shift end"].forEach(function(w){var b=document.createElement("button");b.textContent=w;b.onclick=function(){api("/api/event",{method:"POST",body:JSON.stringify({what:w})}).then(function(){say(w+" logged","ok");refresh()}).catch(function(e){say(e.message,"bad")})};$("events").appendChild(b)})}
 $("where").textContent="Visit: "+(s.visit||"(no folder yet on the laptop)");
 var n=$("need");n.style.display=s.wanted.length?"block":"none";n.textContent=s.wanted.length?"Still needed: "+s.wanted.join("; "):"";
 var l=$("log");l.innerHTML="";Object.keys(s.kinds).forEach(function(k){var d=document.createElement("div");d.textContent=s.kinds[k]+" "+k;l.appendChild(d)});
 s.events.forEach(function(e){var d=document.createElement("div");d.textContent=e.clock+"  "+e.what;l.appendChild(d)})}).catch(function(e){say(e.message,"bad")})}
function send(files,i){if(i>=files.length){$("bar").style.display="none";refresh();return}
 var f=files[i],x=new XMLHttpRequest();$("bar").style.display="block";$("bar").value=0;
 x.open("POST","/api/file?t="+encodeURIComponent(T)+"&label="+encodeURIComponent($("label").value)+"&name="+encodeURIComponent(f.name||"file"));
 x.upload.onprogress=function(e){if(e.lengthComputable)$("bar").value=100*e.loaded/e.total};
 x.onload=function(){var j={};try{j=JSON.parse(x.responseText)}catch(_){}
  if(x.status==200){say("Sent "+(i+1)+" of "+files.length+": "+f.name,"ok")}else{say((j.error||"Failed")+" ("+f.name+")","bad")}send(files,i+1)};
 x.onerror=function(){say("Lost the connection to the laptop","bad");send(files,i+1)};x.send(f)}
document.querySelectorAll("[data-go]").forEach(function(inp){inp.onchange=function(){if(inp.files.length)send(Array.prototype.slice.call(inp.files),0);inp.value=""}});
$("sendnote").onclick=function(){var t=$("note").value.trim();if(!t)return;
 api("/api/note",{method:"POST",body:JSON.stringify({text:t,label:$("label").value})}).then(function(){$("note").value="";say("Note sent","ok");refresh()}).catch(function(e){say(e.message,"bad")})};
refresh();setInterval(refresh,6000);
</script></body></html>
"""
