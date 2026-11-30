"""Read-only classification, normalization and metadata comparison."""

import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from pydantic import JsonValue

from ..inspector.models import InspectionWarning
from .models import (
    Category,
    ChangeKind,
    DiffEntry,
    MetadataDiff,
    MetadataGroup,
    MetadataTag,
    ProvenanceStatus,
)

_DATE_NAMES = {
    "createdate",
    "creationdate",
    "creationtime",
    "modifydate",
    "datetimeoriginal",
    "datetime",
    "datetimedigitized",
    "mediatime",
    "mediacreatedate",
    "mediamodifydate",
    "trackcreatedate",
    "trackmodifydate",
    "offsettime",
    "offsettimeoriginal",
    "offsettimedigitized",
    "gpsdatetime",
}
_DEVICE_NAMES = {
    "make",
    "model",
    "cameramodelname",
    "device",
    "manufacturer",
    "lens",
    "lensmodel",
    "lensmake",
    "orientation",
    "lensid",
    "cameratype",
    "cameramake",
}
_PROVENANCE_NAMES = {
    "source",
    "digitalsourcetype",
    "provenance",
    "contentcredentials",
    "aigenerated",
    "synthetic",
    "digitalcreation",
    "c2pa",
    "originaldocumentid",
}
_VOLATILE = {
    "FileModifyDate",
    "FileAccessDate",
    "FileInodeChangeDate",
    "FileSize",
    "Directory",
    "FileName",
    "FilePermissions",
    "ExifToolVersion",
    "Warning",
    "Error",
}
_SIGNED_MARKERS = (
    b"c2pa",
    b"caBX",
    b"jumb",
    bytes.fromhex("d8fec3d61b0e483c92975828877ec481"),
)


def classify(group: str, name: str) -> Category:
    key = name.lower().replace("_", "").rsplit(".", 1)[-1]
    if key in _PROVENANCE_NAMES or "c2pa" in key or "jumbf" in group.lower():
        return Category.PROVENANCE
    if "copyright" in key or key in {"rights", "usageterms", "webstatement", "license"}:
        return Category.COPYRIGHT
    if key in _DATE_NAMES:
        return Category.DATES
    if key.startswith("gps") or key in {
        "latitude",
        "longitude",
        "altitude",
        "location",
        "city",
        "region",
        "state",
        "country",
        "countrycode",
        "locationname",
        "iso6709",
        "sublocation",
        "provincestate",
    }:
        return Category.GEOGRAPHIC
    if any(word in key for word in ("serial", "ownername", "email", "telephone", "address")):
        return Category.PERSONAL
    if key in {"artist", "author", "creator", "byline"}:
        return Category.AUTHOR
    if key in {"title", "description", "subject", "keywords", "identifier", "coverage", "comment"}:
        return Category.EDITORIAL
    if key in {"software", "encoder", "creatortool", "writingapp", "muxingapp"}:
        return Category.SOFTWARE
    if key in _DEVICE_NAMES or group.startswith("MakerNotes"):
        return Category.DEVICE
    if group.split(":", 1)[0] in {"File", "ICC_Profile", "JFIF"} or key in {
        "imagewidth",
        "imageheight",
        "bitdepth",
        "colorspace",
        "duration",
        "mimetype",
        "videoframerate",
        "audiobitspersample",
        "compression",
        "xresolution",
        "yresolution",
    }:
        return Category.TECHNICAL
    return Category.UNKNOWN


def _iso_date(value: str, offset: str = "") -> str | None:
    text = re.sub(r"^(\d{4}):(\d\d):(\d\d)", r"\1-\2-\3", value.strip())
    try:
        result = datetime.fromisoformat(text)
        if result.tzinfo is None and offset:
            result = datetime.fromisoformat(text + offset)
        return result.isoformat() if result.tzinfo is not None else None
    except ValueError:
        return None


def make_tags(raw: dict[str, JsonValue], *, source: str = "exiftool") -> list[MetadataTag]:
    tags = []
    for key, value in raw.items():
        group, separator, name = key.rpartition(":")
        if not separator or name in _VOLATILE or group == "System":
            continue
        category = classify(group, name)
        normalized: JsonValue = None
        if category is Category.DATES and isinstance(value, str):
            offset_name = {
                "DateTimeOriginal": "OffsetTimeOriginal",
                "CreateDate": "OffsetTimeDigitized",
                "ModifyDate": "OffsetTime",
            }.get(name)
            offset = raw.get(f"{group}:{offset_name}")
            normalized = _iso_date(value, offset if isinstance(offset, str) else "")
        if category is Category.GEOGRAPHIC:
            if name in {"GPSLatitude", "GPSLongitude", "GPSAltitude"} and isinstance(
                value, (int, float)
            ):
                ref = raw.get(f"{group}:{name}Ref")
                normalized = -abs(value) if ref in ("S", "W", 1) else value
            if name == "GPSCoordinates" and isinstance(value, str):
                coordinates = value.split()
                try:
                    if len(coordinates) in {2, 3}:
                        normalized = [float(part) for part in coordinates]
                except ValueError:
                    pass
        tags.append(
            MetadataTag(
                group=MetadataGroup(source=source, name=group),
                name=name,
                category=category,
                value=value,
                normalized=normalized,
            )
        )
    return tags


def conflict_warnings(tags: list[MetadataTag]) -> list[InspectionWarning]:
    instants: defaultdict[str, set[str]] = defaultdict(set)
    for tag in tags:
        if tag.category is Category.DATES and isinstance(tag.normalized, str):
            instant = datetime.fromisoformat(tag.normalized).astimezone(UTC)
            instants[tag.name.lower()].add(instant.isoformat())
    warnings = []
    if any(len(values) > 1 for values in instants.values()):
        warnings.append(
            InspectionWarning(
                code="conflicting_dates",
                message="Несколько источников указали разные даты одного типа.",
            )
        )
    positions: defaultdict[str, set[tuple[float, ...]]] = defaultdict(set)
    for tag in tags:
        if tag.category is not Category.GEOGRAPHIC:
            continue
        if isinstance(tag.normalized, (int, float)):
            positions[tag.name.lower()].add((round(float(tag.normalized), 6),))
        if tag.name == "GPSCoordinates" and isinstance(tag.normalized, list):
            numbers = tuple(
                round(float(value), 6)
                for value in tag.normalized
                if isinstance(value, (int, float))
            )
            positions[tag.name.lower()].add(numbers[:2])
    if any(len(values) > 1 for values in positions.values()):
        warnings.append(
            InspectionWarning(
                code="conflicting_coordinates",
                message="Несколько источников указали разные координаты.",
            )
        )
    return warnings


def provenance_status(path: Path, tags: list[MetadataTag]) -> ProvenanceStatus:
    if any("jumbf" in tag.group.name.lower() or "c2pa" in tag.name.lower() for tag in tags):
        return ProvenanceStatus.SIGNED_OR_EMBEDDED
    tail = b""
    overlap = max(map(len, _SIGNED_MARKERS)) - 1
    with path.open("rb") as stream:
        while chunk := stream.read(1_048_576):
            block = tail + chunk
            if any(marker in block.lower() for marker in (b"c2pa", b"jumb")) or any(
                marker in block for marker in _SIGNED_MARKERS[1::2]
            ):
                return ProvenanceStatus.SIGNED_OR_EMBEDDED
            tail = block[-overlap:]
    if any(tag.category is Category.PROVENANCE for tag in tags):
        return ProvenanceStatus.DECLARED
    return ProvenanceStatus.NOT_DETECTED


def _key(tag: MetadataTag) -> tuple[str, str, str]:
    return tag.group.source, tag.group.name, tag.name


def compare_tags(before: list[MetadataTag], after: list[MetadataTag]) -> MetadataDiff:
    previous = {_key(tag): tag for tag in before}
    current = {_key(tag): tag for tag in after}
    entries = []
    for key in sorted(previous.keys() | current.keys()):
        old = previous.get(key)
        new = current.get(key)
        if old is None and new is not None:
            change = ChangeKind.ADDED
            reference = new
        elif old is not None:
            change = (
                ChangeKind.REMOVED
                if new is None
                else ChangeKind.UNCHANGED
                if old.value == new.value
                else ChangeKind.MODIFIED
            )
            reference = old
        else:
            continue
        entries.append(
            DiffEntry(
                group=reference.group,
                name=reference.name,
                category=reference.category,
                previous=old.value if old is not None else None,
                new=new.value if new is not None else None,
                operation=change,
            )
        )
    return MetadataDiff(entries=entries)
