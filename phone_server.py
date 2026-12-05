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
import interview

LABELS = [("hmi_running", "HMI while the machine runs"), ("hmi_stopped", "HMI after it stops"), ("alarm", "Alarm list / alarm screen"),
          ("nameplate", "Nameplate or PLC label"), ("drawing", "Electrical drawing page"), ("machine", "Machine, sensors, lamp, buttons"), ("voice", "Operator voice note"),
          ("video_running", "Video: machine running"), ("video_stopped", "Video: machine stopping, HMI visible"), ("program", "Ladder program / tag list / register file"),
          ("logbook", "Production log book or counter-reset page"), ("voice_running", "Operator: what running means"), ("voice_output", "Operator: what it makes, what counts as a piece"),
          ("voice_depends", "Operator: what it depends on"), ("voice_stops", "Operator: what makes it stop, alarms"), ("voice_reset", "Operator: when counters reset"),
          ("other", "Something else")]
WANTED = [("hmi_running", "a photo of the HMI while the machine runs"), ("hmi_stopped", "a photo of the HMI right after it stops"),
          ("alarm", "the alarm list or an alarm screen"), ("nameplate", "the nameplate or PLC label")]
MAX_FILE_MB = 1024
MAX_NOTE = 20000
MAX_CLOCK_SKEW_S = 3 * 24 * 3600      # a capture time further than this from the laptop's now is ignored (a phone with a wrong date)
CLOCK_LOG = "phone-clock.csv"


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
    def __init__(self, folder_fn, on_file=None, on_event=None, token=None, port=0, host="0.0.0.0", allow=is_private, max_file_mb=MAX_FILE_MB, now=time.time, skipped_fn=None):
        self.folder_fn, self.on_file, self.on_event = folder_fn, on_file or (lambda *a: None), on_event or (lambda *a: None)
        self.token = token or secrets.token_urlsafe(9)
        self.host, self.port, self.allow, self.max_bytes, self.now = host, port, allow, int(max_file_mb * 1024 * 1024), now
        self.counts, self.kinds, self.events = {}, {}, []
        self.skipped_fn = skipped_fn or (lambda: {})
        self.last_contact = None                 # laptop time of the last request from a phone
        self._seen = {}                          # visit folder -> {client id: saved name}: a resent upload (the answer was lost) is not saved twice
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
                srv.last_contact = srv.now()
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
                if path not in ("/", "/api/status", "/api/time") or self._ok() is None:
                    if path not in ("/", "/api/status", "/api/time"):
                        self._send(404, {"error": "not found"})
                    return
                if path == "/":
                    self._send(200, html=PAGE)
                elif path == "/api/time":
                    self._send(200, {"ms": int(srv.now() * 1000)})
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
                meta = {k: (q.get(k) or [""])[0] for k in ("cid", "captured", "offset")}
                if path == "/api/file":
                    code, obj = srv.receive_file(self.rfile, length, (q.get("label") or [""])[0], (q.get("name") or [""])[0], meta)
                elif path in ("/api/note", "/api/event"):
                    if length > MAX_NOTE:
                        self.rfile.read(min(length, 1 << 20))
                        self._send(413, {"error": "too long"})
                        return
                    try:
                        data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                    except ValueError:
                        data = {}
                    meta = {k: data.get(k, meta.get(k, "")) for k in ("cid", "captured", "offset")}
                    code, obj = srv.receive_note(data, meta) if path == "/api/note" else srv.receive_event(data, meta)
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
        root = self.folder_fn() or ""
        cov = interview.coverage(root)
        with self._lock:
            return {"visit": os.path.basename(os.path.dirname(root)) or "", "kinds": dict(self.kinds), "labels": dict(self.counts),
                    "wanted": wanted_now(cov), "events": self.events[-8:], "labels_list": LABELS, "now_ms": int(self.now() * 1000),
                    "interview": interview.phone_list(cov, self.skipped_fn())}

    # ---- the capture time: the phone may have been out of reach, so a file is stamped with WHEN IT WAS TAKEN (the laptop's clock, by the offset the phone measured), not when it arrived
    def captured_at(self, meta):
        """(laptop time of the capture in seconds, offset age note). Falls back to now when the phone sent nothing usable or the time is far from now."""
        now = self.now()
        try:
            t = (float(meta.get("captured")) + float(meta.get("offset") or 0)) / 1000.0
        except (TypeError, ValueError):
            return now, False
        if not (now - MAX_CLOCK_SKEW_S <= t <= now + 60):
            return now, False
        return t, True

    def _cid_known(self, root, cid):
        """The saved name for a client id already received in this visit folder (read once from the clock log), else None."""
        if not cid:
            return None
        seen = self._seen.get(root)
        if seen is None:
            seen = self._seen[root] = {}
            try:
                with open(os.path.join(root, "logs", CLOCK_LOG), "r", encoding="utf-8") as f:
                    for line in f.read().splitlines()[1:]:
                        parts = line.split(",")
                        if len(parts) >= 7 and parts[6]:
                            seen[parts[6]] = parts[0]
            except OSError:
                pass
        return seen.get(cid)

    def _log_clock(self, root, saved, meta, t, ok):
        """One line per item: what was saved, when it was taken (laptop clock), the phone's own time, the offset, when it arrived, how late, the client id."""
        try:
            folder = os.path.join(root, "logs")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, CLOCK_LOG)
            new = not os.path.exists(path)
            now = self.now()
            with open(path, "a", encoding="utf-8") as f:
                if new:
                    f.write("saved_as,taken_laptop_time,taken_phone_ms,offset_ms,arrived_laptop_time,late_seconds,client_id,time_from_phone\n")
                iso = lambda x: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(x))
                cid = re.sub(r"[^A-Za-z0-9_-]", "", str(meta.get("cid") or ""))[:40]
                f.write(f"{saved.replace(',', '_')},{iso(t)},{str(meta.get('captured') or '').replace(',', '')},{str(meta.get('offset') or '').replace(',', '')},{iso(now)},{max(0, int(now - t))},{cid},{'yes' if ok else 'no'}\n")
            if cid:
                self._seen.setdefault(root, {})[cid] = saved
        except OSError:
            pass

    def receive_file(self, rfile, length, label, name, meta=None):
        meta = meta or {}
        root = self.folder_fn()
        if not root:
            drain(rfile, length)
            return 409, {"error": "The laptop has no visit folder yet. On the laptop open Guided checklist > Photos and press Create folders."}
        dup = self._cid_known(root, re.sub(r"[^A-Za-z0-9_-]", "", str(meta.get("cid") or ""))[:40])
        if dup:
            drain(rfile, length)                                    # the same upload again (the answer was lost): already saved, say so
            return 200, {"saved": dup, "kind": guided.file_kind(dup), "again": True}
        if length <= 0 or length > self.max_bytes:
            drain(rfile, length)                                    # read it off so the phone sees our message, not a dropped connection
            return 413, {"error": f"File too big (limit {self.max_bytes // (1024 * 1024)} MB). Record at 720p / 30 fps or a shorter clip."}
        label = clean_label(label)
        base = guided.safe_name(os.path.basename(name or "")) or "file"
        kind = guided.file_kind(base)
        folder = os.path.join(root, kind)
        t, from_phone = self.captured_at(meta)
        try:
            os.makedirs(folder, exist_ok=True)
            stamp = time.strftime("%H%M%S", time.localtime(t))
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
        self._log_clock(root, os.path.basename(dest), meta, t, from_phone)
        with self._lock:
            self.counts[label] = self.counts.get(label, 0) + 1
            self.kinds[kind] = self.kinds.get(kind, 0) + 1
        self.on_file(dest, kind, label, length)
        return 200, {"saved": os.path.basename(dest), "kind": kind}

    def receive_note(self, data, meta=None):
        meta = meta or {}
        root = self.folder_fn()
        text = str(data.get("text") or "").strip()
        if not root:
            return 409, {"error": "The laptop has no visit folder yet."}
        if not text:
            return 400, {"error": "Nothing to save."}
        dup = self._cid_known(root, re.sub(r"[^A-Za-z0-9_-]", "", str(meta.get("cid") or ""))[:40])
        if dup:
            return 200, {"saved": dup, "again": True}
        label = clean_label(data.get("label"))
        folder = os.path.join(root, "logs")
        t, from_phone = self.captured_at(meta)
        try:
            os.makedirs(folder, exist_ok=True)
            stem = f"note_{label}_{time.strftime('%H%M%S', time.localtime(t))}"
            dest, n = os.path.join(folder, stem + ".txt"), 2
            while os.path.exists(dest):
                dest, n = os.path.join(folder, f"{stem}_{n}.txt"), n + 1
            with open(dest, "w", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError as exc:
            return 500, {"error": f"Could not save on the laptop: {exc}"}
        self._log_clock(root, os.path.basename(dest), meta, t, from_phone)
        with self._lock:
            self.kinds["logs"] = self.kinds.get("logs", 0) + 1
        self.on_file(dest, "logs", label, len(text))
        return 200, {"saved": os.path.basename(dest)}

    def receive_event(self, data, meta=None):
        meta = meta or {}
        what = str(data.get("what") or "")
        if what not in guided.EVENT_BUTTONS:
            return 400, {"error": "unknown event"}
        note = str(data.get("note") or "")[:200]
        root = self.folder_fn()
        cid = re.sub(r"[^A-Za-z0-9_-]", "", str(meta.get("cid") or ""))[:40]
        if root and self._cid_known(root, cid):
            return 200, {"ok": True, "again": True}
        t, from_phone = self.captured_at(meta)
        with self._lock:
            self.events.append({"clock": time.strftime("%H:%M:%S", time.localtime(t)), "what": what})
        if root:
            self._log_clock(root, f"event:{what}", meta, t, from_phone)
        self.on_event(what, note, t)
        return 200, {"ok": True}


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ProtoProbe phone page</title><style>
body{font-family:system-ui,sans-serif;margin:0;padding:14px;background:#10151c;color:#e8edf3}
h1{font-size:20px;margin:4px 0 8px} h2{font-size:15px;margin:18px 0 6px;color:#9fb0c3}
select,textarea,button,label.btn{width:100%;box-sizing:border-box;font-size:17px;padding:14px;margin:5px 0;border-radius:10px;border:1px solid #33425a;background:#1b2431;color:#e8edf3}
label.btn{display:block;text-align:center;background:#f2a900;color:#111;font-weight:600;border:0} input[type=file]{display:none}
.row{display:flex;gap:8px;flex-wrap:wrap} .row button{width:auto;flex:1 1 40%}
#link{border-radius:10px;padding:10px;font-size:15px;margin:6px 0} .on{background:#10301f;border:1px solid #2c7a4b} .off{background:#35210f;border:1px solid #a35f1c}
.task{background:#161e29;border:1px solid #2a3a50;border-radius:10px;padding:10px;margin:8px 0} .task.have{opacity:.55} .task b{font-size:16px}
.task .ask{font-size:14px;color:#c4d0de;margin:4px 0 8px} .grp{font-size:13px;color:#9fb0c3;margin-top:14px}
.wait{font-size:14px;padding:6px 0;border-bottom:1px solid #26344a} .wait button{width:auto;padding:4px 10px;font-size:13px;margin:0 0 0 8px}
#log div{font-size:14px;padding:3px 0;color:#9fb0c3} .ok{color:#5fd38d} .bad{color:#ff7b72} progress{width:100%}
</style></head><body>
<h1>ProtoProbe: phone page</h1>
<div id="link" class="off">Connecting to the laptop...</div>
<div id="where" style="color:#9fb0c3;font-size:14px">Files go to the laptop only.</div>
<div style="color:#9fb0c3;font-size:13px;margin-top:4px">Keep this page open while you walk around. Anything you record is kept on this phone and goes to the laptop by itself as soon as it is in reach again.</div>
<h2>Still to collect</h2><div id="tasks"></div>
<h2>Something else</h2><select id="label"></select>
<label class="btn">Take a photo<input type="file" accept="image/*" capture="environment" multiple data-go></label>
<label class="btn">Record a video (720p)<input type="file" accept="video/*" capture="environment" data-go></label>
<label class="btn">Record a voice note<input type="file" accept="audio/*" capture data-go></label>
<label class="btn" style="background:#2b3a52;color:#e8edf3">Choose existing files<input type="file" multiple data-go></label>
<progress id="bar" max="100" value="0" style="display:none"></progress><div id="msg"></div>
<h2>Waiting on this phone</h2><div id="waiting" style="font-size:14px;color:#9fb0c3">Nothing waiting.</div>
<h2>Machine events (stamped with the time they are pressed)</h2><div class="row" id="events"></div>
<h2>A short note or answer</h2><textarea id="note" rows="3" placeholder="For example: alarm 12 means the guard door is open"></textarea>
<button id="sendnote">Send note</button>
<h2>Sent so far</h2><div id="log"></div>
<input type="file" id="pick" style="display:none">
<script>
var T=new URLSearchParams(location.search).get("t")||"";
function $(i){return document.getElementById(i)}
function say(t,c){var m=$("msg");m.textContent=t;m.className=c||""}
function q(p){return p+(p.indexOf("?")<0?"?":"&")+"t="+encodeURIComponent(T)}
function api(path,opts){return fetch(q(path),opts).then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||("Error "+r.status));return j})})}
var offset=null,offsetAt=0,online=false,DB=null,mem=[],busy=false,status=null;
try{var o=JSON.parse(localStorage.getItem("pp_off")||"null");if(o&&o.t===T){offset=o.v;offsetAt=o.at}}catch(e){}
/* ---- the queue: everything is saved on THIS phone first (IndexedDB; memory if the browser refuses), then sent; it stays until the laptop says it has it ---- */
function idb(){return new Promise(function(res){if(DB!==null)return res(DB||null);
 try{var r=indexedDB.open("pp-phone",1);r.onupgradeneeded=function(){r.result.createObjectStore("q",{keyPath:"id"})};r.onsuccess=function(){DB=r.result;res(DB)};r.onerror=function(){DB=false;res(null)}}catch(e){DB=false;res(null)}})}
function put(it){return idb().then(function(d){if(!d){mem.push(it);return}return new Promise(function(res){var t=d.transaction("q","readwrite");t.objectStore("q").put(it);t.oncomplete=res;t.onerror=function(){mem.push(it);res()}})})}
function del(id){mem=mem.filter(function(x){return x.id!==id});return idb().then(function(d){if(!d)return;return new Promise(function(res){var t=d.transaction("q","readwrite");t.objectStore("q").delete(id);t.oncomplete=res;t.onerror=res})})}
function all(){return idb().then(function(d){if(!d)return mem.slice();return new Promise(function(res){var t=d.transaction("q","readonly"),r=t.objectStore("q").getAll();r.onsuccess=function(){res(r.result.concat(mem).sort(function(a,b){return a.captured-b.captured}))};r.onerror=function(){res(mem.slice())}})})}
function cid(){return "c"+Date.now().toString(36)+Math.random().toString(36).slice(2,8)}
function add(it){it.id=cid();it.captured=Date.now();it.offset=offset;return put(it).then(function(){showWaiting();pump()})}
function showWaiting(){all().then(function(L){var w=$("waiting");
 if(!L.length){w.textContent="Nothing waiting.";return}
 w.innerHTML="";L.forEach(function(it){var d=document.createElement("div");d.className="wait";
  var kb=it.blob?Math.round(it.blob.size/1024)+" KB":"";
  d.textContent=(it.type==="file"?it.name:it.type==="note"?"note":"event "+it.what)+" "+kb+(it.err?"  - "+it.err:"");
  if(it.err||true){var b=document.createElement("button");b.textContent="discard";b.onclick=function(){if(confirm("Throw this away without sending it?"))del(it.id).then(showWaiting)};d.appendChild(b)}
  w.appendChild(d)})})}
function link(on,text){online=on;var l=$("link");l.className=on?"on":"off";l.textContent=text}
/* ---- the clock: how far this phone's clock is from the laptop's, measured when they can talk; each capture carries the offset valid when it was taken ---- */
function sync(){var a=Date.now();return api("/api/time").then(function(j){var b=Date.now();offset=Math.round(j.ms-(a+b)/2);offsetAt=b;
 try{localStorage.setItem("pp_off",JSON.stringify({t:T,v:offset,at:offsetAt}))}catch(e){}return true})}
function send(it){return new Promise(function(res){
 var base=q(it.type==="file"?"/api/file":it.type==="note"?"/api/note":"/api/event"),
  extra="&cid="+encodeURIComponent(it.id)+"&captured="+it.captured+"&offset="+(it.offset==null?"":it.offset),x=new XMLHttpRequest();
 if(it.type==="file"){x.open("POST",base+extra+"&label="+encodeURIComponent(it.label)+"&name="+encodeURIComponent(it.name||"file"));
  x.upload.onprogress=function(e){if(e.lengthComputable){$("bar").style.display="block";$("bar").value=100*e.loaded/e.total}}}
 else x.open("POST",base+extra);
 x.timeout=it.type==="file"?600000:20000;
 x.onload=function(){$("bar").style.display="none";var j={};try{j=JSON.parse(x.responseText)}catch(_){}
  if(x.status===200)res({ok:true});
  else if(x.status===409||x.status>=500)res({retry:true,err:j.error||"the laptop is not ready"});
  else res({fatal:true,err:j.error||("Refused ("+x.status+")")})};
 x.onerror=x.ontimeout=function(){$("bar").style.display="none";res({retry:true,err:"no answer from the laptop"})};
 x.send(it.type==="file"?it.blob:JSON.stringify({text:it.text,label:it.label,what:it.what,note:it.note,cid:it.id,captured:it.captured,offset:it.offset}))})}
function pump(){if(busy)return;busy=true;
 (function next(){all().then(function(L){var it=L.filter(function(x){return !x.fatal})[0];
  if(!it){busy=false;showWaiting();return}
  send(it).then(function(r){
   if(r.ok){del(it.id).then(function(){say("Sent: "+(it.name||it.type),"ok");next()});return}
   if(r.retry){it.err=r.err;put(it).then(function(){link(false,"Laptop out of reach. "+L.length+" waiting on this phone; they go by themselves when it is back.");busy=false;showWaiting()});return}
   it.fatal=true;it.err=r.err;put(it).then(function(){say(r.err+" ("+(it.name||it.type)+")","bad");next()})})})})()}
function grab(files,label){Array.prototype.forEach.call(files,function(f){add({type:"file",label:label,name:f.name||"file",blob:f})});say("Saved on this phone: "+files.length+" file(s). Sending...","ok")}
/* ---- the list of what is still missing, from the laptop (kept as it was while out of reach) ---- */
function drawTasks(s){var box=$("tasks"),g="";box.innerHTML="";var any=false;
 (s.interview||[]).forEach(function(t){if(t.state==="skipped")return;any=true;
  if(t.group!==g){g=t.group;var h=document.createElement("div");h.className="grp";h.textContent=g;box.appendChild(h)}
  var d=document.createElement("div");d.className="task"+(t.state==="have"?" have":"");
  var b=document.createElement("b");b.textContent=(t.state==="have"?"✓ ":"")+t.title+(t.count?" ("+t.count+")":"");d.appendChild(b);
  var a=document.createElement("div");a.className="ask";a.textContent=t.ask;d.appendChild(a);
  var lab=document.createElement("label");lab.className="btn";
  var kind={video:"Record the video",photo:"Take a photo",voice:"Record a voice answer",file:"Choose the file or photo"}[t.how]||"Add";
  lab.appendChild(document.createTextNode(t.state==="have"?"Add another":kind));
  var inp=document.createElement("input");inp.type="file";if(t.how==="video"){inp.accept="video/*";inp.setAttribute("capture","environment")}
  else if(t.how==="photo"){inp.accept="image/*";inp.setAttribute("capture","environment");inp.multiple=true}else if(t.how==="voice"){inp.accept="audio/*";inp.setAttribute("capture","")}else inp.multiple=true;
  inp.onchange=function(){if(inp.files.length)grab(inp.files,t.label);inp.value=""};lab.appendChild(inp);d.appendChild(lab);
  if(t.how==="voice"){var nb=document.createElement("button");nb.textContent="Type the answer instead";nb.onclick=function(){var x=prompt(t.title);if(x&&x.trim())add({type:"note",label:t.label,text:x.trim()}).then(function(){say("Note saved on this phone","ok")})};d.appendChild(nb)}
  box.appendChild(d)});
 if(!any)box.textContent="Nothing listed."}
function refresh(){api("/api/status").then(function(s){status=s;
 var sel=$("label");if(!sel.options.length){s.labels_list.forEach(function(l){var o=document.createElement("option");o.value=l[0];o.textContent=l[1];sel.appendChild(o)});
  ["Stop","Restart","Product change","Tool change","Alarm","Shift start","Shift end"].forEach(function(w){var b=document.createElement("button");b.textContent=w;b.onclick=function(){add({type:"event",what:w,note:""}).then(function(){say(w+" saved with the time","ok")})};$("events").appendChild(b)})}
 $("where").textContent="Visit: "+(s.visit||"(no folder yet on the laptop)");
 drawTasks(s);
 var l=$("log");l.innerHTML="";Object.keys(s.kinds).forEach(function(k){var d=document.createElement("div");d.textContent=s.kinds[k]+" "+k;l.appendChild(d)});
 s.events.forEach(function(e){var d=document.createElement("div");d.textContent=e.clock+"  "+e.what;l.appendChild(d)});return true})}
function tick(){sync().then(refresh).then(function(){link(true,"Connected to the laptop.");pump()}).catch(function(e){all().then(function(L){
 link(false,"Laptop out of reach"+(L.length?": "+L.length+" waiting on this phone, they go by themselves when it is back.":". You can keep recording; it is kept on this phone."))})})}
document.querySelectorAll("[data-go]").forEach(function(inp){inp.onchange=function(){if(inp.files.length)grab(inp.files,$("label").value);inp.value=""}});
$("sendnote").onclick=function(){var t=$("note").value.trim();if(!t)return;add({type:"note",label:$("label").value,text:t}).then(function(){$("note").value="";say("Note saved on this phone","ok")})};
window.addEventListener("beforeunload",function(e){if(mem.length||document.querySelectorAll(".wait").length){e.preventDefault();e.returnValue="Things recorded here have not reached the laptop yet."}});
showWaiting();tick();setInterval(tick,5000);
</script></body></html>
"""
