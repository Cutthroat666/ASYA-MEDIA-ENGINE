"""Lossless checks based on decoded photo pixels and encoded A/V payloads."""

import hashlib
import json
import re
from pathlib import Path

from PIL import Image

from ..config import Settings
from ..inspector.errors import ErrorCode, InspectionError
from ..inspector.models import InspectionResult
from ..inspector.tools import run_tool
from .models import ContentHashes


def _photo_hash(path: Path, result: InspectionResult) -> ContentHashes:
    pixels = hashlib.sha256()
    with Image.open(path, formats=[result.file.actual_format.upper()]) as image:
        # Include mode, dimensions and palette semantics alongside sample bytes.
        pixels.update(f"{image.mode}:{image.width}x{image.height}\0".encode())
        palette = image.getpalette()
        if palette is not None:
            pixels.update(bytes(palette))
        transparency = image.info.get("transparency")
        pixels.update(repr(transparency).encode() + b"\0")
        for row in range(0, image.height, 64):
            strip = image.crop((0, row, image.width, min(row + 64, image.height)))
            pixels.update(strip.tobytes())
        icc = image.info.get("icc_profile")
    return ContentHashes(
        file_sha256=result.file.sha256,
        decoded_content=pixels.hexdigest(),
        icc_sha256=hashlib.sha256(icc).hexdigest() if isinstance(icc, bytes) else None,
    )


_STREAMHASH_V1 = re.compile(r"(\d+),[av],SHA256=([0-9a-f]{64})", re.IGNORECASE)
_STREAMHASH_V2 = re.compile(r"(\d+),\s*\d+,\s*([0-9a-f]{64})(?:,.*)?", re.IGNORECASE)


def parse_streamhash(output: bytes, count: int) -> dict[str, str]:
    """Read the FFmpeg streamhash v1 and v2 text formats."""
    lines = output.decode("ascii").splitlines()
    version_two = "#version: 2" in lines
    pattern = _STREAMHASH_V2 if version_two else _STREAMHASH_V1
    if version_two and "#hash: SHA256" not in lines:
        raise ValueError("Unexpected stream hash algorithm")
    hashes: dict[str, str] = {}
    for line in lines:
        if version_two and line.startswith("#"):
            continue
        match = pattern.fullmatch(line)
        if match is None or match[1] in hashes:
            raise ValueError("Invalid or duplicate stream hash")
        hashes[match[1]] = match[2].lower()
    if hashes.keys() != {str(index) for index in range(count)}:
        raise ValueError("Missing stream hashes")
    return hashes


def _video_hash(path: Path, result: InspectionResult, settings: Settings) -> ContentHashes:
    assert result.video is not None
    count = len(result.video.video_streams) + result.video.audio_stream_count
    if count != result.video.stream_count:
        raise InspectionError(
            ErrorCode.UNSUPPORTED_OPERATION,
            "В контейнере есть дополнительные потоки, сохранность которых пока не проверяется.",
        )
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
        "mov",
        "-enable_drefs",
        "0",
        "-use_absolute_path",
        "0",
        "-i",
        str(path),
    ]
    hashes = run_tool(
        [
            settings.ffmpeg,
            "-nostdin",
            "-xerror",
            *options,
            "-map",
            "0",
            "-c",
            "copy",
            "-f",
            "streamhash",
            "-hash",
            "sha256",
            "-",
        ],
        timeout=settings.deep_timeout_seconds,
        limit=settings.tool_output_bytes,
    )
    extra = run_tool(
        [
            settings.ffprobe,
            *options,
            "-show_data_hash",
            "sha256",
            "-show_entries",
            "stream=index,extradata_hash",
            "-of",
            "json",
        ],
        timeout=settings.deep_timeout_seconds,
        limit=settings.tool_output_bytes,
    )
    if hashes.returncode or hashes.stderr.strip() or extra.returncode or extra.stderr.strip():
        raise InspectionError(
            ErrorCode.VERIFICATION_FAILED, "Не удалось проверить хеши медиапотоков."
        )
    try:
        streams = parse_streamhash(hashes.stdout, count)
        rows = json.loads(extra.stdout)["streams"]
        extradata = {
            int(row["index"]): row["extradata_hash"] for row in rows if "extradata_hash" in row
        }
        if len(rows) != count:
            raise ValueError("Missing stream hashes")
    except (ValueError, TypeError, KeyError) as exc:
        raise InspectionError(
            ErrorCode.VERIFICATION_FAILED, "Хеши потоков имеют неверный формат."
        ) from exc
    return ContentHashes(
        file_sha256=result.file.sha256,
        encoded_streams=streams,
        stream_extradata=extradata,
    )


def content_hashes(path: Path, result: InspectionResult, settings: Settings) -> ContentHashes:
    return (
        _photo_hash(path, result)
        if result.photo is not None
        else _video_hash(path, result, settings)
    )


def technical_match(before: InspectionResult, after: InspectionResult) -> bool:
    if before.file.actual_format != after.file.actual_format:
        return False
    if before.photo is not None and after.photo is not None:
        return before.photo == after.photo.model_copy(
            update={
                "has_exif": before.photo.has_exif,
                "has_xmp": before.photo.has_xmp,
                "creation_timestamp": before.photo.creation_timestamp,
            }
        )
    if before.video is not None and after.video is not None:
        # Container bitrate includes metadata bytes. All per-stream fields remain checked.
        return before.video == after.video.model_copy(
            update={"overall_bitrate": before.video.overall_bitrate}
        )
    return False
