import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from asya_media_engine.config import Settings
from asya_media_engine.log import JsonFormatter
from asya_media_engine.models import EditorialProfile, MediaKind, MediaSource, ProcessingRequest


def test_settings_read_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ASYA_MAX_INPUT_BYTES", "1024")
    assert Settings().max_input_bytes == 1024
    monkeypatch.setenv("ASYA_MAX_INPUT_BYTES", "0")
    with pytest.raises(ValidationError):
        Settings()


def test_local_target_limit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ASYA_MAX_INPUT_BYTES", raising=False)
    assert Settings().max_input_bytes == 500_000_000


def test_default_profile_handles_dst() -> None:
    zone = EditorialProfile().zone
    assert datetime(2026, 1, 1, 12, tzinfo=UTC).astimezone(zone).hour == 4
    assert datetime(2026, 7, 1, 12, tzinfo=UTC).astimezone(zone).hour == 5


def test_unknown_timezone_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EditorialProfile(timezone="Not/AZone")


def test_request_defaults_to_hard_and_accepts_custom_count() -> None:
    assert ProcessingRequest(variant_count=7).mode == "hard"
    with pytest.raises(ValidationError):
        ProcessingRequest(variant_count=0)


def test_source_requires_sha256(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        MediaSource(
            id=uuid4(),
            path=tmp_path / "synthetic.png",
            kind=MediaKind.PHOTO,
            sha256="wrong",
            size_bytes=10,
        )


def test_structured_log_includes_job_context() -> None:
    record = logging.LogRecord("asya_media_engine", logging.INFO, __file__, 1, "job %s", (1,), None)
    record.job_id = "synthetic-job"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["job_id"] == "synthetic-job"
    assert payload["level"] == "INFO"
    assert payload["message"] == "job 1"
