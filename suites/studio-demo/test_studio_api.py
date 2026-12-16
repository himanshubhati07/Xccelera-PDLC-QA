"""Xccelera Studio - backend API checks (read-only).

Covers login and token handling, access control, roles and permissions, projects, agents, skills, playbooks,
approvals and the audit log. Every test has a case ID in catalog.py (objective, steps, expected result).
"""
import base64
import json
import re

import pytest

from studio_helpers import API, BASE, call, login, need_credentials, tokens, token, get, projects, roles  # noqa: F401

BASE_URL = BASE
KNOWN_PERMISSIONS = {"approve", "edit_playbooks", "edit_steering", "manage_connectors", "manage_team", "override",
                     "publish_playbooks", "start_work", "view"}
PROTECTED = ["/auth/me", "/projects", "/users", "/roles", "/agents", "/skills", "/playbooks", "/approvals", "/audit",
             "/model-catalog/providers"]


# ----------------------------------------------------------------------------------------------------- health
@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-HLT-001")
def test_health_and_readiness_endpoints_report_ok():
    for path in ("/healthz", "/readyz"):
        status, data, _ = call("GET", path)
        assert status == 200, f"{path} returned HTTP {status}"
        assert str(data.get("status")).lower() in ("ok", "ready", "healthy"), f"{path} body: {data}"
    status, data, _ = call("GET", "/readyz")
    assert str(data.get("db")).lower() in ("ok", "up", "ready", "true", "connected"), f"database not ready: {data}"


# ------------------------------------------------------------------------------------------- authentication
@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-AUTH-001")
def test_login_with_valid_credentials_returns_tokens(tokens):
    assert tokens["token_type"].lower() == "bearer"
    assert tokens["access_token"].count(".") == 2, "access token is not a JWT"
    assert len(tokens["refresh_token"]) >= 32
    assert tokens["expires_in"] > 0


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-AUTH-002")
def test_login_with_wrong_password_is_rejected():
    need_credentials()
    status, data, _ = login(password="Definitely-Wrong-1!")
    assert status == 401, f"wrong password returned HTTP {status}"
    assert "access_token" not in json.dumps(data)


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-AUTH-003")
def test_login_error_does_not_reveal_whether_the_email_exists():
    need_credentials()
    s1, d1, _ = login(password="Definitely-Wrong-1!")
    s2, d2, _ = login(email="no.such.user.qa@xccelera.ai", password="Definitely-Wrong-1!")
    assert s1 == s2 == 401
    assert d1 == d2, f"different messages leak which emails exist: {d1} vs {d2}"


@pytest.mark.p2
@pytest.mark.validation
@pytest.mark.tc("TC-STU-AUTH-004")
@pytest.mark.parametrize("body", [{}, {"email": "a@b.co"}, {"password": "x"}, {"email": "", "password": ""}],
                         ids=["empty", "no-password", "no-email", "blank"])
def test_login_with_missing_fields_is_a_client_error(body):
    status, _, _ = call("POST", "/auth/login", body=body)
    assert 400 <= status < 500, f"expected a 4xx for {body}, got {status}"


@pytest.mark.p2
@pytest.mark.validation
@pytest.mark.tc("TC-STU-AUTH-005")
def test_login_with_malformed_json_is_a_client_error():
    status, _, _ = call("POST", "/auth/login", raw_body=b"{not json")
    assert 400 <= status < 500, f"malformed body returned {status}"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-AUTH-006")
def test_me_returns_the_logged_in_admin(get):
    me = get("/auth/me")
    assert me["email"].lower() == __import__("studio_helpers").EMAIL.lower()
    assert me["is_admin"] is True
    assert isinstance(me["memberships"], list)


@pytest.mark.p2
@pytest.mark.functional
@pytest.mark.tc("TC-STU-AUTH-007")
def test_refresh_token_issues_a_new_access_token():
    need_credentials()
    _, first, _ = login()
    status, data, _ = call("POST", "/auth/refresh", body={"refresh_token": first["refresh_token"]})
    assert status == 200, f"refresh returned HTTP {status}: {str(data)[:150]}"
    assert data.get("access_token", "").count(".") == 2


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-AUTH-008")
def test_garbage_refresh_token_is_rejected():
    status, data, _ = call("POST", "/auth/refresh", body={"refresh_token": "not-a-real-refresh-token"})
    assert status in (400, 401, 403, 422), f"garbage refresh token returned {status}"
    assert "access_token" not in json.dumps(data)


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-AUTH-009")
def test_access_token_lifetime_matches_expires_in(tokens):
    payload = tokens["access_token"].split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert claims["exp"] - claims["iat"] == tokens["expires_in"], "token exp/iat do not match expires_in"
    assert tokens["expires_in"] <= 3600, "access token lives longer than one hour"
    assert "password" not in json.dumps(claims).lower()


# ------------------------------------------------------------------------------------------ access control
@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-ACL-001")
@pytest.mark.parametrize("path", PROTECTED)
def test_protected_endpoint_requires_login(path):
    status, data, _ = call("GET", path)
    assert status == 401, f"GET {path} without a token returned {status}: {str(data)[:120]}"


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-ACL-002")
@pytest.mark.parametrize("bad", ["garbage", "a.b.c", "Bearer"], ids=["garbage", "fake-jwt", "word-bearer"])
def test_invalid_token_is_rejected(bad):
    status, _, _ = call("GET", "/projects", token=bad)
    assert status == 401, f"invalid token {bad!r} returned {status}"


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-ACL-003")
def test_tampered_token_signature_is_rejected(token):
    head, body, sig = token.split(".")
    forged = ".".join([head, body, sig[:-3] + ("AAA" if not sig.endswith("AAA") else "BBB")])
    status, _, _ = call("GET", "/auth/me", token=forged)
    assert status == 401, f"a token with a changed signature was accepted (HTTP {status})"


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-ACL-004")
def test_unknown_api_route_returns_json_404_not_a_stack_trace(token):
    status, data, _ = call("GET", "/this-route-does-not-exist", token)
    assert status == 404
    assert "Traceback" not in json.dumps(data) and "File \"" not in json.dumps(data)


# --------------------------------------------------------------------------------------- roles and permissions
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-ROL-001")
def test_every_role_has_key_label_and_permissions(roles):
    assert len(roles) >= 8, f"only {len(roles)} roles returned"
    keys = [r["key"] for r in roles]
    assert len(keys) == len(set(keys)), "duplicate role keys"
    for r in roles:
        assert r["label"].strip(), f"role {r['key']} has no label"
        assert isinstance(r["permissions"], list) and r["permissions"], f"role {r['key']} has no permissions"


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-ROL-002")
def test_permissions_follow_least_privilege(roles):
    by = {r["key"]: set(r["permissions"]) for r in roles}
    for key, perms in by.items():
        assert perms <= KNOWN_PERMISSIONS, f"{key} has unknown permissions {perms - KNOWN_PERMISSIONS}"
        assert "view" in perms, f"{key} cannot even view"
    # people who only build or analyse must not be able to approve, override or manage the team
    for key in ("ba", "dev"):
        if key in by:
            assert not by[key] & {"approve", "override", "manage_team", "publish_playbooks"}, f"{key} is over-privileged: {by[key]}"
    # team management is reserved for admin and project manager
    managers = {k for k, p in by.items() if "manage_team" in p}
    assert managers <= {"admin", "pm"}, f"unexpected roles can manage the team: {managers}"


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-ROL-003")
def test_memberships_use_existing_projects_and_roles(get, projects, roles):
    me = get("/auth/me")
    project_ids = {p["id"]: p["key"] for p in projects}
    role_keys = {r["key"] for r in roles}
    for m in me["memberships"]:
        assert m["project_id"] in project_ids, f"membership points at unknown project {m['project_key']}"
        assert project_ids[m["project_id"]] == m["project_key"], "project key differs between /auth/me and /projects"
        assert set(m["roles"]) <= role_keys, f"unknown roles {set(m['roles']) - role_keys} on {m['project_key']}"


# ---------------------------------------------------------------------------------------------- projects
@pytest.mark.smoke
@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-PRJ-001")
def test_projects_have_unique_ids_and_keys(projects):
    assert projects, "no projects returned for the admin"
    for p in projects:
        for f in ("id", "key", "name"):
            assert str(p.get(f, "")).strip(), f"project {p} is missing {f}"
        assert re.fullmatch(r"[A-Za-z0-9_-]{2,16}", p["key"]), f"odd project key {p['key']!r}"
    assert len({p["id"] for p in projects}) == len(projects), "duplicate project ids"
    assert len({p["key"] for p in projects}) == len(projects), "duplicate project keys"


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-PRJ-002")
def test_project_detail_matches_the_list(get, projects):
    for p in projects[:5]:
        d = get(f"/projects/{p['id']}")
        for f in ("id", "key", "name", "client", "industry"):
            assert d.get(f) == p.get(f), f"{p['key']}: {f} differs between list and detail"


@pytest.mark.p2
@pytest.mark.functional
@pytest.mark.tc("TC-STU-PRJ-003")
def test_unknown_project_returns_404_not_a_server_error(token):
    status, _, _ = call("GET", "/projects/00000000-0000-0000-0000-000000000000", token)
    assert status in (404, 422), f"unknown project returned {status}"
    status, _, _ = call("GET", "/projects/not-a-uuid", token)
    assert 400 <= status < 500, f"bad project id returned {status}"


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-PRJ-004")
def test_each_project_exposes_settings_connectors_and_steering(get, projects):
    for p in projects[:3]:
        settings = get(f"/projects/{p['id']}/settings")
        assert settings and all(s.get("name") and s.get("label") for s in settings), f"{p['key']}: incomplete settings"
        connectors = get(f"/projects/{p['id']}/connectors")
        assert all(c.get("key") and c.get("name") and c.get("status") for c in connectors), f"{p['key']}: incomplete connectors"
        steering = get(f"/projects/{p['id']}/steering")
        assert "guardrails" in steering and "version" in steering, f"{p['key']}: steering document incomplete"


@pytest.mark.p2
@pytest.mark.functional
@pytest.mark.tc("TC-STU-PRJ-005")
def test_each_project_lists_its_runs(get, projects):
    for p in projects:
        runs = get(f"/projects/{p['id']}/runs")
        assert isinstance(runs, list)
        for r in runs[:10]:
            assert r.get("id") and r.get("status"), f"{p['key']}: run without id or status"


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-USR-001")
def test_user_list_is_consistent(get):
    data = get("/users")
    items = data["items"]
    assert data["total"] == len(items), "total does not match the number of users returned"
    emails = [u["email"].lower() for u in items]
    assert len(emails) == len(set(emails)), "duplicate user emails"
    assert all("@" in e for e in emails)
    assert not any("password" in json.dumps(u).lower() for u in items), "a user record exposes password data"


# ------------------------------------------------------------------------------- agents, skills, playbooks
@pytest.mark.p1
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-AGT-001")
def test_agents_have_a_valid_tier_and_model(get):
    agents = get("/agents")
    assert len(agents) >= 10, f"only {len(agents)} agents"
    assert len({a["key"] for a in agents}) == len(agents), "duplicate agent keys"
    for a in agents:
        assert a["tier"] in ("strong", "medium", "fast"), f"{a['key']} has tier {a['tier']!r}"
        assert re.fullmatch(r"[\w.-]+/[\w.:-]+", a["model"]), f"{a['key']} has odd model id {a['model']!r}"
        assert a["name"].strip() and a["description"].strip()


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-AGT-002")
def test_every_skill_belongs_to_a_known_agent(get):
    agent_keys = {a["key"] for a in get("/agents")}
    skills = get("/skills")
    assert len({s["key"] for s in skills}) == len(skills), "duplicate skill keys"
    orphans = [s["key"] for s in skills if s["agent_key"] not in agent_keys]
    assert not orphans, f"skills with an unknown agent: {orphans}"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-PLB-001")
def test_published_playbooks_have_steps_and_valid_gates(get):
    playbooks = get("/playbooks")
    assert len({p["key"] for p in playbooks}) == len(playbooks), "duplicate playbook keys"
    published = [p for p in playbooks if p["status"] == "published" and not p["archived"]]
    assert published, "no published playbooks"
    for p in published:
        assert p["steps"] > 0, f"{p['key']} has no steps"
        assert p["gates"] >= 0 and p["gates"] <= 3 * p["steps"], f"{p['key']}: {p['gates']} gates for {p['steps']} steps looks wrong"   # a step may be followed by several gates (e.g. security, then go-live)


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-PLB-002")
def test_main_delivery_playbooks_exist(get):
    names = " | ".join((p["key"] + " " + p["name"]).lower() for p in get("/playbooks"))
    for needle in ("pdlc", "bugfix", "change"):
        assert needle in names, f"no playbook matching {needle!r}"


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-PLB-003")
def test_playbook_detail_matches_its_summary(get):
    for p in get("/playbooks")[:6]:
        d = get(f"/playbooks/{p['key']}")
        assert d["key"] == p["key"] and d["published"]["name"] == p["name"], f"{p['key']}: detail differs from the list"


@pytest.mark.p1
@pytest.mark.functional
@pytest.mark.tc("TC-STU-PLB-004")
def test_every_playbook_step_uses_a_real_skill_and_every_human_gate_has_roles(get):
    skills = {s["key"] for s in get("/skills")}
    problems = []
    for p in get("/playbooks"):
        pub = get(f"/playbooks/{p['key']}").get("published")
        if not pub:
            continue
        flow = get(f"/playbooks/{p['key']}/versions/{pub['version']}")["flow"]
        for n in flow["nodes"]:
            if n["type"] == "step" and n.get("skill_key") not in skills:
                problems.append(f"{p['key']}: step '{n['id']}' uses skill '{n.get('skill_key')}' which does not exist")
            if n["type"] == "gate" and n.get("kind") == "H" and not n.get("roles"):
                problems.append(f"{p['key']}: human gate '{n['id']}' has no approver role")
    assert not problems, "; ".join(problems)


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-MOD-001")
def test_model_catalog_lists_providers_with_models(get):
    providers = get("/model-catalog/providers")
    assert len(providers) >= 5
    assert len({p["id"] for p in providers}) == len(providers), "duplicate provider ids"
    featured = [p for p in providers if p.get("featured")]
    assert featured and all(p["models"] > 0 for p in featured), "a featured provider has no models"
    first = featured[0]["id"]
    models = get(f"/model-catalog/providers/{first}/models")
    assert models, f"provider {first} lists no models"


# -------------------------------------------------------------------------------------- approvals and audit
@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-APR-001")
def test_pending_approvals_point_at_real_runs_and_projects(get, projects):
    project_ids = {p["id"] for p in projects}
    for a in get("/approvals"):
        assert a["id"] and a["run_id"], "approval without id or run"
        assert a["project_id"] in project_ids, f"approval {a['id']} belongs to an unknown project"
        run = get(f"/runs/{a['run_id']}")
        assert run["id"] == a["run_id"]


@pytest.mark.p2
@pytest.mark.data_consistency
@pytest.mark.tc("TC-STU-AUD-001")
def test_audit_log_entries_are_complete_and_newest_first(get):
    log = get("/audit")
    assert log, "audit log is empty"
    ids = [e["id"] for e in log]
    assert len(ids) == len(set(ids)), "duplicate audit ids"
    assert ids == sorted(ids, reverse=True), "audit log is not newest-first"
    for e in log:
        actor = e.get("actor") or {}                       # "actor" can be null for system events
        assert e.get("action") and actor.get("email"), (
            f"audit entry {e.get('id')} (action: {e.get('action')}) has no actor e-mail, actor value is {e.get('actor')!r}")


@pytest.mark.p2
@pytest.mark.validation
@pytest.mark.tc("TC-STU-AUD-002")
@pytest.mark.xfail(reason="Known issue: a negative limit makes the audit log return HTTP 500 instead of a 422 validation error.", strict=False)
def test_audit_log_rejects_a_negative_limit_with_a_validation_error(token):
    status, body, _ = call("GET", "/audit?limit=-1", token)
    assert status == 422, f"GET /audit?limit=-1 returned HTTP {status} (expected 422): {str(body)[:120]}"


# ----------------------------------------------------------------------------------------------- security
SECRET_PATTERNS = [r"sk-[A-Za-z0-9]{20,}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"AKIA[0-9A-Z]{16}", r"ghp_[A-Za-z0-9]{30,}",
                   r"xox[bp]-[A-Za-z0-9-]{20,}"]


@pytest.mark.p1
@pytest.mark.security
@pytest.mark.tc("TC-STU-SEC-001")
def test_configuration_responses_do_not_leak_secrets(get, projects):
    blobs = []
    for p in projects[:4]:
        for path in ("settings", "connectors", "model-providers", "steering"):
            blobs.append(json.dumps(get(f"/projects/{p['id']}/{path}")))
    blobs.append(json.dumps(get("/agents")))
    text = "\n".join(blobs)
    hits = [pat for pat in SECRET_PATTERNS if re.search(pat, text)]
    assert not hits, f"secret-looking values found in API responses: {hits}"


@pytest.mark.p2
@pytest.mark.security
@pytest.mark.tc("TC-STU-SEC-002")
def test_cors_does_not_allow_any_origin_with_credentials():
    status, _, headers = call("GET", "/healthz")
    h = {k.lower(): v for k, v in headers.items()}
    allow = h.get("access-control-allow-origin", "")
    assert not (allow == "*" and h.get("access-control-allow-credentials", "").lower() == "true"), "CORS allows every origin with credentials"


@pytest.mark.p3
@pytest.mark.security
@pytest.mark.tc("TC-STU-SEC-003")
@pytest.mark.xfail(reason="Known: the API schema (/api/v1/openapi.json) is readable without login on staging. "
                          "Close it in production.", strict=False)
def test_api_schema_is_not_public_without_login():
    status, data, _ = call("GET", "/openapi.json")
    status2, data2, _ = call("GET", "/openapi.json", token=None) if False else (None, None, None)
    status3, data3, _ = call("GET", BASE_URL + "/api/v1/openapi.json")
    assert status3 in (401, 403, 404), f"the API schema is public (HTTP {status3}); anyone can list every endpoint"
