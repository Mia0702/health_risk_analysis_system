class LinkToolError(Exception):
    """Typed error used for stable failed payloads."""

    def __init__(self, error_type: str, message: str):
        super().__init__(message)
        self.error_type = error_type
        self.message = message
