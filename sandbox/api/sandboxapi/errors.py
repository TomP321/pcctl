"""The error of an administrative operation."""


class AdminError(Exception):
    """A refused change, with the HTTP status that describes it."""

    def __init__(self, status: int, message: str) -> None:
        """Keep the status beside the message.

        Args:
            status: The HTTP status the admin endpoints answer.
            message: One sentence saying what was refused.
        """
        super().__init__(message)
        self.status = status
