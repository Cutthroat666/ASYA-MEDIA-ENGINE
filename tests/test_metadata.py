import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageCms

from asya_media_engine.config import Settings
from asya_media_engine.inspector.errors import ErrorCode, InspectionError
from asya_media_engine.metadata.adapter import ExifToolAdapter
from asya_media_engine.metadata.models import (
    EditMode,
    MetadataEditRequest,
    MetadataProcessingResult,
    ProvenanceStatus,
)
from asya_media_engine.metadata.service import LocalMetadataEngine


def exif_write(path: Path, *args: str) -> None:
    subprocess.run(
        ["exiftool", "-overwrite_original", *args, path.name],
        cwd=path.parent,
        capture_output=True,
        check=True,
        timeout=20,
    )


@pytest.fixture
def jpeg(tmp_path: Path) -> Path:
    path = tmp_path / "кадр тест.jpg"
    exif = Image.Exif()
    exif[274] = 6
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    Image.new("RGB", (32, 16), "blue").save(path, exif=exif, icc_profile=profile)
    # The media engine reads Cyrillic paths, the test writer uses an ASCII basename
    # to avoid the ExifTool executable's Windows argv encoding.
    temporary = path.with_name("source.jpg")
    path.rename(temporary)
    exif_write(
        temporary,
        "-GPS:GPSLatitude=34.1",
        "-GPS:GPSLatitudeRef=N",
        "-GPS:GPSLongitude=118.4",
        "-GPS:GPSLongitudeRef=W",
        "-ExifIFD:BodySerialNumber=SYNTHETIC-999",
        "-ExifIFD:DateTimeOriginal=2024:08:01 12:00:00",
        "-ExifIFD:OffsetTimeOriginal=-07:00",
        "-XMP-exif:DateTimeOriginal=2024:08:02 12:00:00-07:00",
        "-XMP-dc:Rights=Copyright fixture",
        "-XMP-dc:Source=AI-generated synthetic fixture",
    )
    temporary.rename(path)
    return path


def test_exif_inspect_classifies_and_keeps_conflicts(jpeg: Path) -> None:
    snapshot = LocalMetadataEngine().inspect(jpeg)
    assert snapshot.provenance is ProvenanceStatus.DECLARED
    assert any(tag.name == "GPSLatitude" and tag.category == "geographic" for tag in snapshot.tags)
    assert any(tag.name == "ProfileDescription" for tag in snapshot.tags)
    dates = [tag for tag in snapshot.tags if tag.name == "DateTimeOriginal"]
    assert len(dates) == 2 and all(tag.normalized is not None for tag in dates)
    assert "conflicting_dates" in {warning.code for warning in snapshot.warnings}


def test_clean_jpeg_preserves_source_and_media(jpeg: Path) -> None:
    digest = hashlib.sha256(jpeg.read_bytes()).hexdigest()
    output = jpeg.with_name("чистый кадр.jpg")
    engine = LocalMetadataEngine()
    result = engine.process(
        jpeg,
        MetadataEditRequest(mode=EditMode.CLEAN, remove_gps=True, remove_device_ids=True),
        output=output,
    )
    assert result.verification is not None and result.verification.passed
    assert result.verification.before.decoded_content == result.verification.after.decoded_content
    assert result.verification.before.icc_sha256 == result.verification.after.icc_sha256
    assert result.after is not None and result.after.inspection.photo is not None
    assert result.after.inspection.photo.exif_orientation == 6
    assert result.after.provenance is ProvenanceStatus.DECLARED
    assert any(tag.name == "Rights" for tag in result.after.tags)
    assert not any(
        tag.name in {"GPSLatitude", "SerialNumber", "BodySerialNumber"} for tag in result.after.tags
    )
    assert result.diff is not None and any(
        entry.operation == "removed" for entry in result.diff.entries
    )
    assert (
        hashlib.sha256(jpeg.read_bytes()).hexdigest()
        == digest
        != result.after.inspection.file.sha256
    )
    assert MetadataProcessingResult.model_validate_json(result.model_dump_json()) == result


def test_editorial_and_diff(jpeg: Path) -> None:
    engine = LocalMetadataEngine()
    output = jpeg.with_name("edited.jpg")
    engine.process(
        jpeg,
        MetadataEditRequest(
            mode=EditMode.EDIT,
            author="Ася Ланская",
            description="Синтетическая тестовая фотография",
            keywords=("portrait", "synthetic"),
        ),
        output=output,
    )
    diff = engine.diff(jpeg, output)
    assert any(
        change.name == "Creator" and change.new == ["Ася Ланская"] for change in diff.entries
    )
    assert any(
        change.name == "Description" and change.operation == "added" for change in diff.entries
    )


def test_dry_run_no_output_and_no_overwrite(jpeg: Path) -> None:
    engine = LocalMetadataEngine()
    request = MetadataEditRequest(mode=EditMode.EDIT, author="Asya")
    destination = jpeg.with_name("new.jpg")
    before = jpeg.read_bytes()
    planned = engine.process(jpeg, request, output=destination, dry_run=True)
    assert planned.plan.operations and planned.after is None and not destination.exists()
    destination.write_bytes(b"keep")
    for target in (jpeg, destination):
        with pytest.raises(InspectionError) as caught:
            engine.process(jpeg, request, output=target)
        assert caught.value.code == ErrorCode.OUTPUT_ERROR
    assert jpeg.read_bytes() == before and destination.read_bytes() == b"keep"


@pytest.mark.parametrize("extension", ["png", "webp", "tiff"])
def test_photo_read_formats(tmp_path: Path, extension: str) -> None:
    photo = tmp_path / f"image.{extension}"
    Image.new("RGBA", (8, 8), "red").save(photo)
    exif_write(photo, "-XMP-dc:Title=Fixture")
    report = LocalMetadataEngine().inspect(photo)
    assert report.inspection.file.actual_format == extension
    assert any(tag.name == "Title" and tag.value == "Fixture" for tag in report.tags)


@pytest.mark.parametrize("extension", ["mp4", "mov", "webm", "mkv"])
def test_video_read_and_verified_write(tmp_path: Path, extension: str) -> None:
    video = tmp_path / f"sample.{extension}"
    codec = "libvpx-vp9" if extension == "webm" else "libx264"
    audio_codec = "libvorbis" if extension == "webm" else "aac"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=32x24:r=5:d=0.4",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=0.4",
            "-c:v",
            codec,
            "-c:a",
            audio_codec,
            "-metadata",
            "title=Synthetic video",
            str(video),
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    engine = LocalMetadataEngine()
    request = MetadataEditRequest(mode=EditMode.EDIT, author="Asya", description="Test")
    output = video.with_name(f"edited.{extension}")
    if extension in {"webm", "mkv"}:
        report = engine.inspect(video)
        assert report.inspection.video is not None
        assert report.inspection.video.audio_streams[0].codec == (
            "vorbis" if extension == "webm" else "aac"
        )
        assert any(tag.name.lower() == "title" for tag in report.tags)
        with pytest.raises(InspectionError) as caught:
            engine.process(video, request, output=output)
        assert caught.value.code == ErrorCode.UNSUPPORTED_OPERATION and not output.exists()
        return
    exif_write(
        video,
        "-Keys:Make=Synthetic device",
        "-Keys:Model=Test Model",
        "-Keys:GPSCoordinates=34 deg 6.00' N, 118 deg 24.00' W",
        "-XMP-dc:Source=AI generated fixture",
    )
    before = video.read_bytes()
    snapshot = engine.inspect(video)
    assert any(tag.name == "Make" and tag.category == "device" for tag in snapshot.tags)
    assert any(
        tag.name == "GPSCoordinates" and tag.category == "geographic" for tag in snapshot.tags
    )
    edited = engine.process(video, request, output=output)
    assert edited.verification is not None and edited.verification.passed
    assert len(edited.verification.before.encoded_streams) == 2
    assert edited.verification.before.encoded_streams == edited.verification.after.encoded_streams
    assert video.read_bytes() == before and output.is_file()
    assert edited.after is not None and edited.after.provenance is ProvenanceStatus.DECLARED
    cleaned = engine.process(
        video,
        MetadataEditRequest(mode=EditMode.CLEAN, remove_gps=True),
        output=video.with_name(f"clean.{extension}"),
    )
    assert cleaned.after is not None
    assert not any(tag.name == "GPSCoordinates" for tag in cleaned.after.tags)
    assert cleaned.verification is not None and cleaned.verification.passed


def test_tool_errors_and_invalid_media(jpeg: Path, tmp_path: Path) -> None:
    with pytest.raises(InspectionError) as caught:
        LocalMetadataEngine(Settings(exiftool=str(tmp_path / "missing.exe"))).inspect(jpeg)
    assert caught.value.code == ErrorCode.TOOL_UNAVAILABLE
    with pytest.raises(InspectionError) as caught:
        ExifToolAdapter.parse_json(b'{"not": "an array"}')
    assert caught.value.code == ErrorCode.INVALID_TOOL_OUTPUT
    damaged = tmp_path / "invalid.jpg"
    damaged.write_bytes(b"\xff\xd8\xff")
    with pytest.raises(InspectionError) as caught:
        LocalMetadataEngine().inspect(damaged)
    assert caught.value.code == ErrorCode.INVALID_MEDIA


def test_cli_short_report_and_errors(jpeg: Path) -> None:
    command = [sys.executable, "-m", "asya_media_engine.cli", "metadata"]
    args = ["clean", str(jpeg), "--gps", "--dry-run", "--short", "--json"]
    response = subprocess.run([*command, *args], capture_output=True, check=True)
    assert json.loads(response.stdout)["dry_run"] is True
    assert b"SYNTHETIC-999" not in response.stdout and b"34.1" not in response.stdout
    bad = subprocess.run([*command, "edit", str(jpeg), "--author", "Asya"], capture_output=True)
    assert bad.returncode == 2


def test_png_editorial_and_confirmed_timestamp(tmp_path: Path) -> None:
    from datetime import datetime

    from asya_media_engine.models import EditorialProfile

    path = tmp_path / "source.png"
    target = tmp_path / "target.png"
    Image.new("RGBA", (8, 8), "red").save(path)
    request = MetadataEditRequest(
        mode=EditMode.EDIT,
        title="Fixture",
        editorial=EditorialProfile(location="Silver Lake"),
        confirmed_captured_at=datetime.fromisoformat("2024-08-02T12:00:00-07:00"),
    )
    result = LocalMetadataEngine().process(path, request, output=target)
    assert result.verification is not None and result.verification.passed
    assert result.after is not None
    assert any(
        tag.name == "Coverage" and "Silver Lake" in str(tag.value) for tag in result.after.tags
    )
    assert not any(tag.category == "geographic" for tag in result.after.tags)
    assert result.manifest is not None and result.manifest.plan.variant_id == request.variant_id


def test_signed_provenance_blocks_even_dry_run(jpeg: Path) -> None:
    jpeg.write_bytes(jpeg.read_bytes() + b"synthetic-c2pa-marker")
    engine = LocalMetadataEngine()
    assert engine.inspect(jpeg).provenance is ProvenanceStatus.SIGNED_OR_EMBEDDED
    output = jpeg.with_name("never-published.jpg")
    with pytest.raises(InspectionError) as caught:
        engine.process(
            jpeg,
            MetadataEditRequest(mode=EditMode.EDIT, author="Asya"),
            output=output,
            dry_run=True,
        )
    assert caught.value.code == ErrorCode.PROVENANCE_PROTECTED and not output.exists()


def test_exiftool_timeout_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    from asya_media_engine.inspector.tools import ToolOutput, run_tool

    def slow_command(
        args: list[str],
        *,
        timeout: float,
        limit: int,
        cwd: Path | None = None,
    ) -> ToolOutput:
        assert args[0] == "exiftool" and timeout == 1
        return run_tool(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            timeout=timeout,
            limit=limit,
            cwd=cwd,
        )

    monkeypatch.setattr("asya_media_engine.metadata.adapter.run_tool", slow_command)
    with pytest.raises(InspectionError) as caught:
        ExifToolAdapter(Settings(metadata_timeout_seconds=1)).version()
    assert caught.value.code == ErrorCode.INSPECTION_TIMEOUT


def test_write_rejects_argument_injection(jpeg: Path) -> None:
    request = MetadataEditRequest(mode=EditMode.EDIT, description="text\n-overwrite_original")
    with pytest.raises(InspectionError) as caught:
        LocalMetadataEngine().process(jpeg, request, dry_run=True)
    assert caught.value.code == ErrorCode.UNSUPPORTED_OPERATION


def test_failed_readback_does_not_publish(jpeg: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from asya_media_engine.metadata.models import MetadataOperation
    from asya_media_engine.metadata.service import MetadataVerificationError

    engine = LocalMetadataEngine()
    output = jpeg.with_name("unverified.jpg")

    def skip_write(path: Path, operations: list[MetadataOperation]) -> None:
        assert path != jpeg and operations

    monkeypatch.setattr(engine.adapter, "write", skip_write)
    with pytest.raises(MetadataVerificationError) as caught:
        engine.process(jpeg, MetadataEditRequest(mode=EditMode.EDIT, author="Asya"), output=output)
    record = caught.value.result
    assert record.verification is not None and not record.verification.passed
    assert record.diff is not None and record.diff.counts()["verification_failed"] == 1
    assert not output.exists() and not list(jpeg.parent.glob(".asya-meta-*"))


def test_concurrent_output_is_preserved(jpeg: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from asya_media_engine.metadata.models import MetadataOperation

    engine = LocalMetadataEngine()
    output = jpeg.with_name("claimed.jpg")
    native_write = engine.adapter.write

    def write_and_claim(path: Path, operations: list[MetadataOperation]) -> None:
        native_write(path, operations)
        output.write_bytes(b"other writer")

    monkeypatch.setattr(engine.adapter, "write", write_and_claim)
    with pytest.raises(InspectionError) as caught:
        engine.process(jpeg, MetadataEditRequest(mode=EditMode.EDIT, author="Asya"), output=output)
    assert caught.value.code == ErrorCode.OUTPUT_ERROR
    assert output.read_bytes() == b"other writer" and not list(jpeg.parent.glob(".asya-meta-*"))


def test_png_clean_selected_gps(tmp_path: Path) -> None:
    path = tmp_path / "geo.png"
    output = tmp_path / "clean.png"
    Image.new("RGB", (8, 8), "blue").save(path)
    exif_write(
        path,
        "-GPS:GPSLatitude=34.1",
        "-GPS:GPSLatitudeRef=N",
        "-GPS:GPSLongitude=118.4",
        "-GPS:GPSLongitudeRef=W",
    )
    engine = LocalMetadataEngine()
    assert any(tag.name == "GPSLatitude" for tag in engine.inspect(path).tags)
    result = engine.process(
        path,
        MetadataEditRequest(mode=EditMode.CLEAN, remove_gps=True),
        output=output,
    )
    assert result.verification is not None and result.verification.passed
    assert result.after is not None and not any(
        tag.name == "GPSLatitude" for tag in result.after.tags
    )


@pytest.mark.parametrize(
    "fixture",
    [
        "0,v,SHA256={digest}\n1,a,SHA256={digest}\n",
        "#format: stream checksums\n#version: 2\n#hash: SHA256\n"
        "#stream#, size, hash\n0,         123, {digest}\n1,          45, {digest}\n",
    ],
)
def test_streamhash_accepts_both_ffmpeg_output_versions(fixture: str) -> None:
    from asya_media_engine.metadata.verification import parse_streamhash

    digest = "e" * 64
    assert parse_streamhash(fixture.format(digest=digest).encode(), 2) == {"0": digest, "1": digest}
