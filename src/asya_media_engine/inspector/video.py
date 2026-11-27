"""FFprobe analysis and optional FFmpeg decode verification."""

import json
from fractions import Fraction
from pathlib import Path
from time import monotonic
from typing import Any

from pydantic import ValidationError

from ..config import Settings
from ..models import MediaKind
from .errors import ErrorCode, InspectionError
from .models import (
    AudioStreamInfo,
    FileInformation,
    InspectionDepth,
    InspectionResult,
    InspectionWarning,
    MetadataSnapshot,
    VideoInspection,
    VideoStreamInfo,
)
from .tools import ToolOutput, run_tool, tool_version

_UNKNOWN = {"", "N/A", "unknown", "unspecified", "0:0", "0/0"}


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value not in _UNKNOWN else None


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _positive(value: object) -> int | None:
    parsed = _int(value)
    return parsed if parsed is not None and parsed > 0 else None


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
        return parsed if float("-inf") < parsed < float("inf") else None
    except (TypeError, ValueError, OverflowError):
        return None


def _fps(value: object) -> str | None:
    rational = _text(value)
    try:
        return rational if rational and Fraction(rational) > 0 else None
    except (ValueError, ZeroDivisionError):
        return None


def _tags(value: Any) -> dict[str, str]:
    return (
        {key: item for key, item in value.items() if isinstance(item, str)}
        if isinstance(value, dict)
        else {}
    )


def _video_stream(stream: dict[str, Any], index: int) -> VideoStreamInfo:
    rotation = next(
        (
            _number(item["rotation"])
            for item in stream.get("side_data_list", [])
            if "rotation" in item
        ),
        _number(_tags(stream.get("tags")).get("rotate")),
    )
    return VideoStreamInfo(
        index=index,
        codec=_text(stream.get("codec_name")),
        profile=_text(stream.get("profile")),
        width=_positive(stream.get("width")),
        height=_positive(stream.get("height")),
        pixel_format=_text(stream.get("pix_fmt")),
        sample_aspect_ratio=_text(stream.get("sample_aspect_ratio")),
        display_aspect_ratio=_text(stream.get("display_aspect_ratio")),
        rotation=rotation,
        average_frame_rate=_fps(stream.get("avg_frame_rate")),
        reported_frame_rate=_fps(stream.get("r_frame_rate")),
        reported_frames=_positive(stream.get("nb_frames")),
        counted_frames=_positive(stream.get("nb_read_frames")),
        bitrate=_positive(stream.get("bit_rate")),
        time_base=_text(stream.get("time_base")),
        start_time_seconds=_number(stream.get("start_time")),
        duration_seconds=_number(stream.get("duration")),
        color_space=_text(stream.get("color_space")),
        color_range=_text(stream.get("color_range")),
        color_transfer=_text(stream.get("color_transfer")),
        color_primaries=_text(stream.get("color_primaries")),
        bit_depth=_positive(stream.get("bits_per_raw_sample"))
        or _positive(stream.get("bits_per_sample")),
        attached_picture=bool(stream.get("disposition", {}).get("attached_pic")),
    )


def _audio_stream(stream: dict[str, Any], index: int) -> AudioStreamInfo:
    return AudioStreamInfo(
        index=index,
        codec=_text(stream.get("codec_name")),
        sample_rate=_positive(stream.get("sample_rate")),
        channels=_positive(stream.get("channels")),
        channel_layout=_text(stream.get("channel_layout")),
        bitrate=_positive(stream.get("bit_rate")),
        duration_seconds=_number(stream.get("duration")),
        start_time_seconds=_number(stream.get("start_time")),
        language=_text(_tags(stream.get("tags")).get("language")),
    )


def _metadata(
    format_tags: dict[str, str], stream_tags: dict[int, dict[str, str]]
) -> MetadataSnapshot:
    metadata = MetadataSnapshot(format_tags=format_tags, stream_tags=stream_tags)
    for scope, tags in [
        ("format", format_tags),
        *((f"stream.{index}", values) for index, values in stream_tags.items()),
    ]:
        for key, value in tags.items():
            label = f"{scope}.{key}"
            name = key.lower().rsplit(".", 1)[-1].replace("_", "")
            if name in {"make", "model", "lens", "device", "manufacturer"}:
                metadata.device[label] = value
            elif name in {"creationtime", "creationdate", "date", "modificationtime", "modifydate"}:
                metadata.dates[label] = value
            elif ".location." in key.lower() or name in {"location", "gps", "gpscoordinates"}:
                metadata.gps[label] = value
            elif name in {"source", "provenance", "contentcredentials", "synthetic", "aigenerated"}:
                metadata.provenance[label] = value
            elif name in {"majorbrand", "minorversion", "compatiblebrands", "encoder", "rotate"}:
                metadata.technical[label] = value
    return metadata


def _check_tool(result: ToolOutput, *, decoding: bool = False) -> None:
    if result.returncode or result.stderr.strip():
        code = ErrorCode.DECODE_ERROR if decoding else ErrorCode.INVALID_MEDIA
        message = (
            "При декодировании видео или звука обнаружена ошибка."
            if decoding
            else "FFprobe обнаружил ошибку в контейнере."
        )
        diagnostic = result.stderr.lower()
        if any(
            word in diagnostic
            for word in (b"max_streams", b"max_pixels", b"image size", b"cannot allocate memory")
        ):
            code = ErrorCode.RESOURCE_LIMIT_EXCEEDED
            message = "Видеофайл превысил защитные лимиты анализа."
        raise InspectionError(code, message)


def inspect_video(
    path: Path, file: FileInformation, depth: InspectionDepth, settings: Settings
) -> InspectionResult:
    deep = depth is InspectionDepth.DEEP
    deadline = monotonic() + (
        settings.deep_timeout_seconds if deep else settings.process_timeout_seconds
    )

    def left() -> float:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise InspectionError(ErrorCode.INSPECTION_TIMEOUT, "Истекло время анализа видео.")
        return remaining

    def run(argv: list[str]) -> ToolOutput:
        return run_tool(argv, timeout=left(), limit=settings.tool_output_bytes)

    def version(command: str, expected: str) -> str:
        return tool_version(
            command, timeout=left(), limit=settings.tool_output_bytes, expected=expected
        )

    tool_versions = {"ffprobe": version(settings.ffprobe, "ffprobe")}
    mov = file.actual_format in {"mp4", "mov"}
    options = [
        "-v",
        "error",
        "-max_alloc",
        str(settings.tool_max_alloc_bytes),
        "-protocol_whitelist",
        "file",
        "-max_streams",
        str(settings.max_media_streams),
        "-f",
        "mov" if mov else "matroska",
        "-threads",
        "1",
        "-max_pixels",
        str(settings.max_video_pixels),
    ]
    if mov:
        options += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    result = run(
        [
            settings.ffprobe,
            *options,
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            "-i",
            str(path),
        ]
    )
    _check_tool(result)
    try:
        data = json.loads(result.stdout)
        streams = data["streams"]
        container = data["format"]
        reported_format = container["format_name"]
        video = []
        audio = []
        tags = {}
        for stream in streams:
            index = int(stream["index"])
            tags[index] = _tags(stream.get("tags"))
            if stream.get("codec_type") == "video":
                track = _video_stream(stream, index)
                if track.width is None or track.height is None:
                    raise InspectionError(ErrorCode.INVALID_MEDIA, "Размер видеопотока неизвестен.")
                if track.width * track.height > settings.max_video_pixels:
                    raise InspectionError(
                        ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Разрешение видео превышает лимит."
                    )
                video.append(track)
            elif stream.get("codec_type") == "audio":
                audio.append(_audio_stream(stream, index))
        if not any(not stream.attached_picture for stream in video):
            raise InspectionError(ErrorCode.INVALID_MEDIA, "Контейнер не содержит видеопоток.")
        report = VideoInspection(
            container=file.actual_format,
            probe_format=reported_format,
            duration_seconds=_number(container.get("duration")),
            overall_bitrate=_positive(container.get("bit_rate")),
            stream_count=len(streams),
            video_streams=video,
            has_audio=bool(audio),
            audio_stream_count=len(audio),
            audio_streams=audio,
            decode_verified=False,
        )
    except (KeyError, TypeError, ValueError, ValidationError, AttributeError) as exc:
        raise InspectionError(
            ErrorCode.INVALID_MEDIA, "FFprobe вернул неполный технический отчёт."
        ) from exc

    if deep:
        tool_versions["ffmpeg"] = version(settings.ffmpeg, "ffmpeg")
        decoded = run(
            [
                settings.ffmpeg,
                "-nostdin",
                "-xerror",
                "-filter_threads",
                "1",
                *options,
                "-err_detect",
                "explode",
                "-noautorotate",
                "-i",
                str(path),
                "-map",
                "0:V",
                "-map",
                "0:a?",
                "-threads",
                "1",
                "-f",
                "null",
                "-",
            ]
        )
        _check_tool(decoded, decoding=True)
        counted = run(
            [
                settings.ffprobe,
                *options,
                "-err_detect",
                "explode",
                "-select_streams",
                "V",
                "-count_frames",
                "-show_entries",
                "stream=index,nb_read_frames",
                "-of",
                "json",
                "-i",
                str(path),
            ]
        )
        _check_tool(counted, decoding=True)
        try:
            counts = {
                int(row["index"]): _positive(row.get("nb_read_frames"))
                for row in json.loads(counted.stdout)["streams"]
            }
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise InspectionError(
                ErrorCode.INVALID_MEDIA, "FFprobe вернул неполный отчёт о кадрах."
            ) from exc
        if any(counts.get(stream.index) is None for stream in video if not stream.attached_picture):
            raise InspectionError(
                ErrorCode.DECODE_ERROR, "В видеопотоке не удалось прочитать кадры."
            )
        for video_track in video:
            video_track.counted_frames = counts.get(video_track.index)
        report.decode_verified = True

    warnings = (
        []
        if deep
        else [
            InspectionWarning(
                code="headers_only", message="Полное декодирование в режиме FAST не выполняется."
            )
        ]
    )
    if any(
        track.counted_frames is not None
        and track.reported_frames is not None
        and track.counted_frames != track.reported_frames
        for track in video
    ):
        warnings.append(
            InspectionWarning(
                code="frame_count_mismatch", message="Число кадров отличается от заявленного."
            )
        )

    return InspectionResult(
        kind=MediaKind.VIDEO,
        depth=depth,
        file=file,
        video=report,
        metadata=_metadata(_tags(container.get("tags")), tags),
        warnings=warnings,
        tools=tool_versions,
    )
