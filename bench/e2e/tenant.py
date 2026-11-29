"""Create the isolated e2e tenant through the backend's REST API: one elder copied from maga/amma (people, routines,
profile, settings incl. experts_enabled) plus a guardian, so the emulator never connects as maga/amma or maga/appa.

    python3 bench/e2e/tenant.py            # idempotent: skips rows that already exist (409)
"""

import json
import sys
import urllib.error
import urllib.request

B = "http://127.0.0.1:8700/v1"
SRC, T, ELDER, GUARD = "maga/users/amma", "e2e", "amma_e2e", "siddarth"
# `tenant.py amma_e2e2 HH:MM`: a second elder whose Metformin is due at HH:MM, so a dose logged now counts as today's
if len(sys.argv) > 1:
    ELDER = sys.argv[1]
MET_AT = sys.argv[2] if len(sys.argv) > 2 else None


def call(method, path, body=None):
    req = urllib.request.Request(
        f"{B}/{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:200]


def get(path):
    return call("GET", path)[1]


def made(what, res):
    print(f"{what}: {res[0]}", "" if res[0] in (200, 201) else res[1])


if __name__ == "__main__":
    src = f"tenants/{SRC}"
    amma = get("tenants/maga/users/amma")
    made("tenant", call("POST", "tenants", {"id": T, "name": "E2E test (bench/e2e)"}))
    made("household", call("POST", f"tenants/{T}/households", {"id": "home", "name": "Home"}))
    made(
        "elder",
        call(
            "POST",
            f"tenants/{T}/users",
            {
                "id": ELDER,
                "name": amma["name"],
                "role": "elder",
                "lang": amma["lang"],
                "mode": amma["mode"],
                "household": "home",
                "aliases": amma["aliases"],
            },
        ),
    )
    made(
        "guardian",
        call(
            "POST",
            f"tenants/{T}/users",
            {"id": GUARD, "name": "Siddarth", "role": "guardian", "lang": "en-IN", "household": "home", "aliases": ["Sid", "सिद्धार्थ"]},
        ),
    )
    if get(f"tenants/{T}/users/{ELDER}/people") == []:  # only on a fresh tenant: rows have no natural key
        for p in get(f"{src}/people"):
            made(
                f"person {p['name']}",
                call("POST", f"tenants/{T}/users/{ELDER}/people", {k: p[k] for k in ("name", "relation", "phone", "aliases", "notes")}),
            )
        for r in get(f"{src}/routines"):
            made(
                f"routine {r['title']}",
                call("POST", f"tenants/{T}/users/{ELDER}/routines", {k: r[k] for k in ("title", "kind", "schedule", "details")}),
            )
        for s in ("medications", "relations", "conditions", "doctors", "preferences", "places"):
            for row in get(f"{src}/profile/{s}"):
                d = row["data"]
                if s == "medications" and MET_AT and d["name"] == "Metformin":
                    d = d | {"times": [MET_AT]}
                made(f"{s} {list(d.values())[0]}", call("POST", f"tenants/{T}/users/{ELDER}/profile/{s}", d))
    made("settings", call("PATCH", f"tenants/{T}/users/{ELDER}/settings", get(f"{src}/settings")))
    print(json.dumps(get(f"tenants/{T}/users/{ELDER}/settings"), ensure_ascii=False))
    sys.exit(0)
