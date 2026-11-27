"""Versioned, JSON-serializable inspection reports."""

from enum import StrEnum

from pydantic import BaseModel, Field, JsonValue

from ..models import MediaKind


class InspectionDepth(StrEnum):
    FAST = "fast"
    DEEP = "deep"


class FileInformation(BaseModel):
    filename: str
    extension: str
    actual_format: str
    size_bytes: int
    sha256: str


class MetadataSnapshot(BaseModel):
    format_tags: dict[str, str] = Field(default_factory=dict)
    stream_tags: dict[int, dict[str, str]] = Field(default_factory=dict)
    technical: dict[str, JsonValue] = Field(default_factory=dict)
    device: dict[str, JsonValue] = Field(default_factory=dict)
    dates: dict[str, JsonValue] = Field(default_factory=dict)
    gps: dict[str, JsonValue] = Field(default_factory=dict)
    provenance: dict[str, JsonValue] = Field(default_factory=dict)


class InspectionWarning(BaseModel):
    code: str
    message: str


class StreamInfo(BaseModel):
    index: int
    codec: str | None = None
    bitrate: int | None = None
    duration_seconds: float | None = None
    start_time_seconds: float | None = None


class VideoStreamInfo(StreamInfo):
    profile: str | None = None
    width: int | None = None
    height: int | None = None
    pixel_format: str | None = None
    sample_aspect_ratio: str | None = None
    display_aspect_ratio: str | None = None
    rotation: float | None = None
    average_frame_rate: str | None = None
    reported_frame_rate: str | None = None
    reported_frames: int | None = None
    counted_frames: int | None = None
    time_base: str | None = None
    color_space: str | None = None
    color_range: str | None = None
    color_transfer: str | None = None
    color_primaries: str | None = None
    bit_depth: int | None = None
    variable_frame_rate: bool | None = None
    attached_picture: bool = False


class AudioStreamInfo(StreamInfo):
    sample_rate: int | None = None
    channels: int | None = None
    channel_layout: str | None = None
    language: str | None = None


class VideoInspection(BaseModel):
    container: str
    probe_format: str
    duration_seconds: float | None = None
    overall_bitrate: int | None = None
    stream_count: int
    video_streams: list[VideoStreamInfo]
    has_audio: bool
    audio_stream_count: int
    audio_streams: list[AudioStreamInfo]
    decode_verified: bool


class PhotoInspection(BaseModel):
    width: int
    height: int
    display_width: int
    display_height: int
    aspect_ratio: str
    color_mode: str
    bit_depth: int | None = None
    has_alpha: bool
    exif_orientation: int | None = None
    has_icc_profile: bool
    has_exif: bool
    has_xmp: bool | None = None
    creation_timestamp: str | None = None
    is_animated: bool
    frame_count: int
    decoded_frames: int


class InspectionResult(BaseModel):
    schema_version: int = 1
    kind: MediaKind
    depth: InspectionDepth
    file: FileInformation
    photo: PhotoInspection | None = None
    video: VideoInspection | None = None
    metadata: MetadataSnapshot
    warnings: list[InspectionWarning] = Field(default_factory=list)
    tools: dict[str, str] = Field(default_factory=dict)
