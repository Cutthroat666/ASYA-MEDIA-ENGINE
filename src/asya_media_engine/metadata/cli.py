"""Operator-facing metadata commands and privacy-preserving summaries."""

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..config import Settings
from ..inspector.errors import ErrorCode, InspectionError
from ..models import EditorialProfile
from .models import (
    ChangeKind,
    EditMode,
    ExtendedMetadataSnapshot,
    MetadataDiff,
    MetadataEditRequest,
    MetadataProcessingResult,
)
from .policy import MetadataPolicy
from .service import LocalMetadataEngine, MetadataVerificationError


def register(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="metadata_command", required=True)
    inspect = sub.add_parser("inspect", help="Читать расширенные метаданные")
    diff = sub.add_parser("diff", help="Сравнить метаданные двух файлов")
    clean = sub.add_parser("clean", help="Удалить выбранные персональные поля")
    edit = sub.add_parser("edit", help="Обновить разрешённые поля")
    capability = sub.add_parser("capabilities", help="Показать матрицу форматов")
    for command in (inspect, diff, clean, edit):
        command.add_argument("source", type=Path)
        command.add_argument("--short", action="store_true", help="Скрыть имена и значения тегов")
    diff.add_argument("result", type=Path)
    for command in (clean, edit):
        command.add_argument("--output", type=Path)
        command.add_argument("--dry-run", action="store_true")
    clean.add_argument("--gps", action="store_true", help="Удалить GPS из известных полей")
    clean.add_argument("--device-ids", action="store_true", help="Удалить серийные номера JPEG")
    for field in ("author", "description", "title", "project-id"):
        edit.add_argument(f"--{field}")
    edit.add_argument("--keyword", action="append", default=[])
    edit.add_argument("--editorial", action="store_true", help="Записать редакционную локацию")
    edit.add_argument("--editorial-location")
    edit.add_argument("--editorial-city")
    edit.add_argument("--editorial-state")
    edit.add_argument("--editorial-country")
    edit.add_argument("--editorial-timezone")
    edit.add_argument("--confirmed-captured-at", help="Подтверждённое время съёмки с UTC-смещением")
    for command in (inspect, diff, clean, edit, capability):
        command.add_argument("--json", action="store_true")


def _request(args: argparse.Namespace) -> MetadataEditRequest:
    if args.metadata_command == "clean":
        return MetadataEditRequest(
            mode=EditMode.CLEAN,
            remove_gps=args.gps or not args.device_ids,
            remove_device_ids=args.device_ids,
        )
    editorial = {
        key: getattr(args, f"editorial_{key}")
        for key in ("city", "state", "country", "timezone", "location")
        if getattr(args, f"editorial_{key}") is not None
    }
    try:
        return MetadataEditRequest.model_validate(
            {
                "mode": EditMode.EDIT,
                "author": args.author,
                "description": args.description,
                "title": args.title,
                "keywords": args.keyword,
                "project_id": args.project_id,
                "editorial": EditorialProfile.model_validate(editorial)
                if args.editorial or editorial
                else None,
                "confirmed_captured_at": args.confirmed_captured_at,
            }
        )
    except ValidationError as exc:
        raise InspectionError(
            ErrorCode.UNSUPPORTED_OPERATION, "Проверьте значения полей и формат даты."
        ) from exc


def _short(
    result: ExtendedMetadataSnapshot | MetadataDiff | MetadataProcessingResult,
) -> dict[str, Any]:
    if isinstance(result, ExtendedMetadataSnapshot):
        return {
            "format": result.inspection.file.actual_format,
            "exiftool_version": result.exiftool_version,
            "provenance": result.provenance.value,
            "tag_counts": dict(Counter(tag.category.value for tag in result.tags)),
            "warnings": [warning.code for warning in result.warnings],
        }
    if isinstance(result, MetadataDiff):
        return {"changes": result.counts()}
    return {
        "dry_run": result.dry_run,
        "planned_operations": len(result.plan.operations),
        "changes": result.diff.counts() if result.diff else None,
        "checks": result.verification.checks if result.verification else None,
        "verified": result.verification.passed if result.verification else None,
    }


def _render(
    result: ExtendedMetadataSnapshot | MetadataDiff | MetadataProcessingResult,
    *,
    as_json: bool,
    short: bool,
) -> None:
    if as_json:
        print(
            json.dumps(_short(result), ensure_ascii=False, indent=2)
            if short
            else result.model_dump_json(indent=2)
        )
        return
    summary = _short(result)
    if isinstance(result, ExtendedMetadataSnapshot):
        print(f"Формат {summary['format']} · ExifTool {summary['exiftool_version']}")
        print(f"Происхождение: {summary['provenance']}")
        print("Теги по категориям:", summary["tag_counts"])
        for warning in result.warnings:
            print(warning.message)
    else:
        if isinstance(result, MetadataProcessingResult):
            if result.dry_run:
                print(f"Пробный запуск. Операций в плане: {summary['planned_operations']}")
                if not short:
                    for operation in result.plan.operations:
                        print(f"  {operation.selector}")
                return
            print("Проверка пройдена." if summary["verified"] else "Проверка не пройдена.")
        print("Изменения:", summary["changes"])
        diff = result if isinstance(result, MetadataDiff) else result.diff
        if diff is not None and not short:
            for entry in diff.entries:
                if entry.operation is not ChangeKind.UNCHANGED:
                    label = json.dumps(f"{entry.group.name}:{entry.name}", ensure_ascii=False)
                    print(f"  {entry.operation.value} {label}")


def run_metadata(args: argparse.Namespace, settings: Settings) -> int:
    command = args.metadata_command
    if command == "capabilities":
        capabilities = MetadataPolicy.capabilities()
        if args.json:
            print(json.dumps([item.model_dump(mode="json") for item in capabilities], indent=2))
        else:
            for item in capabilities:
                access = "чтение, правка и очистка" if item.edit else "только чтение"
                print(f"{item.format}: {access}")
        return 0

    engine = LocalMetadataEngine(settings)
    result: ExtendedMetadataSnapshot | MetadataDiff | MetadataProcessingResult
    try:
        if command == "inspect":
            result = engine.inspect(args.source)
        elif command == "diff":
            result = engine.diff(args.source, args.result)
        else:
            result = engine.process(
                args.source,
                _request(args),
                output=args.output,
                dry_run=args.dry_run,
            )
    except MetadataVerificationError as exc:
        if args.json:
            _render(exc.result, as_json=True, short=args.short)
        raise
    _render(result, as_json=args.json, short=args.short)
    return 0
