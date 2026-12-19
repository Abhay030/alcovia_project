"""Error envelope shared by every tool."""

ERROR_CODES = ("forbidden", "not_found", "invalid_request", "needs_clarification")


class ToolError(Exception):
    """A refusal or failure that is safe to show to the calling model."""

    def __init__(self, code: str, message: str):
        if code not in ERROR_CODES:
            raise ValueError(f"Unknown error code: {code}")
        super().__init__(message)
        self.code = code
        self.message = message

    def to_response(self) -> dict:
        return {"ok": False, "error": {"code": self.code, "message": self.message}}


def ok(data: dict) -> dict:
    return {"ok": True, "data": data}
