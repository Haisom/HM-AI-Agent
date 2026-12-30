"""Small, source-linked GitHub reports and explicit confirmation of writes."""
from datetime import datetime, timezone
import json
import re
import secrets

from src.domain.github import operation, repository, require
from src.domain.project import ToolError
from src.infrastructure.tools import github as api

SENSITIVE = re.compile(r"(?:gh[pousr]_|github_pat_|sk-)[\w.+=/-]{12,}|-----BEGIN [^\n]*PRIVATE KEY-----", re.I)


def confirm(description, prompt):
    require(prompt is not None, "A local, interactive terminal is required.")
    challenge = "approve " + secrets.token_hex(3)
    print(description, flush=True)
    require(prompt(f"Type {challenge} or press Enter to cancel: ") == challenge, "Cancelled. Nothing sent.")


def _summary(row, fields):
    require(isinstance(row, dict))
    result = {}
    for field in fields.split():
        value = row
        for key in field.split("."):
            value = value.get(key) if isinstance(value, dict) else None
        if isinstance(value, str):
            value = " ".join("".join(c if c.isprintable() else " " for c in value).split())
            value = SENSITIVE.sub("[redacted]", value)
            result[field] = value[:600] + ("..." if len(value) > 600 else "")
        elif type(value) in (bool, int):
            result[field] = value
    require(result)
    return result


def _report(repo, op, result):
    source = f"https://api.github.com/repos/{repo}{op.path}"
    action = op.action
    if action == "checks":
        require(isinstance(result, dict))
        result = result.get("check_runs")
    if action in ("issues", "pulls", "commits", "checks"):
        require(isinstance(result, list))
        fields = {"issues": "number title state user.login", "pulls": "number title draft head.ref base.ref",
                  "commits": "sha commit.message commit.author.date", "checks": "name status conclusion head_sha"}
        data = [_summary(item, fields[action]) for item in result]
        if action == "issues":
            for item, row in zip(data, result):
                item["kind"] = "pull" if "pull_request" in row else "issue"
    else:
        fields = {"repo": "full_name description default_branch private pushed_at",
                  "issue": "number title state user.login body",
                  "pull": "number title state draft merged head.ref head.sha base.ref body",
                  "branch": "ref object.sha", "pr": "number state title head.ref base.ref",
                  "comment": "id user.login created_at"}
        data = _summary(result, fields[action])
        if action == "repo":
            require(str(data.get("full_name")).casefold() == repo.casefold())
        if action == "branch":
            details = dict(op.payload)
            require(data.get("ref") == details["ref"] and data.get("object.sha") == details["sha"])
            source = f"https://github.com/{repo}/tree/{details['ref'][11:]}"
        if action in ("pr", "pull", "issue"):
            require(type(data.get("number")) is int)
            if action == "pr":
                details = dict(op.payload)
                require(data.get("head.ref") == details["head"] and data.get("base.ref") == details["base"])
            else:
                require(str(data["number"]) == op.path.rsplit("/", 1)[1])
            kind = "issues" if action == "issue" else "pull"
            source = f"https://github.com/{repo}/{kind}/{data['number']}"
        if action == "comment":
            require(type(data.get("id")) is int)
            source = f"https://github.com/{repo}/issues/{op.path.split('/')[2]}#issuecomment-{data['id']}"
    return {"repository": repo, "action": action, "source": source,
            "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"), "result": data}


def job(repo, command):
    repo = repository(repo)
    op = operation(command, read_only=True)
    token = api.installation_token(repo, op)
    return _report(repo, op, api.request(repo, op, token))


def interactive(repo, command, account, token, prompt):
    repo = repository(repo)
    op = operation(command)
    if op.write:
        require(token.startswith("ghu_") and prompt is not None, "Writes require a local user session.")
        body = json.dumps(dict(op.payload), ensure_ascii=False, indent=2)
        require(not SENSITIVE.search(body),
                "Possible secret. Remove it before posting.")
        confirm(f"Post as {account} to https://api.github.com/repos/{repo}{op.path}\n"
                f"{body}\nThis may notify users or trigger workflows.", prompt)
    try:
        return _report(repo, op, api.request(repo, op, token))
    except ToolError:
        if op.write:
            raise ToolError("Write could not be confirmed. Check GitHub before trying again. No retry sent.") from None
        raise
