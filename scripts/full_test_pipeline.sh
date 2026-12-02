#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_URL="${BACKEND_URL:-http://localhost:8008}"
FRONTEND_URL="${FRONTEND_URL:-http://localhost:5173}"
ADMIN_EMAIL="${ADMIN_EMAIL:-admin@solshare.com}"
ADMIN_PASS="${ADMIN_PASS:-Admin123}"

echo "============================================================"
echo "  LMS Full & Final Pre-Deployment Testing Pipeline"
echo "============================================================"

echo ""
echo "[1/5] Backend Unit & Integration Suite (pytest)..."
(cd "$ROOT_DIR/backend" && venv/bin/pytest -q)

echo ""
echo "[2/5] Frontend Lint (oxlint) & Unit Tests (vitest)..."
(cd "$ROOT_DIR/frontend" && npx oxlint src/ && npm test)

echo ""
echo "[3/5] Frontend Production Build (vite build)..."
(cd "$ROOT_DIR/frontend" && npm run build >/dev/null && echo "Frontend build OK")

echo ""
echo "[4/5] Docker Compose Config & Live Container Health..."
(cd "$ROOT_DIR" && docker compose config --quiet && echo "docker-compose.yml OK")
curl -fsS "$BACKEND_URL/health" | grep -q '"status":"ok"' && echo "Backend health OK ($BACKEND_URL)"
curl -fsS -o /dev/null "$FRONTEND_URL/" && echo "Frontend serving OK ($FRONTEND_URL)"

echo ""
echo "[5/5] Live End-to-End JWT, Auth, Endpoint & Dry-Run Pipeline..."
BACKEND_URL="$BACKEND_URL" FRONTEND_URL="$FRONTEND_URL" ADMIN_EMAIL="$ADMIN_EMAIL" ADMIN_PASS="$ADMIN_PASS" python3 - <<'PY'
import http.cookiejar
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid

BASE = os.environ["BACKEND_URL"]
ORIGIN = os.environ["FRONTEND_URL"]
EMAIL = os.environ["ADMIN_EMAIL"]
PASS = os.environ["ADMIN_PASS"]

cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

def req(method, path, token=None, data=None, headers=None):
    hdrs = {"Origin": ORIGIN}
    if headers:
        hdrs.update(headers)
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    body = data.encode() if isinstance(data, str) else data
    r = urllib.request.Request(f"{BASE}{path}", data=body, headers=hdrs, method=method)
    try:
        with opener.open(r, timeout=20) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()

# 1. 401 Auth Guards
for path in ["/auth/me", "/employees", "/admin/seed/status", "/admin/seed/admins", "/reports/balances", "/admin/audit-log"]:
    s1, _, _ = req("GET", path)
    s2, _, _ = req("GET", path, token="invalid.jwt.token")
    assert s1 == 401 and s2 == 401, f"401 guard failed on {path}: {s1}, {s2}"
print("  [PASS] 401 auth guards (6/6 protected routes)")

# 2. JWT Login + Refresh Rotation
st, _, raw = req(
    "POST",
    "/auth/login",
    data=urllib.parse.urlencode({"username": EMAIL, "password": PASS}),
    headers={"Content-Type": "application/x-www-form-urlencoded"},
)
assert st == 200, f"Login failed: {st} {raw}"
tok1 = json.loads(raw)["access_token"]
assert len(tok1.split(".")) == 3

st, _, raw = req("POST", "/auth/refresh")
assert st == 200, f"Refresh failed: {st} {raw}"
tok2 = json.loads(raw)["access_token"]
assert len(tok2.split(".")) == 3

st, _, raw = req("GET", "/auth/me", token=tok2)
assert st == 200
me = json.loads(raw)
assert me.get("is_super_admin") is True, f"Expected is_super_admin=True, got {me}"
print("  [PASS] JWT login, cookie refresh rotation, and /auth/me")

# 3. All 27 Authenticated GET Endpoints
endpoints = [
    "/auth/me",
    "/auth/sessions",
    "/divisions",
    "/departments",
    "/employees",
    "/leave-years",
    "/leave-types",
    "/leave-balances/me",
    "/leave-balances/team",
    "/leave-balances/team/stats",
    "/leave-requests/me",
    "/leave-requests",
    "/approvals/inbox",
    "/approvals/inbox/count",
    "/holidays",
    "/weekends/global",
    "/calendar/preview?start_date=2026-11-01&end_date=2026-11-30&day_type=FULL_DAY",
    "/calendar/archive/summary",
    "/reports/balances",
    "/reports/history",
    "/admin/emails",
    "/admin/audit-log",
    "/admin/seed/status",
    "/admin/seed/template?format=xlsx",
    "/admin/seed/admins",
    "/notification-assignments",
    "/approvers/me",
]
for ep in endpoints:
    st, _, _ = req("GET", ep, token=tok2)
    assert st == 200, f"GET {ep} returned {st}"
print(f"  [PASS] All {len(endpoints)}/{len(endpoints)} authenticated GET endpoints -> 200 OK")

# 4. Live XLSX Template Download + Dry-Run Import Round-Trip (no DB write)
st, _, xlsx_bytes = req("GET", "/admin/seed/template?format=xlsx", token=tok2)
assert st == 200 and len(xlsx_bytes) > 1000
boundary = uuid.uuid4().hex
parts = [
    f"--{boundary}\r\nContent-Disposition: form-data; name=\"import_kind\"\r\n\r\nauto\r\n".encode(),
    f"--{boundary}\r\nContent-Disposition: form-data; name=\"dry_run\"\r\n\r\ntrue\r\n".encode(),
    (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"template.xlsx\"\r\n"
        f"Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n"
    ).encode() + xlsx_bytes + f"\r\n--{boundary}--\r\n".encode(),
]
st, _, raw = req(
    "POST",
    "/admin/seed/import",
    token=tok2,
    data=b"".join(parts),
    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
)
assert st == 200, f"XLSX dry-run import failed: {st} {raw}"
dry = json.loads(raw)
assert dry.get("dry_run") is True
print("  [PASS] Live XLSX template -> Dry-Run import round-trip (200 OK, rolled back)")

# 5. Remote DB Schema Validation Error Handling (returns clean 400 + CORS, never 500)
st, hdrs, raw = req(
    "POST",
    "/admin/seed/remote-sync?dry_run=true",
    token=tok2,
    data=json.dumps({"remote_db_url": "invalid://not-a-postgres-url"}),
    headers={"Content-Type": "application/json"},
)
assert st == 400, f"Expected 400 for invalid DB URL, got {st}"
assert "access-control-allow-origin" in {k.lower() for k in hdrs}, "Missing CORS header on 400"
print("  [PASS] Remote DB validation returns clean 400 + CORS headers")

# 6. Logout
st, _, _ = req("POST", "/auth/logout", token=tok2)
assert st in (200, 204), f"Logout failed: {st}"
print("  [PASS] Session logout cleanup (204)")
PY

echo ""
echo "============================================================"
echo "  ALL 5 STAGES PASSED — READY FOR DEPLOYMENT"
echo "============================================================"
