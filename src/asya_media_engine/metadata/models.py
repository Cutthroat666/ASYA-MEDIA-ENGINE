"""Typed metadata reports, policy requests and verification evidence."""

from enum import StrEnum
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from ..inspector.models import InspectionResult, InspectionWarning
from ..models import EditorialProfile, ProcessingManifest


class Category(StrEnum):
    TECHNICAL = "technical"
    DEVICE = "device"
    DATES = "dates"
    GEOGRAPHIC = "geographic"
    AUTHOR = "author"
    COPYRIGHT = "copyright"
    EDITORIAL = "editorial"
    PERSONAL = "personal"
    SOFTWARE = "software"
    PROVENANCE = "provenance"
    UNKNOWN = "unknown"


class ProvenanceStatus(StrEnum):
    NOT_DETECTED = "not_detected"
    DECLARED = "declared"
    SIGNED_OR_EMBEDDED = "signed_or_embedded"


class EditMode(StrEnum):
    CLEAN = "clean"
    EDIT = "edit"


class ChangeKind(StrEnum):
    ADDED = "added"
    REMOVED = "removed"
    MODIFIED = "modified"
    UNCHANGED = "unchanged"
    VERIFICATION_FAILED = "verification_failed"


class MetadataGroup(BaseModel):
    source: str
    name: str


class MetadataTag(BaseModel):
    group: MetadataGroup
    name: str
    category: Category
    value: JsonValue
    normalized: JsonValue = None


class ExtendedMetadataSnapshot(BaseModel):
    schema_version: int = 1
    inspection: InspectionResult
    exiftool_version: str
    tags: list[MetadataTag]
    provenance: ProvenanceStatus
    warnings: list[InspectionWarning] = Field(default_factory=list)


type EditorialText = Annotated[
    str, StringConstraints(min_length=1, max_length=2000, strip_whitespace=True)
]


class MetadataEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: EditMode
    variant_id: UUID = Field(default_factory=uuid4)
    remove_gps: bool = False
    remove_device_ids: bool = False
    author: EditorialText | None = None
    description: EditorialText | None = None
    title: EditorialText | None = None
    keywords: Annotated[tuple[EditorialText, ...], Field(max_length=32)] = ()
    project_id: EditorialText | None = None
    editorial: EditorialProfile | None = None
    generated_at: AwareDatetime | None = None
    confirmed_captured_at: AwareDatetime | None = None
    scheduled_at: AwareDatetime | None = None


class MetadataOperation(BaseModel):
    selector: str
    values: tuple[str, ...] = ()


class MetadataEditPlan(BaseModel):
    request: MetadataEditRequest
    operations: list[MetadataOperation]


class DiffEntry(BaseModel):
    group: MetadataGroup
    name: str
    category: Category
    previous: JsonValue = None
    new: JsonValue = None
    operation: ChangeKind
    verification: str = "observed"


class MetadataDiff(BaseModel):
    entries: list[DiffEntry]

    def counts(self) -> dict[str, int]:
        return {
            kind.value: sum(entry.operation == kind for entry in self.entries)
            for kind in ChangeKind
        }


class ContentHashes(BaseModel):
    file_sha256: str
    encoded_streams: dict[str, str] = Field(default_factory=dict)
    stream_extradata: dict[int, str] = Field(default_factory=dict)
    decoded_content: str | None = None
    icc_sha256: str | None = None


class MetadataVerification(BaseModel):
    passed: bool
    before: ContentHashes
    after: ContentHashes
    checks: dict[str, bool | None]
    failed_fields: list[str] = Field(default_factory=list)


class MetadataProcessingResult(BaseModel):
    schema_version: int = 1
    dry_run: bool
    plan: MetadataEditPlan
    before: ExtendedMetadataSnapshot
    after: ExtendedMetadataSnapshot | None = None
    diff: MetadataDiff | None = None
    verification: MetadataVerification | None = None
    output_name: str | None = None
    processed_at: AwareDatetime | None = None
    manifest: ProcessingManifest | None = None


class MetadataCapability(BaseModel):
    format: str
    read: bool
    edit: bool
    clean: bool
