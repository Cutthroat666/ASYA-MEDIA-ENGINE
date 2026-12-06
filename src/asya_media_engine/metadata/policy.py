"""Explicit field-level allowlist and provenance-aware planning."""

import unicodedata

from ..inspector.errors import ErrorCode, InspectionError
from .models import (
    EditMode,
    ExtendedMetadataSnapshot,
    MetadataCapability,
    MetadataEditPlan,
    MetadataEditRequest,
    MetadataOperation,
    ProvenanceStatus,
)

_WRITABLE = {"jpeg", "png", "mp4", "mov"}
_READABLE = _WRITABLE | {"tiff", "webp", "webm", "mkv"}
_EDITORIAL = {
    "author": "XMP-dc:Creator",
    "description": "XMP-dc:Description",
    "title": "XMP-dc:Title",
    "project_id": "XMP-dc:Identifier",
}
WRITE_SELECTORS = frozenset(
    [*_EDITORIAL.values(), "XMP-dc:Subject", "XMP-dc:Coverage", "XMP-exif:DateTimeOriginal"]
)
_JPEG_IDS = (
    "ExifIFD:SerialNumber",
    "ExifIFD:LensSerialNumber",
    "XMP-exifEX:BodySerialNumber",
    "XMP-exifEX:LensSerialNumber",
    "XMP-aux:SerialNumber",
    "XMP-aux:LensSerialNumber",
)
_XMP_GPS = tuple(
    f"XMP-exif:{name}"
    for name in (
        "GPSLatitude",
        "GPSLongitude",
        "GPSAltitude",
        "GPSAltitudeRef",
        "GPSDateTime",
        "GPSDestLatitude",
        "GPSDestLongitude",
        "GPSHPositioningError",
    )
)
_QT_GPS = ("Keys:GPSCoordinates", "ItemList:GPSCoordinates", "UserData:GPSCoordinates")
DELETE_SELECTORS = frozenset(("GPS:all", *_JPEG_IDS, *_XMP_GPS, *_QT_GPS))


def validate_value(value: str) -> None:
    if any(unicodedata.category(char) in {"Cc", "Zl", "Zp"} for char in value):
        raise InspectionError(
            ErrorCode.UNSUPPORTED_OPERATION, "Значения записи должны состоять из одной строки."
        )


def matching_tags(snapshot: ExtendedMetadataSnapshot, selector: str) -> list[int]:
    group, name = selector.split(":", 1)
    return [
        index
        for index, tag in enumerate(snapshot.tags)
        if tag.group.source == "exiftool"
        and group in tag.group.name.split(":")
        and (name == "all" or tag.name == name)
    ]


class MetadataPolicy:
    @staticmethod
    def capabilities() -> list[MetadataCapability]:
        return [
            MetadataCapability(
                format=name, read=True, edit=name in _WRITABLE, clean=name in _WRITABLE
            )
            for name in sorted(_READABLE)
        ]

    def plan(
        self, snapshot: ExtendedMetadataSnapshot, request: MetadataEditRequest
    ) -> MetadataEditPlan:
        actual = snapshot.inspection.file.actual_format
        photo = snapshot.inspection.photo
        if actual not in _WRITABLE or (photo is not None and photo.frame_count != 1):
            raise InspectionError(
                ErrorCode.UNSUPPORTED_OPERATION, "Формат доступен только для чтения."
            )
        if snapshot.provenance is ProvenanceStatus.SIGNED_OR_EMBEDDED:
            raise InspectionError(
                ErrorCode.PROVENANCE_PROTECTED,
                "Есть признаки подписанного происхождения. Запись заблокирована.",
            )
        if any(warning.code == "exiftool_warning" for warning in snapshot.warnings):
            raise InspectionError(
                ErrorCode.UNSUPPORTED_OPERATION,
                "ExifTool предупредил о структуре файла. Запись заблокирована.",
            )

        editorial = {selector: getattr(request, field) for field, selector in _EDITORIAL.items()}
        if request.editorial is not None:
            profile = request.editorial
            region = ", ".join(
                filter(None, (profile.location, profile.city, profile.state, profile.country))
            )
            editorial["XMP-dc:Coverage"] = f"Editorial: {region} ({profile.timezone})"
        if request.confirmed_captured_at is not None:
            editorial["XMP-exif:DateTimeOriginal"] = request.confirmed_captured_at.isoformat()
        writes = [
            MetadataOperation(selector=selector, values=(value,))
            for selector, value in editorial.items()
            if value is not None
        ]
        if request.keywords:
            if len(set(request.keywords)) != len(request.keywords):
                raise InspectionError(
                    ErrorCode.UNSUPPORTED_OPERATION, "Ключевые слова должны быть уникальными."
                )
            writes.append(MetadataOperation(selector="XMP-dc:Subject", values=request.keywords))
        for operation in writes:
            for value in operation.values:
                validate_value(value)

        removes: list[str] = []
        if request.remove_device_ids:
            if actual != "jpeg":
                raise InspectionError(
                    ErrorCode.UNSUPPORTED_OPERATION,
                    "Удаление идентификаторов устройства проверено для JPEG.",
                )
            removes.extend(_JPEG_IDS)
        if request.remove_gps:
            removes.extend(_XMP_GPS)
            if actual in {"mp4", "mov"}:
                removes.extend(_QT_GPS)
            else:
                removes.append("GPS:all")

        if request.mode is EditMode.CLEAN:
            if writes or not removes:
                raise InspectionError(
                    ErrorCode.UNSUPPORTED_OPERATION,
                    "Для очистки выберите GPS и/или идентификаторы устройства.",
                )
            operations = [
                MetadataOperation(selector=selector)
                for selector in removes
                if matching_tags(snapshot, selector)
            ]
        else:
            if removes or not writes:
                raise InspectionError(
                    ErrorCode.UNSUPPORTED_OPERATION, "Для редактирования выберите разрешённое поле."
                )
            operations = writes
        return MetadataEditPlan(request=request, operations=operations)
