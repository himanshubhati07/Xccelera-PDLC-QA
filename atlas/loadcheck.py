"""Load: does the site stay fast and error-free when many people use it at the same time?

Only with the tester's permission (a load test makes a live site slower for real visitors while it runs), only GET
requests (pages and read-only API calls the site itself made while it was explored: nothing is created or changed),
and with hard limits: at most MAX_USERS people at once, at most MAX_SECONDS in all.

It goes up in three steps (1 person, half, all), so the answer is plain: “with 1 person a page answers in 0.4 s; with 20
people at once it answers in 3.9 s and 4% of the requests fail”.
"""
import statistics
import threading
import time
import urllib.error
import urllib.request

import checked
from core import left_origin, open_url
from sitecheck import _card

MAX_USERS, MAX_SECONDS = 50, 120
DEFAULT_USERS, DEFAULT_SECONDS = 10, 30
SLOW_MS = 3000            # under load a page or call may take at most this long (95 of 100 requests)...
SLOWER = 3.0              # ...and at most this many times as long as with one person
ERRORS_MAX = 0.02         # at most 2 failed requests in 100
LEFT = -1                 # the address sends the visitor to another website: not followed, and not counted

CAUSES = {
    "l_slow": ("product bug", "The site becomes slow when many people use it at the same time.", ["The server has too little capacity", "A slow database query that gets worse with more people", "No caching"],
               "Backend / DevOps", "Medium", f"Even with many people at once, 95 of 100 requests answer within {SLOW_MS / 1000:.0f} seconds"),
    "l_errors": ("product bug", "Requests fail when many people use the site at the same time.", ["The server runs out of workers or connections", "Requests are refused by a limit", "Crashes under load"],
                 "Backend / DevOps", "High", "With many people at once, fewer than 2 of 100 requests fail"),
}


def _get(url, headers, timeout=20):
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "QA-Atlas load check", **headers})
        with open_url(req, timeout, stay=True) as r:                       # GET only; another website is never loaded
            r.read(200_000)
            code = r.status
    except urllib.error.HTTPError as e:
        code = LEFT if left_origin(e.code, e.headers, url) else e.code
    except Exception:                                                      # noqa: BLE001  timeout, refused, reset
        code = 0
    return code, (time.time() - t0) * 1000


def _step(urls, headers, users, seconds, stop):
    """`users` people, each asking for the next address as soon as the last one answered, for `seconds`. Returns the numbers."""
    rows, lock, end = [], threading.Lock(), time.time() + seconds

    def person(k):
        i = k
        while time.time() < end and not stop():
            code, ms = _get(urls[i % len(urls)], headers)
            with lock:
                rows.append((code, ms))
            i += 1
    ts = [threading.Thread(target=person, args=(k,), daemon=True) for k in range(users)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(seconds + 30)
    left = sum(1 for code, _ in rows if code == LEFT)
    rows = [r for r in rows if r[0] != LEFT]
    ok = [ms for code, ms in rows if 200 <= code < 400]
    bad = [c for c, _ in rows if c == 0 or c >= 500 or c == 429]
    p = lambda q: (statistics.quantiles(ok, n=100)[q - 1] if len(ok) >= 20 else (max(ok) if ok else 0))     # noqa: E731
    return {"users": users, "requests": len(rows), "failed": len(bad), "error_rate": (len(bad) / len(rows)) if rows else 0.0,
            "p50": round(statistics.median(ok)) if ok else 0, "p95": round(p(95)), "per_second": round(len(rows) / seconds, 1),
            "refused_login": sum(1 for c, _ in rows if c in (401, 403)), "left": left}


def run(base, paths, headers=None, users=DEFAULT_USERS, seconds=DEFAULT_SECONDS, progress=lambda m: None, stop=lambda: False):
    """(cards, rows, notes). `paths`: page and API addresses of the site (GET only)."""
    users = max(1, min(MAX_USERS, int(users)))
    seconds = max(9, min(MAX_SECONDS, int(seconds)))
    urls = [base.rstrip("/") + (p if p.startswith("/") else "/" + p) for p in dict.fromkeys(paths) if p][:12]
    if not urls:
        checked.skip(tuple(CAUSES))
        return [], [], ["there is nothing to load: no pages or read-only calls were found"]
    steps = sorted({1, max(1, users // 2), users})
    rows, per = [], seconds / len(steps)
    for n in steps:
        if stop():
            break
        progress(f"Load: {n} {'person' if n == 1 else 'people'} at the same time for {per:.0f} seconds")
        rows.append(_step(urls, headers or {}, n, per, stop))
    cards, notes = [], []
    if not rows:
        checked.skip(tuple(CAUSES))
        return cards, rows, ["stopped before it started"]
    one, top = rows[0], rows[-1]
    where = "/"
    left = any(r.get("left") for r in rows)
    if left:
        notes.append("some addresses send the visitor to another website, which Atlas does not load, so those are not judged")
        if not any(r["requests"] for r in rows):
            checked.skip(tuple(CAUSES))
            return [], [], notes
    whole = len(rows) == len(steps) and top["requests"] and top["refused_login"] <= top["requests"] / 2 and not left          # not stopped early, nothing left out, and the signed-in pages answered
    (checked.ok if whole else checked.skip)("l_errors")
    (checked.ok if whole and top["p95"] and len(rows) > 1 else checked.skip)("l_slow")
    if top["requests"] and top["error_rate"] > ERRORS_MAX:
        cards.append(_card("l_errors", where, f"with {top['users']} people at once, {top['failed']} of {top['requests']} requests failed ({top['error_rate']:.0%}); with 1 person {one['failed']} failed",
                           name="Load", table=CAUSES, feature="load"))
    if top["p95"] and top["p95"] > SLOW_MS and top["p95"] > SLOWER * max(one["p95"], 1):
        cards.append(_card("l_slow", where, f"with 1 person 95 of 100 requests answered within {one['p95'] / 1000:.1f} s; with {top['users']} people at once it took up to {top['p95'] / 1000:.1f} s",
                           name="Load", table=CAUSES, feature="load"))
    if top["refused_login"] > top["requests"] / 2:
        notes.append("most requests were refused as “not signed in”, so the numbers say little about signed-in pages")
    return cards, rows, notes


def lines(rows):
    """Plain proof lines, one per step."""
    return [f"{r['users']} {'person' if r['users'] == 1 else 'people'} at once: {r['requests']} requests, {r['per_second']} per second, half answered within {r['p50'] / 1000:.2f} s, "
            f"95 of 100 within {r['p95'] / 1000:.2f} s, {r['failed']} failed" for r in rows]
