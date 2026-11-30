"""Read-only production smoke checks. Never starts paid provider research."""
import argparse
import json
import urllib.error
import urllib.request
from urllib.parse import urlparse


def request(url, *, method="GET", headers=None):
    req = urllib.request.Request(url, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-url", required=True)
    parser.add_argument("--api-url", required=True)
    args = parser.parse_args()
    web, api = args.web_url.rstrip("/"), args.api_url.rstrip("/")
    for origin in (web, api):
        parsed = urlparse(origin)
        if parsed.scheme != "https" or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
            parser.error("Supply an HTTPS origin without a path, query or credentials")
        if parsed.username or parsed.password:
            parser.error("Credentials must never be embedded in URLs")
    results = []

    def check(label, condition, status):
        results.append({"check": label, "passed": bool(condition), "status": status})

    for path in ("/", "/login", "/sample"):
        status, _, _ = request(web + path)
        check("frontend " + path, status == 200, status)

    health_flags = ("auth_configured", "scrapingdog_configured", "llm_configured")
    for label, origin, prefix in (("backend", api, ""), ("gateway", web, "/api/procurement")):
        status, _, data = request(origin + prefix + "/api/v1/health")
        try:
            body = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            body = {}
        check(label + " configured health", status == 200 and body.get("status") == "ok"
              and body.get("storage_backend") == "supabase"
              and all(body.get(flag) is True for flag in health_flags), status)
        status, _, _ = request(origin + prefix + "/api/v1/ready")
        check(label + " rejects unauthenticated private access", status == 401, status)

    status, headers, _ = request(api + "/api/v1/health", method="OPTIONS", headers={
        "Origin": web, "Access-Control-Request-Method": "GET"})
    check("CORS allows production origin", status == 200 and headers.get("Access-Control-Allow-Origin") == web, status)
    status, headers, _ = request(api + "/api/v1/health", method="OPTIONS", headers={
        "Origin": "https://untrusted.invalid", "Access-Control-Request-Method": "GET"})
    check("CORS rejects unrelated origin", headers.get("Access-Control-Allow-Origin") is None, status)
    status, _, _ = request(web + "/api/procurement/api/v1/projects", method="POST", headers={"Origin": "https://untrusted.invalid"})
    check("gateway rejects cross-site writes", status == 403, status)
    status, _, _ = request(web + "/api/procurement/api/v1/projects", method="POST", headers={"Origin": web})
    check("gateway accepts correct origin then requires login", status == 401, status)
    print(json.dumps({"web_url": web, "api_url": api, "checks": results,
                      "authenticated_and_live_provider_checks": "require a signed-in browser; not covered here"}, indent=2))
    return 0 if all(result["passed"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
