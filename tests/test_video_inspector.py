import hashlib
import subprocess
from pathlib import Path

import pytest

from asya_media_engine.config import Settings
from asya_media_engine.inspector.errors import ErrorCode, InspectionError
from asya_media_engine.inspector.models import InspectionDepth
from asya_media_engine.inspector.service import LocalMediaInspector
from asya_media_engine.inspector.tools import run_tool


@pytest.fixture
def mp4(tmp_path: Path) -> Path:
    path = tmp_path / "видео тест.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=64x48:r=30000/1001:d=0.3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=500:duration=0.3",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "1:a",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-metadata:s:a:1",
            "language=eng",
            str(path),
        ],
        check=True,
        timeout=30,
    )
    return path


def test_mp4_fast_and_deep(mp4: Path) -> None:
    before = hashlib.sha256(mp4.read_bytes()).hexdigest()
    inspector = LocalMediaInspector()
    fast = inspector.inspect(mp4)
    deep = inspector.inspect(mp4, depth=InspectionDepth.DEEP)
    assert fast.file.actual_format == "mp4"
    assert fast.video is not None and deep.video is not None
    assert fast.video.video_streams[0].codec == "h264"
    assert fast.video.video_streams[0].average_frame_rate == "30000/1001"
    assert fast.video.video_streams[0].counted_frames is None
    assert deep.video.video_streams[0].counted_frames == 9
    assert deep.video.video_streams[0].reported_frames == 9
    assert [track.codec for track in fast.video.audio_streams] == ["aac", "aac"]
    assert fast.video.audio_streams[1].language == "eng"
    assert deep.video.decode_verified
    assert deep.file.sha256 == before == hashlib.sha256(mp4.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("extension", "codec", "expected_codec"),
    [("mov", "libx264", "h264"), ("webm", "libvpx-vp9", "vp9"), ("mkv", "libx264", "h264")],
)
def test_video_containers(tmp_path: Path, extension: str, codec: str, expected_codec: str) -> None:
    path = tmp_path / f"silent.{extension}"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=32x24:r=5:d=0.4",
            "-an",
            "-c:v",
            codec,
            str(path),
        ],
        check=True,
        timeout=30,
    )
    result = LocalMediaInspector().inspect(path, depth=InspectionDepth.DEEP)
    assert result.file.actual_format == extension
    assert result.video is not None and not result.video.has_audio
    assert result.video.video_streams[0].codec == expected_codec


def test_rotation(mp4: Path) -> None:
    rotated = mp4.with_name("rotation.mov")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-display_rotation",
            "90",
            "-i",
            str(mp4),
            "-map",
            "0:v",
            "-c",
            "copy",
            str(rotated),
        ],
        check=True,
        timeout=30,
    )
    result = LocalMediaInspector().inspect(rotated)
    assert result.video is not None
    assert result.video.video_streams[0].rotation == 90


def test_missing_ffprobe(mp4: Path) -> None:
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector(Settings(ffprobe=str(mp4.with_suffix(".exe")))).inspect(mp4)
    assert caught.value.code == ErrorCode.TOOL_UNAVAILABLE


def test_tool_timeout() -> None:
    import sys

    with pytest.raises(InspectionError) as caught:
        run_tool([sys.executable, "-c", "import time; time.sleep(10)"], timeout=0.2, limit=4096)
    assert caught.value.code == ErrorCode.INSPECTION_TIMEOUT


def test_tool_output_limit() -> None:
    import sys

    with pytest.raises(InspectionError) as caught:
        run_tool(
            [sys.executable, "-c", "import os; os.write(2, b'a' * 20000)"], timeout=10, limit=4096
        )
    assert caught.value.code == ErrorCode.RESOURCE_LIMIT_EXCEEDED


def test_deep_rejects_damaged_payload(mp4: Path) -> None:
    faststart = mp4.with_name("faststart.mp4")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(mp4),
            "-map",
            "0",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(faststart),
        ],
        check=True,
        timeout=30,
    )
    contents = faststart.read_bytes()
    faststart.write_bytes(contents[: contents.index(b"mdat") + 8])
    with pytest.raises(InspectionError) as caught:
        LocalMediaInspector().inspect(faststart, depth=InspectionDepth.DEEP)
    assert caught.value.code in {ErrorCode.DECODE_ERROR, ErrorCode.INVALID_MEDIA}
