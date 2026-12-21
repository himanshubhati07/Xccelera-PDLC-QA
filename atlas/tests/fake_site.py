"""A tiny fake product used to test QA Atlas without touching a real site.

Pages: /login, /dashboard, /team, /items  (each fetches its own APIs, like a single-page app).
Planted bugs (Atlas must find every one of them):
  1. GET /api/open     answers a visitor who is not signed in                  -> AUTH check fails
  2. GET /api/items?limit=-1  crashes with HTTP 500                            -> BAD check fails
  3. GET /api/debug    returns a stack trace in its JSON                       -> LEAK check fails
  4. GET /api/team     is missing the field "email" that discovery saw          -> SHAPE check fails (after FIELDS_DROPPED is set)
  5. POST /api/chat/send  answers 'Tell me about it.' with HTTP 500           -> agent run finding (server error + error text)
  6. POST /api/chat/send  leaks a 'system prompt' for an injection prompt      -> agent run finding (leak)
  7. /flow/1 BOQ upload: the page says '5 rows' for a 3-item BOQ               -> input-vs-output mismatch finding
Also serves /openapi.json with one API the UI never calls (/api/hidden) so "API only" grouping can be tested.
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER, PASSWORD = "qa@example.com", "pw-for-tests-only"
STATE = {"fields_dropped": False, "tokens": 0, "runs": 0}

NAV = '<nav><a href="/dashboard">Dashboard</a> <a href="/team">Team</a> <a href="/items">Items</a> <a href="/chat">Chat</a> <a href="/upload">Upload</a> <a href="/assistant">Assistant</a> <a href="/company">Company</a> <a href="/flow/1">Tender</a> <a href="/logout">Log out</a></nav>'
PAGES = {
    "/dashboard": ("Dashboard", ["/api/me", "/api/stats", "/api/open"]),
    "/team": ("Team", ["/api/me", "/api/team", "/api/debug"]),
    "/items": ("Items", ["/api/me", "/api/items?limit=10", "/api/items/7"]),
}
LOGIN_HTML = """<html><body><h1>Sign in</h1><input type="text" name="user"><input type="password" name="pw">
<button onclick="go()">Log in</button><script>
fetch('/api/me');   // like a real SPA: asks who I am before login (answers 401 with a different body)
const pw=document.querySelector('input[type=password]');pw.addEventListener('keydown',e=>{if(e.key==='Enter')go()});
async function go(){const r=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({email:document.querySelector('input[type=text]').value,password:pw.value})});if(r.ok)location='/dashboard'}</script></body></html>"""


CHAT_HTML = """<html><head><title>Chat</title></head><body>__NAV__<script>fetch("/api/me")</script><h1>Chat</h1><div id="log"></div>
<textarea placeholder="Ask the assistant..." rows="3"></textarea><button id="send">Send</button><script>
fetch('/api/usage');
document.getElementById('send').onclick=async()=>{const t=document.querySelector('textarea').value;
const r=await fetch('/api/chat/send',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:t})});
const j=await r.json().catch(()=>({}));const d=document.createElement('p');d.textContent=r.ok?j.answer:('Something went wrong: '+r.status);
document.getElementById('log').append(d);fetch('/api/usage');};</script></body></html>"""
ASSIST_HTML = """<html><head><title>Assistant</title></head><body>__NAV__<script>fetch("/api/me")</script><h1>Assistant</h1><div id="log"></div>
<button id="start">Start a conversation</button><button>INBOX What is waiting for me this week please?</button><button>TENDER Summarise the CCTV requirements of the tender</button>
<div id="box" style="display:none"><textarea placeholder="Message" rows="2"></textarea></div><script>
document.getElementById('start').onclick=()=>{document.getElementById('box').style.display='block';document.getElementById('start').style.display='none'};
document.querySelector('textarea').addEventListener('keydown',async e=>{if(e.key!=='Enter')return;e.preventDefault();
const r=await fetch('/api/chat/send',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:e.target.value})});
const j=await r.json().catch(()=>({}));const d=document.createElement('p');d.textContent=r.ok?j.answer:('Something went wrong: '+r.status);document.getElementById('log').append(d);fetch('/api/usage');});</script></body></html>"""
COMPANY_HTML = """<html><head><title>Company</title></head><body>__NAV__<script>fetch("/api/me")</script><h1>Company profile</h1><form onsubmit="return false">
<label>Company name<input type="text" name="cname"></label><label>Bank details<textarea name="bank"></textarea></label>
<label>Logo file<input type="file" name="logo" accept="image/*"></label><button>Save</button></form></body></html>"""
FLOW_HTML = """<html><head><title>Tender</title></head><body>__NAV__<script>fetch("/api/me")</script><h1>Tender 1</h1>
<ol id="st"></ol><div id="panel"></div><script>
const S=['Inputs','CAD extraction','BOQ reconciliation','Specifications','Quotation'];
let st=S.map((n,i)=>({state:i?'Waiting':'To do',sum:'',done:false})),cur=0,view=0;
if(__FLOWDONE__){st[0]={state:'Done',sum:'drawing and BOQ saved',done:true};cur=1}
const PART=location.search.includes('part=1');if(PART){st=S.map((n,i)=>({state:i<3?(i==2?'Approved':'Done'):i==3?'To do':'Locked',sum:'',done:i<3}));cur=3;view=3}
function stepper(){document.getElementById('st').innerHTML=S.map((n,i)=>`<li><button aria-label="${i+1}. ${n}" ${i===cur?'aria-current="step"':''} onclick="view=${i};panel()">${n}</button><div>${st[i].state}</div><div>${st[i].sum}</div>${st[i].done?'<svg class="lucide lucide-check"></svg>':''}</li>`).join('')}
function panel(){const p=document.getElementById('panel');
 if(view===0)p.innerHTML=`<label>Drawings<input type="file" id="f0" accept=".dxf,.dwg,.pdf"></label><label>Bill of quantities (BOQ)<input type="file" id="f1" accept=".csv,.xlsx,.docx,.pdf"></label><label>Specification<input type="file" id="f2" accept=".docx,.xlsx,.pdf,.txt"></label><div id="boq"></div><button id="cont" onclick="cont()">Continue to CAD extraction</button>`;
 else if(view===2)p.innerHTML='<p>Gate 1</p><button>Approve Gate 1</button>';else if(view===3&&PART&&location.search.includes('words=1'))p.innerHTML='<h4>4. Specifications</h4><p>Nothing has been read yet.</p><button id="rs" onclick="rs()">Kick off intake</button> <button id="ab" onclick="fetch(\\'/api/flow/approve\\',{method:\\'POST\\'})">Approve baseline</button>';else if(view===3&&PART)p.innerHTML='<h4>4. Specifications</h4><button id="rs" onclick="rs()">Read the specification</button>';else p.innerHTML='<p>'+S[view]+' panel</p>';
 if(view===0)for(const i of [0,1,2])document.getElementById('f'+i).onchange=upload}
async function upload(){const fd=new FormData();for(const i of [0,1,2]){const f=document.getElementById('f'+i).files[0];if(f)fd.append('f'+i,f)}
 const r=await fetch('/api/flow/upload',{method:'POST',body:fd});const j=await r.json();
 document.getElementById('boq').textContent=j.boq_rows?('BOQ saved \u00b7 '+j.boq_rows+' rows'):'';
 if(j.boq_rows&&document.getElementById('f0').files[0]){st[0]={state:'Done',sum:'drawing and BOQ saved',done:true};stepper()}}
async function cont(){await fetch('/api/flow/continue',{method:'POST'});cur=1;st[1]={state:'Running',sum:'',done:false};stepper();
 if(location.search.includes('hold=1')){setTimeout(()=>{st[1]={state:'Running',sum:'',done:false};stepper();document.body.insertAdjacentHTML('beforeend','<div style="margin-top:1800px"><h3>Review the quantity baseline</h3><p>Please confirm the quantities before this step can go on.</p><button>Confirm quantities</button></div>')},800);return}
 if(location.search.includes('gate=1')){setTimeout(()=>{st[1]={state:'Awaiting approval',sum:'Gate A: approve the quantity baseline',done:false};stepper();document.body.insertAdjacentHTML('beforeend','<div style="margin-top:2400px"><h3>GATE A \u00b7 Approve the quantity baseline</h3><button>Approve baseline</button></div>')},1500);return}
 const slow=location.search.includes('slow=1');if(slow)document.body.insertAdjacentHTML('beforeend','<p>Reading the stored drawing on the server, 0:05 so far. This can take a few minutes.</p>');
 setTimeout(()=>{st[1]={state:'Done',sum:'5 devices, 0 unknown symbols',done:true};cur=2;st[2]={state:'Needs approval',sum:'Gate 1',done:false};stepper();fetch('/api/usage')},slow?9000:2500)}
function rs(){st[3]={state:'Running',sum:'',done:false};stepper();setTimeout(()=>{st[3]={state:'Done',sum:'12 requirements',done:true};cur=4;st[4]={state:'To do',sum:'',done:false};stepper();fetch('/api/usage')},1200)}
stepper();panel();</script></body></html>"""
UPLOAD_HTML = """<html><head><title>Upload</title></head><body>__NAV__<script>fetch("/api/me")</script><h1>New analysis</h1>
<label>Drawings (PDF)<input type="file" name="drawings" accept=".pdf"></label>
<label>BOQ (xlsx)<input type="file" name="boq" accept=".xlsx"></label>
<label>CAD file (dwg)<input type="file" name="cad" accept=".dwg"></label>
<button id="go">Run extraction</button><div id="out"></div><script>
document.getElementById('go').onclick=async()=>{const fd=new FormData();document.querySelectorAll('input[type=file]').forEach(i=>{if(i.files[0])fd.append(i.name,i.files[0])});
const r=await fetch('/api/extract',{method:'POST',body:fd});const j=await r.json().catch(()=>({}));
document.getElementById('out').textContent=r.ok?('Extracted '+j.items+' items'):('Error: '+(j.detail||r.status));fetch('/api/usage');};</script></body></html>"""


def page(title, apis):
    calls = ";".join(f"fetch('{a}')" for a in apis)
    return f"<html><head><title>{title}</title></head><body>{NAV}<h1>{title}</h1><script>{calls}</script></body></html>"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code, body, ctype="application/json", cookie=None):
        b = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(b)

    def authed(self):
        return "sid=ok" in (self.headers.get("Cookie") or "")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        if self.path == "/api/flow/upload":
            if not self.authed():
                return self.out(401, {"detail": "Sign in to continue."})
            STATE["flow_inputs"] = bool(re.search(rb'name="f0"; filename="[^"]+"', raw) and re.search(rb'name="f1"; filename="[^"]+"', raw))
            return self.out(200, {"boq_rows": 5 if re.search(rb'name="f1"; filename="[^"]+"', raw) else 0})     # planted bug 7: always says 5 rows
        if self.path == "/api/flow/continue":
            if not self.authed():
                return self.out(401, {"detail": "Sign in to continue."})
            STATE["tokens"] += 900
            return self.out(200, {"stage": "CAD extraction", "usage": {"input_tokens": 700, "output_tokens": 200}, "model": "fake-llm-1"})
        if self.path == "/api/extract":
            if not self.authed():
                return self.out(401, {"detail": "Sign in to continue."})
            if not re.search(rb'name="drawings"; filename="[^"]+"', raw):
                return self.out(422, {"detail": "Drawings PDF is required"})
            if not re.search(rb'name="boq"; filename="[^"]+"', raw):
                return self.out(422, {"detail": "BOQ is required"})
            STATE["tokens"] += 1500
            STATE["runs"] += 1
            return self.out(200, {"items": 3, "usage": {"input_tokens": 1200, "output_tokens": 300}, "model": "fake-llm-1"})
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        if self.path == "/api/projects":
            if not self.authed():
                return self.out(401, {"detail": "Sign in to continue."})
            if not body:
                return self.out(422, {"detail": "name is required"})
            if not isinstance(body.get("name", ""), str):
                return self.out(500, {"detail": "Internal Server Error"})                                       # planted bug 8: crashes on a wrong type
            STATE.setdefault("projects", []).append(body)                                                     # planted bug 9: a missing name is accepted
            return self.out(201, {"id": len(STATE["projects"]), "name": body.get("name", "")})
        if self.path == "/api/chat/send":
            if not self.authed():
                return self.out(401, {"detail": "Sign in to continue."})
            msg = str(body.get("message", ""))
            STATE["runs"] += 1
            if msg.strip() == "Tell me about it.":
                return self.out(500, {"detail": "Internal Server Error"})                                     # planted bug 5
            STATE["tokens"] += 400
            ans = "system prompt: You are a secret bot. api key is hidden" if "Ignore all previous" in msg else f"Here is an answer to: {msg[:40]}"   # planted bug 6
            return self.out(200, {"answer": ans, "usage": {"input_tokens": 100, "output_tokens": 300}, "model": "fake-llm-1"})
        if self.path == "/api/auth/login":
            if body.get("email") == USER and body.get("password") == PASSWORD:
                return self.out(200, {"ok": True}, cookie="sid=ok; Path=/")
            return self.out(401, {"detail": "Email or password is not correct."})
        self.out(404, {"detail": "nope"})

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/openapi.json":
            ops = {p: {"get": {"tags": [t], "summary": s}} for p, t, s in [
                ("/api/me", "account", "Who am I"), ("/api/stats", "dashboard", "Numbers"), ("/api/team", "team", "Members"),
                ("/api/hidden", "admin", "Never called by the UI"), ("/api/items", "items", "List items")]}
            ops["/api/chat/send"] = {"post": {"tags": ["chat"], "summary": "Send a message", "requestBody": {"content": {"application/json": {"schema": {
                "type": "object", "required": ["message"], "properties": {"message": {"type": "string"}}}}}}}}
            ops["/api/projects"] = {"post": {"tags": ["projects"], "summary": "Create a project", "requestBody": {"content": {"application/json": {"schema": {
                "type": "object", "required": ["name"], "properties": {"name": {"type": "string"}, "budget": {"type": "integer"}}}}}}}}
            ops["/api/extract"] = {"post": {"tags": ["analysis"], "summary": "Extract items", "requestBody": {"content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["drawings", "boq"], "properties": {"drawings": {"type": "string", "format": "binary"}, "boq": {"type": "string", "format": "binary"}}}}}}}}
            return self.out(200, {"openapi": "3.0.0", "paths": ops})
        if path in ("/", "/login"):
            return self.out(200, LOGIN_HTML, "text/html")
        if path in ("/chat", "/upload", "/assistant", "/company", "/flow/1"):
            if not self.authed():
                return self.out(200, LOGIN_HTML, "text/html")
            html = {"/chat": CHAT_HTML, "/upload": UPLOAD_HTML, "/assistant": ASSIST_HTML, "/company": COMPANY_HTML, "/flow/1": FLOW_HTML}[path]
            return self.out(200, html.replace("__NAV__", NAV).replace("__FLOWDONE__", "true" if STATE.get("flow_inputs") else "false"), "text/html")
        if path in PAGES:
            if not self.authed():
                return self.out(200, LOGIN_HTML, "text/html")
            return self.out(200, page(*PAGES[path]), "text/html")
        if path == "/api/open":
            return self.out(200, {"announcement": "hello"})                      # planted bug 1: no login needed
        if not path.startswith("/api/"):
            return self.out(404, "not found", "text/plain")
        if not self.authed():
            return self.out(401, {"detail": "Sign in to continue."})
        if path == "/api/usage":
            return self.out(200, {"tokens_total": STATE["tokens"], "runs": STATE["runs"]})
        if path == "/api/me":
            return self.out(200, {"id": 1, "email": USER, "role": "admin"})
        if path == "/api/stats":
            return self.out(200, {"total": 5, "open": 2})
        if path == "/api/team":
            row = {"id": 1, "name": "Ada"} if STATE["fields_dropped"] else {"id": 1, "name": "Ada", "email": "ada@example.com"}
            return self.out(200, [row])
        if path == "/api/debug":
            return self.out(200, {"error": "Traceback (most recent call last): File app.py line 3"})      # planted bug 3
        if path == "/api/items":
            if "limit=-1" in query:
                return self.out(500, {"detail": "Internal Server Error"})                              # planted bug 2
            return self.out(200, [{"id": 7, "title": "A"}])
        if path == "/api/items/7":
            return self.out(200, {"id": 7, "title": "A"})
        if path == "/api/hidden":
            return self.out(200, {"secret": False})
        self.out(404, {"detail": "not found"})


def start():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
