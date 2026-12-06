"""Contracts for pipeline modules and their adapters."""

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol
from uuid import UUID

from pydantic import JsonValue

from .inspector.models import InspectionDepth, InspectionResult
from .metadata.models import (
    ExtendedMetadataSnapshot,
    MetadataDiff,
    MetadataEditRequest,
    MetadataProcessingResult,
)
from .models import (
    EditorialProfile,
    MediaSource,
    ProcessingManifest,
    ProcessingPlan,
    ProcessingRequest,
    QualityReport,
)


class MediaInspector(Protocol):
    def inspect(
        self, source: Path, *, depth: InspectionDepth = InspectionDepth.FAST
    ) -> InspectionResult: ...


class MetadataEngine(Protocol):
    def inspect(self, source: Path) -> ExtendedMetadataSnapshot: ...

    def diff(self, source: Path, result: Path) -> MetadataDiff: ...

    def process(
        self,
        source: Path,
        request: MetadataEditRequest,
        *,
        output: Path | None = None,
        dry_run: bool = False,
    ) -> MetadataProcessingResult: ...


class MediaProcessor(Protocol):
    """Shared contract for photo and video adapters."""

    def render(
        self, source: MediaSource, plan: ProcessingPlan, output: Path
    ) -> ProcessingManifest: ...


class VariantPlanner(Protocol):
    def plan(self, source: MediaSource, request: ProcessingRequest) -> Sequence[ProcessingPlan]: ...


class GeoCatalog(Protocol):
    def select(self, city: str, excluding_locations: Sequence[str]) -> EditorialProfile: ...


class PublicationClock(Protocol):
    def upcoming(self, profile: EditorialProfile, window: str) -> datetime: ...


class AudioEngine(Protocol):
    def render(self, source: Path, output: Path, settings: dict[str, JsonValue]) -> None: ...


class RealismEngine(Protocol):
    def assess(self, media: Path) -> dict[str, JsonValue]: ...


class QualityGuard(Protocol):
    def check(
        self, original: MediaSource, output: Path, manifest: ProcessingManifest
    ) -> QualityReport: ...

    def find_visual_matches(self, output: Path) -> Sequence[UUID]: ...


class JobQueue(Protocol):
    async def enqueue(self, sources: Sequence[MediaSource], request: ProcessingRequest) -> UUID: ...

    async def cancel(self, job_id: UUID) -> None: ...
