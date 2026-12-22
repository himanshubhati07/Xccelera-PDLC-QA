import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import discover  # noqa: E402
import vault  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

LOGIN = """<body><h1>Sign in</h1><form id=f><input type=email placeholder="Work email"><input type=password placeholder=Password><button>Sign in</button></form>
<script>f.onsubmit=e=>{e.preventDefault();location.href='/step2'}</script></body>"""
ONE = "<h1>Two-step verification</h1><p>Enter the 6-digit code from your authenticator app</p><input placeholder='Authenticator code'><button id=ok>Verify</button><script>document.querySelector('input').onkeydown=e=>{if(e.key==='Enter'){document.body.innerHTML=document.querySelector('input').value==='482917'?'<h1>Dashboard</h1>':'<h1>Two-step verification</h1><p>6-digit code</p><input placeholder=Code>'}}</script>"
BOXES = "<h1>Verify</h1><p>Enter the verification code</p>" + "".join("<input maxlength=1 style='width:20px'>" for _ in range(6)) + "<script>const b=[...document.querySelectorAll('input')];b.forEach((x,i)=>x.oninput=()=>{if(b[i+1]&&x.value)b[i+1].focus();if(b.every(y=>y.value)){document.body.innerHTML=b.map(y=>y.value).join('')==='482917'?'<h1>Dashboard</h1>':'<h1>Verify</h1><p>verification code</p><input>'}})</script>"


def serve(step2):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(("<body>" + step2 + "</body>" if self.path == "/step2" else LOGIN).encode())

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def _login(step2, code):
    srv, base = serve(step2)
    asked = []
    discover.MFA_BY_HOST[discover.host_of(base)] = lambda label, attempt=0: asked.append(label) or code
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page()
            ok = discover.ui_login(pg, base, "a@b.co", "pw")
            b.close()
        return ok, asked
    finally:
        srv.shutdown()
        discover.MFA_BY_HOST.pop(discover.host_of(base), None)


def test_a_single_code_box_is_asked_and_typed():
    ok, asked = _login(ONE, "482917")
    assert ok and asked


def test_six_single_digit_boxes_are_typed():
    ok, asked = _login(BOXES, "482917")
    assert ok and asked


def test_a_wrong_code_is_not_a_login():
    ok, asked = _login(ONE, "000000")
    assert not ok and len(asked) >= 2


def test_totp_matches_the_rfc_6238_example():
    key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert vault.totp(key, at=59) == "287082" and vault.totp(key, at=1111111109) == "081804"


def test_an_answer_is_accepted_while_the_suite_is_being_built():
    import studio
    cid = "live-check-x"
    studio.CMDS[cid] = studio.queue.Queue()
    st = studio.ST[cid] = {"msgs": [], "suite": [], "run": {"state": "idle"}, "op": {"title": "Build my test suite", "ended": None}}
    try:
        assert studio.live(cid)                                                    # exploring asks for the login code: its answer must reach the job
        st["op"]["ended"] = 1
        assert not studio.live(cid)
    finally:
        studio.CMDS.pop(cid, None)
        studio.ST.pop(cid, None)
