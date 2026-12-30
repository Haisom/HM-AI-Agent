"""Fixed GitHub.com endpoints. Never persist or log bearer tokens or API bodies."""
import base64
import json
import os
import re
import subprocess
import time
from urllib.parse import urlencode

from src.domain.github import repository, require
from src.domain.project import ToolError
from src.domain.web import Resource
from src.infrastructure.ai.lan import _openssl, _protected_folder
from src.infrastructure.ai.local import LOCAL
from src.infrastructure.tools.https import exchange
from src.infrastructure.tools.workspace import inspect

VERIFY = "https://github.com/login/device"
API = "api.github.com"


def prepare_folder():
    LOCAL.mkdir(exist_ok=True)
    inspect(LOCAL)
    folder = LOCAL / "github"
    require(not folder.exists(), "The GitHub directory already exists. No changes made.")
    _protected_folder(folder)
    return folder


def _request(host, path, *, token=None, payload=None):
    headers = {"Accept": "application/json"}
    if host == API:
        headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10",
                        "Authorization": "Bearer " + token})
    else:
        require(host == "github.com" and token is None and path in (
            "/login/device/code", "/login/oauth/access_token"))
    body = None
    if payload is not None:
        if host == API:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, ensure_ascii=False).encode()
        else:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urlencode(payload).encode("ascii")
    media, data = exchange(Resource(host, path), method="GET" if body is None else "POST",
                           headers=headers, body=body, expected=201 if host == API and body else 200,
                           limit=1024*1024)
    require(media == "application/json")
    try:
        return json.loads(data.decode("utf8"))
    except (ValueError, RecursionError):
        raise ToolError("Invalid GitHub JSON. No automatic retry.") from None


def _setting(name):
    override = os.environ.get("HAISOM_GITHUB_" + name)
    if override is not None:
        return override
    file = LOCAL / "github" / ("job.json" if name.startswith("JOB_") else "interactive.json")
    try:
        inspect(LOCAL)
        inspect(file.parent)
        require(inspect(file).st_size <= 4096, "Invalid local app configuration.")
        data = json.loads(file.read_text("utf8"))
        require(isinstance(data, dict) and isinstance(data.get(name), str), "Invalid local app configuration.")
        return data[name]
    except FileNotFoundError:
        return ""
    except (OSError, ValueError):
        raise ToolError("Check the local GitHub App configuration.") from None


def _client_id(name):
    value = _setting(name)
    require(re.fullmatch(r"Iv[A-Za-z0-9.]{6,62}", value),
            f"Set HAISOM_GITHUB_{name} to your GitHub App client ID. See docs/github.md.")
    return value


def _token(value, prefix):
    # Installation tokens can use a long stateless format. Treat the rest as opaque.
    require(isinstance(value, str) and value.startswith(prefix)
            and re.fullmatch(r"[A-Za-z0-9_.~+/=-]{16,8192}", value), "Invalid GitHub App token response.")
    return value


def device_login(announce=print):
    client_id = _client_id("CLIENT_ID")
    info = _request("github.com", "/login/device/code", payload={"client_id": client_id})
    require(isinstance(info, dict) and info.get("verification_uri") == VERIFY
            and isinstance(info.get("user_code"), str) and re.fullmatch("[A-Z0-9]{4}-[A-Z0-9]{4}", info["user_code"])
            and isinstance(info.get("device_code"), str) and re.fullmatch("[A-Za-z0-9_-]{40}", info["device_code"])
            and type(info.get("expires_in")) is int and 0 < info["expires_in"] <= 900
            and type(info.get("interval")) is int and 1 <= info["interval"] <= 900,
            "Check the GitHub App client ID and enable device flow.")
    announce(f"Open {VERIFY} and enter {info['user_code']} for your own GitHub App only. "
             "Keep this code private. Ctrl+C to cancel.", flush=True)
    deadline = time.monotonic() + info["expires_in"]
    interval = info["interval"]
    while time.monotonic() + interval < deadline:
        time.sleep(interval)
        if time.monotonic() >= deadline:
            break
        result = _request("github.com", "/login/oauth/access_token", payload={
            "client_id": client_id, "device_code": info["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        })
        require(isinstance(result, dict))
        error = result.get("error")
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            proposed = result.get("interval", 0)
            require(type(proposed) is int)
            interval = max(proposed, interval + 5)
            continue
        require(not error, "GitHub sign-in denied, expired or unavailable.")
        token = _token(result.get("access_token"), "ghu_")
        user = _request(API, "/user", token=token)
        require(isinstance(user, dict) and isinstance(user.get("login"), str)
                and re.fullmatch("[a-zA-Z0-9_-]{1,100}", user["login"]))
        return user["login"], token
    raise ToolError("GitHub device code expired. Sign in again.")


def _encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def _app_jwt(client_id):
    # GitHub App private key stays in the protected installation folder.
    now = int(time.time())
    header = _encode(b'{"alg":"RS256","typ":"JWT"}')
    claims = _encode(json.dumps({"iat": now-60, "exp": now+300, "iss": client_id}).encode())
    signing_input = header + b"." + claims
    folder = LOCAL / "github"
    try:
        inspect(LOCAL)
        inspect(folder)
        key = inspect(folder / "app.pem")
        require(0 < key.st_size <= 16384 and (os.name == "nt" or not key.st_mode & 0o077),
                "Use a private, readable GitHub App key.")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("OPENSSL_", "MSYS2_", "HAISOM_"))}
        result = subprocess.run([_openssl(), "dgst", "-sha256", "-sign", "app.pem", "-passin", "pass:"],
                                cwd=folder, input=signing_input, capture_output=True, check=True, env=env,
                                timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        raise ToolError("Could not sign with .local/github/app.pem. Check the key and OpenSSL 3.") from None
    return (signing_input + b"." + _encode(result.stdout)).decode("ascii")


def installation_token(repo, op):
    repository(repo)
    require(not op.write and op.permission in {"metadata", "issues", "pull_requests", "contents", "checks"},
            "Installation jobs can only read.")
    scope = _setting("JOB_REPO")
    owner, name = repo.split("/")
    require(scope.casefold() in {repo.casefold(), owner.casefold() + "/*"},
            "Choose a repository allowed by HAISOM_GITHUB_JOB_REPO.")
    jwt = _app_jwt(_client_id("JOB_CLIENT_ID"))
    installation = _request(API, "/repos/" + repo + "/installation", token=jwt)
    require(isinstance(installation, dict) and type(installation.get("id")) is int and installation["id"] > 0
            and not installation.get("suspended_at") and isinstance(installation.get("account"), dict)
            and str(installation["account"].get("login")).casefold() == owner.casefold(),
            "No active installation for this repository owner.")
    allowed = {"metadata": "read", op.permission: "read"}
    result = _request(API, f"/app/installations/{installation['id']}/access_tokens",
                      token=jwt, payload={"repositories": [name], "permissions": allowed})
    require(isinstance(result, dict) and isinstance(result.get("permissions"), dict)
            and result["permissions"].get(op.permission) == "read"
            and all(allowed.get(k) == v == "read" for k, v in result["permissions"].items()),
            "GitHub did not return the requested read-only permissions.")
    if "repositories" in result:
        rows = result["repositories"]
        require(isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict)
                and str(rows[0].get("full_name")).casefold() == repo.casefold(),
                "Unexpected repository grant.")
    return _token(result.get("token"), "ghs_")


def request(repo, op, token):
    require(not op.write or token.startswith("ghu_"), "Writes require interactive user authorization.")
    return _request(API, "/repos/" + repo + op.path, token=token,
                    payload=dict(op.payload) if op.write else None)
