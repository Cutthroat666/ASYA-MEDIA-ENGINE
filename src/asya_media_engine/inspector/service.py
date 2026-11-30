"""Independent local inspection entry point."""

from pathlib import Path

from ..config import Settings
from .input import PHOTO_SUFFIXES, input_snapshot
from .models import FileInformation, InspectionDepth, InspectionResult
from .photo import inspect_photo
from .video import inspect_video


class LocalMediaInspector:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings if settings is not None else Settings()

    def inspect(
        self, source: Path, *, depth: InspectionDepth = InspectionDepth.FAST
    ) -> InspectionResult:
        with input_snapshot(source, self.settings) as (snapshot, file):
            return self.inspect_snapshot(snapshot, file, depth=depth)

    def inspect_snapshot(
        self, snapshot: Path, file: FileInformation, *, depth: InspectionDepth
    ) -> InspectionResult:
        """Inspect a private, validated snapshot from the input gateway."""
        if file.actual_format in PHOTO_SUFFIXES:
            return inspect_photo(snapshot, file, depth, self.settings)
        return inspect_video(snapshot, file, depth, self.settings)
