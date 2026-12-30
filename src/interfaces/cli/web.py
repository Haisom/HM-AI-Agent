"""One confirmation per explicitly requested URL. No model or tool dispatch."""
import sys

from src.application.web import fetch


def run(url, enabled):
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    result = fetch(url, enabled=enabled, confirm=input if interactive else None)
    print(result.report())
    return result
