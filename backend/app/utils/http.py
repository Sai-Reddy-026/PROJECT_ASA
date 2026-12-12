from datetime import datetime, timezone


class AppError(Exception):
    """HTTP-annotated domain error mapped cleanly to JSON responses."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def fail(status: int, message: str) -> None:
    raise AppError(status, message)


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        kb = f"{size / 1024:.1f}".removesuffix(".0")
        return f"{kb} KB"
    mb = f"{size / (1024 * 1024):.2f}".rstrip("0").rstrip(".")
    return f"{mb} MB"
