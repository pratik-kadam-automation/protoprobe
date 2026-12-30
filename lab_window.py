"""lab_window.py -- the Lab window: one app window with tabs for the lab Node-RED's editor and for every web page (GET "http in") of the deployed flow.

A tiny web server on 127.0.0.1 serves the tab page and the list of tabs; the pages themselves come straight from the lab Node-RED. It only reads.
It also runs on its own, beside ProtoProbe:  python lab_window.py"""
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NODERED = "http://127.0.0.1:1880"

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>ProtoProbe Lab (simulation)</title><style>
html,body{margin:0;height:100%;font:13px "Segoe UI",sans-serif;background:#1b1f24;color:#e8e8e8}
body{display:flex;flex-direction:column}
#bar{display:flex;gap:2px;padding:4px 6px;flex-wrap:wrap;align-items:center}
button{font:inherit;border:0;border-radius:4px;padding:5px 12px;background:#2c333b;color:#e8e8e8;cursor:pointer}
button.on{background:#e8e8e8;color:#111}
#note{margin-left:auto;color:#f0c070}
#frames{flex:1;position:relative;background:#fff}
iframe{position:absolute;inset:0;width:100%;height:100%;border:0;display:none}
iframe.on{display:block}
</style></head><body>
<div id="bar"><span id="tabs"></span><button id="reload">Reload tab</button><span id="note"></span></div><div id="frames"></div>
<script>
var tabs = {}, current = null;
function show(url) {
  current = url;
  Object.keys(tabs).forEach(function (u) {
    var t = tabs[u], on = u === url;
    if (on && !t.frame) { t.frame = document.createElement('iframe'); t.frame.src = u; document.getElementById('frames').appendChild(t.frame); }
    t.button.className = on ? 'on' : '';
    if (t.frame) t.frame.className = on ? 'on' : '';
  });
}
function drop(url) { var t = tabs[url]; t.button.remove(); if (t.frame) t.frame.remove(); delete tabs[url]; }
function refresh() {
  fetch('/pages').then(function (r) { return r.json(); }).then(function (d) {
    document.getElementById('note').textContent = d.note;
    if (!d.pages.length) return;                                   // Node-RED not answering: keep what is open
    var wanted = d.pages.map(function (p) { return p.url; });
    Object.keys(tabs).forEach(function (u) { if (wanted.indexOf(u) < 0) drop(u); });
    d.pages.forEach(function (p) {
      if (!tabs[p.url]) {
        var b = document.createElement('button');
        b.textContent = p.title; b.onclick = function () { show(p.url); };
        document.getElementById('tabs').appendChild(b);
        tabs[p.url] = {button: b, frame: null};
      }
    });
    if (!tabs[current]) show(wanted[0]);
  }).catch(function () { document.getElementById('note').textContent = 'ProtoProbe is closed: this window no longer updates.'; });
}
document.getElementById('reload').onclick = function () { var t = tabs[current]; if (t && t.frame) t.frame.src = current; };
refresh(); setInterval(refresh, 4000);
</script></body></html>"""


def web_name(flow):
    """The <name> in /<name>/view: site.http from CONFIG, else the 2nd part of deployment_id (as the standard flow does)."""
    code = next((n.get("func", "") for n in flow if n.get("type") == "function" and str(n.get("name", "")).startswith("CONFIG")), "")
    code = re.sub(r"(?m)//.*$", "", code)
    m = re.search(r"\bhttp\s*:\s*['\"]([a-z0-9_-]+)['\"]", code)
    if m:
        return m.group(1)
    m = re.search(r"\bdeployment_id\s*:\s*['\"]([^'\"]+)['\"]", code)
    parts = m.group(1).split("_") if m else []
    return parts[1].lower() if len(parts) > 1 else ""


def pages(flow, base=NODERED):
    """-> ([{title, url}], note). The editor first, then every GET page; view pages before the data ones."""
    name, found, skipped = web_name(flow), {}, []
    disabled = {n.get("id") for n in flow if n.get("type") == "tab" and n.get("disabled")}
    for n in flow:
        if n.get("type") != "http in" or str(n.get("method", "get")).lower() != "get" or n.get("d") or n.get("z") in disabled:
            continue
        path = "/" + str(n.get("url", "")).strip().lstrip("/")
        if name:
            path = re.sub(r":s(?=/|$)", name, path)
        if ":" in path or "*" in path:
            skipped.append(path)
            continue
        found[path] = {"title": path, "url": base + urllib.parse.quote(path, safe="/-_.~")}
    order = sorted(found, key=lambda p: (not p.endswith("/view"), p))
    note = "SIMULATION on this laptop only." + (" No tab for %s: it needs a value in the address." % ", ".join(skipped) if skipped else "")
    return [{"title": "Editor", "url": base + "/"}] + [found[p] for p in order], note


def read_flows(base=NODERED):
    with urllib.request.urlopen(base + "/flows", timeout=3) as r:
        return json.load(r)


class LabWindow:
    def __init__(self, base=NODERED, fetch=read_flows):
        self.base, self.fetch = base, fetch
        self.server = None

    def listing(self):
        try:
            found, note = pages(self.fetch(self.base), self.base)
        except (OSError, ValueError, AttributeError, TypeError):
            return {"pages": [], "note": "Node-RED is not answering: start it in Test lab."}
        return {"pages": found, "note": note}

    def start(self):
        """Start serving (once) and return the window's address."""
        if self.server is None:
            owner = self

            class Handler(BaseHTTPRequestHandler):
                def do_GET(self):
                    # only this laptop's own address: another site cannot read through a name pointed at 127.0.0.1
                    if self.headers.get("Host") != "127.0.0.1:%d" % self.server.server_address[1]:
                        return self.send_error(403)
                    if self.path == "/":
                        body, kind = PAGE.encode("utf-8"), "text/html; charset=utf-8"
                    elif self.path == "/pages":
                        body, kind = json.dumps(owner.listing()).encode("utf-8"), "application/json"
                    else:
                        return self.send_error(404)
                    self.send_response(200)
                    self.send_header("Content-Type", kind)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *a):
                    pass

            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            self.server.daemon_threads = True
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return "http://127.0.0.1:%d/" % self.server.server_address[1]

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


if __name__ == "__main__":
    import lab
    window = LabWindow()
    address = window.start()
    print("Lab window:", address, "- leave this running; Ctrl+C stops it.", flush=True)
    lab.open_page(address)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        window.stop()
