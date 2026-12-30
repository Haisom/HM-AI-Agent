"""Compatibility entry point for the original local tool loop."""
from src.application.tools import LocalTools, parse
from src.domain.project import ToolError
from src.infrastructure.tools.workspace import Workspace


def run_agent(user_input: str, tools=None):
    try:
        request = parse(user_input, strict=True)
        if request.name == "explain":
            raise ToolError("Use /explain in chat. The tools loop runs without a model.")
        return {"result": (tools or LocalTools(Workspace())).execute(request)}
    except ToolError as exc:
        return {"error": str(exc)}
