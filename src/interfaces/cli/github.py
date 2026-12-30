"""Explicit GitHub App mode, independent from chat, AI peers, tasks and LAN."""
import argparse
import json
import sys

from src.application.github import confirm, interactive, job
from src.domain.github import HELP, repository, require
from src.domain.project import ToolError
from src.infrastructure.tools.github import device_login, prepare_folder


def launch(args, *, enabled):
    parser = argparse.ArgumentParser(prog="haisom --github", allow_abbrev=False,
                                     description="Use --online before --github to allow GitHub App requests.",
                                     epilog=HELP)
    parser.add_argument("repository", metavar="OWNER/REPO", help="Use init instead to prepare local key storage")
    parser.add_argument("--read", nargs="+", metavar="COMMAND", help="One read-only installation job")
    options = parser.parse_args(args)
    if options.repository == "init":
        require(not options.read, "Use --github init by itself.")
        print("Private directory for the app.pem installation key:", prepare_folder())
        return 0
    repo = repository(options.repository)
    require(enabled, "Offline. Use --online --github OWNER/REPO to enable GitHub for this invocation.")
    if options.read:
        print(json.dumps(job(repo, " ".join(options.read))))
        return 0
    require(sys.stdin.isatty() and sys.stdout.isatty(), "Sign-in requires an interactive terminal.")
    confirm(f"Sign in at github.com and read your identity and {repo} via api.github.com.\n"
            "Each write needs separate confirmation.", input)
    account, token = device_login()
    print(f"Signed in as {account} | repository {repo}\n{HELP}")
    while True:
        command = input("GitHub> ").strip()
        if command in ("exit", "quit"):
            return 0
        if command in ("", "help"):
            print(HELP)
            continue
        try:
            report = interactive(repo, command, account, token, input)
            print(json.dumps(report, ensure_ascii=False, indent=2))
        except ToolError as exc:
            print(f"GitHub error: {exc}", file=sys.stderr)
            if "HTTP 401" in str(exc):
                return 1
