import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from asya_media_engine.config import Settings
from asya_media_engine.inspector.errors import ErrorCode, InspectionError
from asya_media_engine.inspector.models import InspectionDepth, InspectionResult
from asya_media_engine.inspector.service import LocalMediaInspector


@pytest.fixture
def photo(tmp_path: Path) -> Path:
    path = tmp_path / "тест фото.png"
    Image.new("RGBA", (32, 16)).save(path)
    return path


@pytest.mark.parametrize(
    ("extension", "actual"),
    [("jpg", "jpeg"), ("png", "png"), ("webp", "webp"), ("tiff", "tiff")],
)
def test_photo_formats(tmp_path: Path, extension: str, actual: str) -> None:
    path = tmp_path / f"image.{extension}"
    Image.new("RGB", (32, 16)).save(path)
    result = LocalMediaInspector().inspect(path)
    assert result.file.actual_format == actual
    assert result.photo is not None and result.photo.width == 32


def test_orientation(tmp_path: Path) -> None:
    path = tmp_path / "rotated.jpg"
    exif = Image.Exif()
    exif[274] = 6
    exif[271] = "Synthetic camera"
    Image.new("RGB", (32, 16)).save(path, exif=exif)
    result = LocalMediaInspector().inspect(path)
    assert result.photo is not None
    assert (result.photo.display_width, result.photo.display_height) == (16, 32)
    assert result.photo.exif_orientation == 6
    assert result.metadata.device["Make"] == "Synthetic camera"


def test_photo_json_and_hash(photo: Path) -> None:
    original = hashlib.sha256(photo.read_bytes()).hexdigest()
    result = LocalMediaInspector().inspect(photo, depth=InspectionDepth.DEEP)
    assert result.photo is not None and result.photo.has_alpha
    assert result.file.filename == photo.name
    assert result.file.sha256 == original == hashlib.sha256(photo.read_bytes()).hexdigest()
    assert InspectionResult.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("absent.png", None, ErrorCode.FILE_NOT_FOUND),
        ("empty.png", b"", ErrorCode.EMPTY_FILE),
        ("unknown.bin", b"example", ErrorCode.UNSUPPORTED_FORMAT),
        ("broken.png", b"\x89PNG\r\n\x1a\n", ErrorCode.INVALID_MEDIA),
        ("broken.mp4", b"\0\0\0\x18ftypisom" + bytes(12), ErrorCode.INVALID_MEDIA),
    ],
)
def test_typed_file_failures(
    tmp_path: Path, name: str, content: bytes | None, code: ErrorCode
) -> None:
    path = tmp_path / name
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector().inspect(path)
    assert caught.value.code == code


def test_extension_mismatch(photo: Path) -> None:
    path = photo.rename(photo.with_suffix(".jpg"))
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector().inspect(path)
    assert caught.value.code == ErrorCode.INVALID_MEDIA


@pytest.mark.parametrize(
    ("settings", "code"),
    [
        (Settings(max_input_bytes=10), ErrorCode.FILE_TOO_LARGE),
        (Settings(max_image_pixels=10), ErrorCode.RESOURCE_LIMIT_EXCEEDED),
        (Settings(max_image_dimension=10), ErrorCode.RESOURCE_LIMIT_EXCEEDED),
    ],
)
def test_limits(photo: Path, settings: Settings, code: ErrorCode) -> None:
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector(settings).inspect(photo)
    assert caught.value.code == code


def test_path_policy(photo: Path) -> None:
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector().inspect(photo.parent / ".." / photo.parent.name / photo.name)
    assert caught.value.code == ErrorCode.UNSAFE_MEDIA


def test_cli_exit_codes_and_no_overwrite(photo: Path) -> None:
    command = [sys.executable, "-m", "asya_media_engine.cli", "inspect"]
    result = subprocess.run([*command, str(photo), "--json"], capture_output=True, check=True)
    assert json.loads(result.stdout)["kind"] == "photo"
    bad = subprocess.run([*command, str(photo.with_suffix(".missing"))], capture_output=True)
    assert bad.returncode == 2 and b"file_not_found" in bad.stderr
    original = photo.read_bytes()
    refused = subprocess.run([*command, str(photo), "--output", str(photo)], capture_output=True)
    assert refused.returncode == 2 and photo.read_bytes() == original


def test_animated_png(photo: Path) -> None:
    frames = [Image.new("RGBA", (8, 4), color) for color in ("red", "blue")]
    frames[0].save(photo, save_all=True, append_images=frames[1:], duration=100)
    inspector = LocalMediaInspector()
    fast = inspector.inspect(photo)
    deep = inspector.inspect(photo, depth=InspectionDepth.DEEP)
    assert fast.photo is not None and deep.photo is not None
    assert deep.photo.is_animated and deep.photo.frame_count == deep.photo.decoded_frames == 2
    assert fast.photo.decoded_frames == 1 and fast.warnings[0].code == "partial_decode"
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector(Settings(max_decoded_image_pixels=50)).inspect(
            photo, depth=InspectionDepth.DEEP
        )
    assert caught.value.code == ErrorCode.RESOURCE_LIMIT_EXCEEDED


def test_network_path_is_rejected() -> None:
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector().inspect(Path("//invalid-server/invalid-share/input.png"))
    assert caught.value.code == ErrorCode.UNSAFE_MEDIA


def test_configured_root_restricts_input(photo: Path) -> None:
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector(Settings(inspection_root=photo.parent / "different")).inspect(photo)
    assert caught.value.code == ErrorCode.UNSAFE_MEDIA


def test_reject_link_or_junction(photo: Path) -> None:
    if sys.platform == "win32":
        directory = photo.parent / "originals"
        directory.mkdir()
        photo = photo.rename(directory / photo.name)
        junction = directory.with_name("alias")
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "New-Item -ItemType Junction -Path $env:ASYA_TEST_LINK "
                "-Target $env:ASYA_TEST_TARGET -ErrorAction Stop",
            ],
            env={**os.environ, "ASYA_TEST_LINK": str(junction), "ASYA_TEST_TARGET": str(directory)},
            check=True,
            capture_output=True,
            timeout=20,
        )
        alias = junction / photo.name
    else:
        alias = photo.with_name("link.png")
        alias.symlink_to(photo)
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector().inspect(alias)
    assert caught.value.code == ErrorCode.UNSAFE_MEDIA


def test_heic_is_not_claimed_supported(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.heic"
    path.write_bytes(b"\0\0\0\x18ftypheic" + bytes(12))
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector().inspect(path)
    assert caught.value.code == ErrorCode.UNSUPPORTED_FORMAT


def test_cli_writes_a_new_report(photo: Path) -> None:
    destination = photo.with_suffix(".json")
    command = [sys.executable, "-m", "asya_media_engine.cli", "inspect", str(photo)]
    subprocess.run([*command, "--output", str(destination)], check=True, capture_output=True)
    result = InspectionResult.model_validate_json(destination.read_bytes())
    assert result.file.filename == photo.name and result.photo is not None


def test_tiff_orientation_reports_raw_and_display_dimensions(tmp_path: Path) -> None:
    path = tmp_path / "tagged.tiff"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (30, 12)).save(path, exif=exif)
    result = LocalMediaInspector().inspect(path)
    assert result.photo is not None
    assert (result.photo.width, result.photo.height) == (30, 12)
    assert (result.photo.display_width, result.photo.display_height) == (12, 30)
