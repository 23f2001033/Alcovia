"""The one error type every tool raises. The HTTP layer turns it into the error envelope."""

CODES = ("forbidden", "not_found", "invalid_request", "needs_clarification")


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        assert code in CODES, code
        super().__init__(message)
        self.code = code
        self.message = message


def quote(value, limit: int = 60) -> str:
    """Caller input repeated in an error message, cut short: a 10,000-character
    or planted string must not be echoed whole into the model's context."""
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "..."
