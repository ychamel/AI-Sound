"""The one expected-failure exception shared by library code, CLI and MCP."""

from __future__ import annotations


class TideError(Exception):
    """Expected failure with a stable code, a location, and a practical remedy."""

    def __init__(self, code: str, path: str, message: str, hint: str = "") -> None:
        super().__init__(f"{code}: {path}: {message}")
        self.code = code
        self.path = path
        self.message = message
        self.hint = hint

    def as_dict(self) -> dict[str, str]:
        out = {"code": self.code, "path": self.path, "message": self.message}
        if self.hint:
            out["hint"] = self.hint
        return out
