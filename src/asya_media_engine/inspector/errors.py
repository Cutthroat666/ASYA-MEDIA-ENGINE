"""Public error vocabulary shared by the library and the CLI."""

from enum import StrEnum


class ErrorCode(StrEnum):
    FILE_NOT_FOUND = "file_not_found"
    FILE_ACCESS_DENIED = "file_access_denied"
    EMPTY_FILE = "empty_file"
    FILE_TOO_LARGE = "file_too_large"
    UNSUPPORTED_FORMAT = "unsupported_format"
    INVALID_MEDIA = "invalid_media"
    UNSAFE_MEDIA = "unsafe_media"
    TOOL_UNAVAILABLE = "tool_unavailable"
    INSPECTION_TIMEOUT = "inspection_timeout"
    DECODE_ERROR = "decode_error"
    RESOURCE_LIMIT_EXCEEDED = "resource_limit_exceeded"
    OUTPUT_ERROR = "output_error"
    INVALID_CONFIGURATION = "invalid_configuration"


class InspectionError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
