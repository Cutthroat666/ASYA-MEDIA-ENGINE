"""Serialized domain data shared by future pipeline adapters."""

from enum import StrEnum
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PositiveInt,
    field_validator,
)


class MediaKind(StrEnum):
    PHOTO = "photo"
    VIDEO = "video"


class ProcessingMode(StrEnum):
    CLEAN = "clean"
    HARD = "hard"
    EXTREME = "extreme"


class Platform(StrEnum):
    INSTAGRAM_REELS = "instagram_reels"
    TIKTOK = "tiktok"
    YOUTUBE_SHORTS = "youtube_shorts"


class EditorialProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    country: str = "United States"
    state: str = "California"
    city: str = "Los Angeles"
    timezone: str = "America/Los_Angeles"
    location: str | None = None

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError("Expected an IANA time zone") from error
        return value

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


class MediaSource(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    path: Path
    kind: MediaKind
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: PositiveInt


class ProcessingRequest(BaseModel):
    mode: ProcessingMode = ProcessingMode.HARD
    variant_count: PositiveInt = 1
    platform: Platform | None = None
    editorial: EditorialProfile = Field(default_factory=EditorialProfile)
    scheduled_at: AwareDatetime | None = None


class Inspection(BaseModel):
    kind: MediaKind
    format_name: str
    width: PositiveInt
    height: PositiveInt
    duration_seconds: float | None = Field(default=None, gt=0)
    details: dict[str, JsonValue] = Field(default_factory=dict)


class Provenance(BaseModel):
    synthetic: bool | None = None
    source: str | None = None
    generated_at: AwareDatetime | None = None
    captured_at: AwareDatetime | None = None
    physical_latitude: float | None = Field(default=None, ge=-90, le=90)
    physical_longitude: float | None = Field(default=None, ge=-180, le=180)


class ProcessingPlan(BaseModel):
    variant_id: UUID
    mode: ProcessingMode
    configuration: dict[str, JsonValue]


class ProcessingManifest(BaseModel):
    schema_version: PositiveInt = 1
    source_id: UUID
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    plan: ProcessingPlan
    tools: dict[str, str]
    processed_at: AwareDatetime


class QualityReport(BaseModel):
    passed: bool
    issues: list[str] = Field(default_factory=list)
    metrics: dict[str, JsonValue] = Field(default_factory=dict)
