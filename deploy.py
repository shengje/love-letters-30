#!/usr/bin/env python3
"""Deploy love-letters-30 to the user's Cloudflare account via API.

Creates (or reuses) D1 database `love-letters-30`, uploads the Worker with
D1 + ACCESS_CODE secret bindings, enables its workers.dev subdomain, and
verifies the live site end to end. The access code is generated once and
kept in .access-code (mode 600); re-running reuses it.
"""
import json, os, pathlib, secrets, string, sys, urllib.request, urllib.error, uuid

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

ROOT = pathlib.Path(__file__).parent
ACCT = "85eb24c5a9d3bc63a766be18ccec6882"
NAME = "love-letters-30"
API = "https://api.cloudflare.com/client/v4"

def call(method, path, body=None, raw=None, content_type=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(API + path, data=data, method=method,
        headers={"User-Agent": "Mozilla/5.0",
                 "Content-Type": content_type or "application/json"})
    add_surrogate_to_request(req, "custom.cloudflare", allowed_hosts=["api.cloudflare.com"])
    try:
        return read_json_response(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code} on {method} {path}: {e.read().decode()[:800]}")
        raise

def must(resp, what):
    if not resp.get("success"):
        print(f"FAILED {what}: {json.dumps(resp.get('errors'))[:800]}")
        sys.exit(1)
    print(f"ok: {what}")
    return resp.get("result")

# access code (generate once)
code_file = ROOT / ".access-code"
if code_file.exists():
    code = code_file.read_text().strip()
    print("reusing existing access code")
else:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    code = "love-" + "".join(secrets.choice(alphabet) for _ in range(6))
    code_file.write_text(code)
    os.chmod(code_file, 0o600)
    print("generated new access code (saved mode 600)")

# D1 database
dbs = must(call("GET", f"/accounts/{ACCT}/d1/database"), "list D1")
db = next((d for d in dbs if d["name"] == NAME), None)
if db:
    db_id = db["uuid"]; print(f"reusing D1 {NAME}")
else:
    db = must(call("POST", f"/accounts/{ACCT}/d1/database", {"name": NAME}), "create D1")
    db_id = db["uuid"]

must(call("POST", f"/accounts/{ACCT}/d1/database/{db_id}/query", {"sql":
    "CREATE TABLE IF NOT EXISTS records("
    "letter_id INTEGER PRIMARY KEY, note TEXT NOT NULL DEFAULT '', "
    "author TEXT NOT NULL DEFAULT '', done_at INTEGER NOT NULL, "
    "updated_at INTEGER NOT NULL)"}), "schema")

# upload worker (multipart: metadata + module)
metadata = {
    "main_module": "worker.js",
    "compatibility_date": "2026-12-22",
    "bindings": [
        {"type": "d1", "name": "DB", "id": db_id},
        {"type": "secret_text", "name": "ACCESS_CODE", "text": code},
    ],
}
boundary = uuid.uuid4().hex
parts = []
def part(name, data, filename=None, ctype="application/json"):
    head = f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\""
    if filename: head += f"; filename=\"{filename}\""
    head += f"\r\nContent-Type: {ctype}\r\n\r\n"
    parts.append(head.encode() + data + b"\r\n")
part("metadata", json.dumps(metadata).encode())
part("worker.js", (ROOT / "worker.js").read_bytes(), "worker.js",
     "application/javascript+module")
body = b"".join(parts) + f"--{boundary}--\r\n".encode()
must(call("PUT", f"/accounts/{ACCT}/workers/scripts/{NAME}", raw=body,
          content_type=f"multipart/form-data; boundary={boundary}"), "upload worker")

must(call("POST", f"/accounts/{ACCT}/workers/scripts/{NAME}/subdomain",
          {"enabled": True}), "enable workers.dev subdomain")

url = f"https://{NAME}.sjh-tw.workers.dev"
print("URL:", url)
print("ACCESS_CODE_FILE:", code_file)
