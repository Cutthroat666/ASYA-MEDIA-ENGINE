"""Read, plan, stage, verify, and publish metadata-only changes."""

import hashlib
import os
import shutil
import stat
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from pydantic import JsonValue

from ..config import Settings
from ..inspector.errors import ErrorCode, InspectionError
from ..inspector.input import SUFFIXES, input_snapshot, local_path, path_stat
from ..inspector.models import FileInformation, InspectionDepth, InspectionWarning
from ..inspector.service import LocalMediaInspector
from ..models import ProcessingManifest, ProcessingMode, ProcessingPlan
from .adapter import ExifToolAdapter
from .models import (
    Category,
    ChangeKind,
    ContentHashes,
    DiffEntry,
    ExtendedMetadataSnapshot,
    MetadataDiff,
    MetadataEditPlan,
    MetadataEditRequest,
    MetadataGroup,
    MetadataProcessingResult,
    MetadataVerification,
)
from .policy import MetadataPolicy, matching_tags
from .tags import compare_tags, conflict_warnings, make_tags, provenance_status
from .verification import content_hashes, technical_match


class MetadataVerificationError(InspectionError):
    def __init__(self, result: MetadataProcessingResult) -> None:
        super().__init__(
            ErrorCode.VERIFICATION_FAILED, "Проверка не пройдена. Результат не опубликован."
        )
        self.result = result


class LocalMetadataEngine:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings if settings is not None else Settings()
        self.inspector = LocalMediaInspector(self.settings)
        self.adapter = ExifToolAdapter(self.settings)
        self.policy = MetadataPolicy()

    def _inspect(
        self, snapshot: Path, file: FileInformation, *, depth: InspectionDepth, version: str
    ) -> ExtendedMetadataSnapshot:
        technical = self.inspector.inspect_snapshot(snapshot, file, depth=depth)
        raw, tool_warning = self.adapter.read(snapshot)
        tags = make_tags(raw)
        if technical.video is not None:
            format_tags: dict[str, JsonValue] = {
                f"container:{name}": value for name, value in technical.metadata.format_tags.items()
            }
            for index, stream_tags in technical.metadata.stream_tags.items():
                format_tags.update(
                    {f"stream.{index}:{name}": value for name, value in stream_tags.items()}
                )
            tags.extend(make_tags(format_tags, source="ffprobe"))
        warnings = conflict_warnings(tags)
        if tool_warning:
            warnings.append(
                InspectionWarning(
                    code="exiftool_warning",
                    message="ExifTool сообщил предупреждение о структуре метаданных.",
                )
            )
        return ExtendedMetadataSnapshot(
            inspection=technical,
            exiftool_version=version,
            tags=tags,
            provenance=provenance_status(snapshot, tags),
            warnings=warnings,
        )

    def inspect(self, source: Path) -> ExtendedMetadataSnapshot:
        with input_snapshot(source, self.settings) as (snapshot, file):
            return self._inspect(
                snapshot, file, depth=InspectionDepth.FAST, version=self.adapter.version()
            )

    def diff(self, source: Path, result: Path) -> MetadataDiff:
        return compare_tags(self.inspect(source).tags, self.inspect(result).tags)

    def process(
        self,
        source: Path,
        request: MetadataEditRequest,
        *,
        output: Path | None = None,
        dry_run: bool = False,
    ) -> MetadataProcessingResult:
        with input_snapshot(source, self.settings) as (snapshot, file):
            version = self.adapter.version()
            before = self._inspect(snapshot, file, depth=InspectionDepth.FAST, version=version)
            plan = self.policy.plan(before, request)
            if dry_run:
                if output is not None:
                    _check_destination(output, file)
                return MetadataProcessingResult(dry_run=True, plan=plan, before=before)
            if output is None:
                raise InspectionError(
                    ErrorCode.OUTPUT_ERROR, "Укажите --output для записи результата."
                )
            destination = _check_destination(output, file)
            try:
                return self._stage(snapshot, before, destination, plan, version)
            except OSError as exc:
                raise InspectionError(
                    ErrorCode.OUTPUT_ERROR, "Не удалось подготовить или опубликовать рабочую копию."
                ) from exc

    def _stage(
        self,
        snapshot: Path,
        before: ExtendedMetadataSnapshot,
        destination: Path,
        plan: MetadataEditPlan,
        version: str,
    ) -> MetadataProcessingResult:
        file = before.inspection.file
        output_directory = path_stat(destination.parent)
        if shutil.disk_usage(destination.parent).free < 2 * file.size_bytes + 1_048_576:
            raise InspectionError(
                ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Недостаточно места для рабочей копии."
            )
        before.inspection = self.inspector.inspect_snapshot(
            snapshot, file, depth=InspectionDepth.DEEP
        )
        original_hashes = content_hashes(snapshot, before.inspection, self.settings)
        with TemporaryDirectory(prefix=".asya-meta-", dir=destination.parent) as directory:
            stage = Path(directory) / f"work{destination.suffix.lower()}"
            shutil.copyfile(snapshot, stage)
            stage.chmod(0o600)
            self.adapter.write(stage, plan.operations)
            after_file = _finish_file(stage, destination, file, self.settings.max_input_bytes)
            after = self._inspect(stage, after_file, depth=InspectionDepth.DEEP, version=version)
            edited_hashes = content_hashes(stage, after.inspection, self.settings)
            diff = compare_tags(before.tags, after.tags)
            verification = _verify(before, after, plan, original_hashes, edited_hashes, diff)
            result = MetadataProcessingResult(
                dry_run=False,
                plan=plan,
                before=before,
                after=after,
                diff=diff,
                verification=verification,
            )
            if not verification.passed:
                raise MetadataVerificationError(result)
            now = datetime.now(UTC)
            result.processed_at = now
            result.output_name = destination.name
            result.manifest = ProcessingManifest(
                source_id=uuid5(NAMESPACE_URL, f"sha256:{file.sha256}"),
                source_sha256=file.sha256,
                plan=ProcessingPlan(
                    variant_id=plan.request.variant_id,
                    mode=ProcessingMode.CLEAN,
                    configuration=plan.model_dump(mode="json"),
                ),
                tools={**after.inspection.tools, "exiftool": version},
                processed_at=now,
            )
            # Both paths are on the destination filesystem; link publishes a complete
            # verified file atomically and refuses an existing name, including a link.
            if not os.path.samestat(output_directory, path_stat(destination.parent)):
                raise InspectionError(ErrorCode.OUTPUT_ERROR, "Выходной каталог изменился.")
            stage.chmod(0o600)
            os.link(stage, destination)
            return result


def _check_destination(output: Path, file: FileInformation) -> Path:
    destination = local_path(output)
    if destination.suffix.lower() not in SUFFIXES[file.actual_format]:
        raise InspectionError(
            ErrorCode.OUTPUT_ERROR, "Расширение результата должно соответствовать формату."
        )
    try:
        if not stat.S_ISDIR(path_stat(destination.parent).st_mode) or os.path.lexists(destination):
            raise InspectionError(
                ErrorCode.OUTPUT_ERROR, "Выходной каталог или имя результата недоступны."
            )
    except OSError as exc:
        raise InspectionError(ErrorCode.OUTPUT_ERROR, "Выходной каталог недоступен.") from exc
    return destination


def _finish_file(
    stage: Path, destination: Path, original: FileInformation, limit: int
) -> FileInformation:
    size = stage.stat().st_size
    if not 0 < size <= limit:
        raise InspectionError(
            ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Размер результата вышел за допустимые пределы."
        )
    with stage.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return original.model_copy(
        update={
            "filename": destination.name,
            "extension": destination.suffix.lower(),
            "size_bytes": size,
            "sha256": digest,
        }
    )


def _verify(
    before: ExtendedMetadataSnapshot,
    after: ExtendedMetadataSnapshot,
    plan: MetadataEditPlan,
    original: ContentHashes,
    edited: ContentHashes,
    diff: MetadataDiff,
) -> MetadataVerification:
    fail: list[str] = []
    verified_tags: set[tuple[str, str, str]] = set()
    for operation in plan.operations:
        observed = [after.tags[index] for index in matching_tags(after, operation.selector)]
        expected: JsonValue = (
            list(operation.values)
            if operation.selector in {"XMP-dc:Creator", "XMP-dc:Subject"}
            else (operation.values[0] if operation.values else None)
        )
        if operation.selector == "XMP-exif:DateTimeOriginal" and plan.request.confirmed_captured_at:
            wanted = plan.request.confirmed_captured_at
            matched = len(observed) == 1 and isinstance(observed[0].normalized, str)
            if matched and isinstance(observed[0].normalized, str):
                matched = datetime.fromisoformat(observed[0].normalized) == wanted
        else:
            matched = (
                not observed
                if not operation.values
                else (len(observed) == 1 and observed[0].value == expected)
            )
        if matched:
            originals = [before.tags[index] for index in matching_tags(before, operation.selector)]
            verified_tags.update(
                (tag.group.source, tag.group.name, tag.name) for tag in originals + observed
            )
        else:
            fail.append(operation.selector)
            group, name = operation.selector.split(":")
            diff.entries.append(
                DiffEntry(
                    group=MetadataGroup(source="policy", name=group),
                    name=name,
                    category=Category.UNKNOWN,
                    operation=ChangeKind.VERIFICATION_FAILED,
                    new=observed[0].value if observed else None,
                    verification="failed",
                )
            )
    for item in diff.entries:
        if (item.group.source, item.group.name, item.name) in verified_tags:
            item.verification = "verified"
    protected = {Category.PROVENANCE, Category.COPYRIGHT}
    is_photo = before.inspection.photo is not None
    checks: dict[str, bool | None] = {
        "requested_fields": not fail,
        "provenance_and_copyright": before.provenance == after.provenance
        and all(
            item.operation == ChangeKind.UNCHANGED
            for item in diff.entries
            if item.category in protected
        ),
        "media_characteristics": technical_match(before.inspection, after.inspection),
        "decoded_pixels": original.decoded_content == edited.decoded_content if is_photo else None,
        "icc_profile": original.icc_sha256 == edited.icc_sha256
        and all(
            item.operation == ChangeKind.UNCHANGED
            for item in diff.entries
            if item.group.name.startswith("ICC_Profile")
        ),
        "encoded_streams": None if is_photo else original.encoded_streams == edited.encoded_streams,
        "codec_extradata": None
        if is_photo
        else original.stream_extradata == edited.stream_extradata,
        "exiftool_clean_readback": not any(
            warning.code == "exiftool_warning" for warning in after.warnings
        ),
    }
    return MetadataVerification(
        passed=all(state is not False for state in checks.values()),
        before=original,
        after=edited,
        checks=checks,
        failed_fields=fail,
    )
