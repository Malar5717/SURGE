"""Read-only smoke check for a running SURGE site.

Usage: python scripts/smoke_check.py https://your-site.example
"""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT_S = 90
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "same-origin",
    "permissions-policy": "camera=(self), geolocation=(self)",
}


def fetch(base, path, read_limit=None):
    """Return status, headers and body for one GET request."""
    url = urllib.parse.urljoin(base + "/", path.lstrip("/"))
    request = urllib.request.Request(url, headers={"User-Agent": "surge-smoke"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            body = response.read(read_limit) if read_limit else response.read()
            return response.status, response.headers, body
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()
    except urllib.error.URLError:
        return 0, {}, b""


def check(results, name, condition, detail=""):
    """Record one pass or fail line."""
    results.append(condition)
    print(("PASS " if condition else "FAIL ") + name + (f" - {detail}" if detail else ""))


def main():
    if len(sys.argv) != 2:
        print("Usage: python scripts/smoke_check.py https://your-site.example")
        raise SystemExit(2)

    base = sys.argv[1].rstrip("/")
    results = []

    status, headers, body = fetch(base, "/api/health")
    try:
        health = json.loads(body)
    except ValueError:
        health = {}
    check(
        results,
        "/api/health",
        status == 200
        and health.get("status") == "ok"
        and health.get("database") == "ok",
        f"HTTP {status}",
    )

    required_headers = {
        name: headers.get(name) for name in SECURITY_HEADERS
    }
    missing = [
        name
        for name, expected in SECURITY_HEADERS.items()
        if required_headers[name] != expected
    ]
    check(results, "security headers on /api/health", not missing, ", ".join(missing))

    status, headers, body = fetch(base, "/api/categories")
    try:
        categories = json.loads(body)
    except ValueError:
        categories = []
    check(
        results,
        "/api/categories",
        status == 200 and isinstance(categories, list) and len(categories) > 0,
        f"HTTP {status}, {len(categories)} items",
    )

    status, headers, body = fetch(base, "/api/incidents")
    try:
        incidents = json.loads(body)
    except ValueError:
        incidents = []
    check(
        results,
        "/api/incidents",
        status == 200 and isinstance(incidents, list) and len(incidents) > 0,
        f"HTTP {status}, {len(incidents)} items",
    )

    photo_url = incidents[0].get("photo_url") if incidents else None
    if photo_url:
        photo_status, photo_headers, photo_body = fetch(
            base, photo_url, read_limit=1024
        )
        content_type = photo_headers.get("content-type", "")
        check(
            results,
            "first incident photo",
            photo_status == 200
            and content_type.startswith("image/")
            and len(photo_body) > 0,
            f"HTTP {photo_status}, {content_type}",
        )
    else:
        check(results, "first incident photo", False, "no photo_url on the first incident")

    status, headers, body = fetch(base, "/")
    page = body.decode("utf-8", "replace")
    check(
        results,
        "app page at /",
        status == 200 and "SURGE" in page and 'id="root"' in page,
        f"HTTP {status}",
    )

    missing = [
        name
        for name, expected in SECURITY_HEADERS.items()
        if headers.get(name) != expected
    ]
    check(results, "security headers on /", not missing, ", ".join(missing))

    status, headers, body = fetch(base, "/sw.js")
    check(
        results,
        "/sw.js",
        status == 200
        and b"addEventListener" in body
        and headers.get("cache-control") == "no-cache",
        f"HTTP {status}",
    )

    status, headers, body = fetch(base, "/manifest.webmanifest")
    try:
        manifest = json.loads(body)
    except ValueError:
        manifest = {}
    check(
        results,
        "/manifest.webmanifest",
        status == 200
        and manifest.get("name") == "SURGE"
        and manifest.get("start_url") == "/"
        and headers.get("content-type", "").startswith("application/manifest+json"),
        f"HTTP {status}",
    )

    status, headers, body = fetch(base, "/docs")
    check(results, "/docs is off", status == 404, f"HTTP {status}")

    if all(results):
        print("\nAll checks passed.")
        return 0
    print(f"\n{results.count(False)} check(s) failed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
