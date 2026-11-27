"""Pillow-based header inspection and bounded frame decoding."""

from fractions import Fraction
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, TiffImagePlugin, UnidentifiedImageError
from PIL import __version__ as pillow_version
from pydantic import JsonValue

from ..config import Settings
from ..models import MediaKind
from .errors import ErrorCode, InspectionError
from .models import (
    FileInformation,
    InspectionDepth,
    InspectionResult,
    InspectionWarning,
    MetadataSnapshot,
    PhotoInspection,
)

_DEVICE_TAGS = ("Make", "Model", "LensMake", "LensModel", "BodySerialNumber", "LensSerialNumber")
_DATE_TAGS = ("DateTime", "DateTimeOriginal", "DateTimeDigitized", "OffsetTimeOriginal")
_TECHNICAL_TAGS = ("Orientation", "ExposureTime", "FNumber", "ISOSpeedRatings", "FocalLength")


def _tag_value(value: object) -> JsonValue:
    if isinstance(value, (str, int, float)) or value is None:
        return value
    if isinstance(value, tuple):
        return [_tag_value(item) for item in value]
    if hasattr(value, "numerator") and hasattr(value, "denominator"):
        return f"{value.numerator}/{value.denominator}"
    return None


def _read_exif(image: Image.Image) -> tuple[MetadataSnapshot, bool, int | None, str | None]:
    exif = image.getexif()
    if not exif:
        return MetadataSnapshot(), bool(image.info.get("exif")), None, None
    tags = {ExifTags.TAGS.get(key, str(key)): value for key, value in exif.items()}
    if ExifTags.IFD.Exif in exif:
        tags.update(
            {
                ExifTags.TAGS.get(key, str(key)): value
                for key, value in exif.get_ifd(ExifTags.IFD.Exif).items()
            }
        )
    gps = {
        ExifTags.GPSTAGS.get(key, str(key)): _tag_value(value)
        for key, value in exif.get_ifd(ExifTags.IFD.GPSInfo).items()
    }
    orientation = tags.get("Orientation")
    date = tags.get("DateTimeOriginal") or tags.get("DateTimeDigitized")
    return (
        MetadataSnapshot(
            technical={name: _tag_value(tags[name]) for name in _TECHNICAL_TAGS if name in tags},
            device={name: _tag_value(tags[name]) for name in _DEVICE_TAGS if name in tags},
            dates={name: _tag_value(tags[name]) for name in _DATE_TAGS if name in tags},
            gps=gps,
            provenance={
                name: _tag_value(tags[name]) for name in ("Software", "Artist") if name in tags
            },
        ),
        bool(image.info.get("exif"))
        or ExifTags.IFD.Exif in exif
        or ExifTags.IFD.GPSInfo in exif
        or (image.format == "TIFF" and "Orientation" in tags),
        orientation if type(orientation) is int and 1 <= orientation <= 8 else None,
        date if isinstance(date, str) else None,
    )


def _bit_depth(image: Image.Image, path: Path) -> int | None:
    if image.format == "PNG":
        with path.open("rb") as stream:
            stream.seek(24)
            value = stream.read(1)
        return value[0] if value else None
    if image.format == "WEBP":
        return 8
    if image.format == "JPEG":
        bits = getattr(image, "bits", None)
        return bits if isinstance(bits, int) else None
    tags: Any = getattr(image, "tag_v2", {})
    bits = tags.get(258)
    if isinstance(bits, tuple) and bits and len(set(bits)) == 1 and isinstance(bits[0], int):
        return bits[0]
    return bits if isinstance(bits, int) else None


def _check_dimensions(width: int, height: int, settings: Settings) -> None:
    if (
        max(width, height) > settings.max_image_dimension
        or width * height > settings.max_image_pixels
    ):
        raise InspectionError(
            ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Изображение превышает лимит разрешения."
        )


def inspect_photo(
    path: Path, file: FileInformation, depth: InspectionDepth, settings: Settings
) -> InspectionResult:
    expected = file.actual_format.upper()
    warnings: list[InspectionWarning] = []
    try:
        with Image.open(path, formats=[expected]) as verified:
            _check_dimensions(*verified.size, settings)
            verified.verify()
        with Image.open(path, formats=[expected]) as image:
            width, height = image.size
            if isinstance(image, TiffImagePlugin.TiffImageFile):
                width, height = image.tag_v2[256], image.tag_v2[257]
                if not isinstance(width, int) or not isinstance(height, int):
                    raise ValueError("Invalid TIFF dimensions")
            if width * height > settings.max_decoded_image_pixels:
                raise InspectionError(
                    ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Превышен лимит декодируемых пикселей."
                )
            metadata, has_exif, orientation, date = _read_exif(image)
            display_width, display_height = (
                (height, width) if orientation in {5, 6, 7, 8} else (width, height)
            )
            extra = getattr(image, "tag_v2", {})
            has_xmp = (
                any(
                    key in image.info
                    for key in ("xmp", "XML:com.adobe.xmp", "Raw profile type xmp")
                )
                or 700 in extra
            )
            frame_count = int(getattr(image, "n_frames", 1))
            if frame_count > settings.max_image_frames:
                raise InspectionError(
                    ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Слишком много кадров изображения."
                )
            decoded = frame_count if depth is InspectionDepth.DEEP else 1
            photo = PhotoInspection(
                width=width,
                height=height,
                display_width=display_width,
                display_height=display_height,
                aspect_ratio=str(Fraction(display_width, display_height)),
                color_mode=image.mode,
                bit_depth=_bit_depth(image, path),
                has_alpha="A" in image.getbands()
                or "a" in image.getbands()
                or "transparency" in image.info,
                exif_orientation=orientation,
                has_icc_profile=bool(image.info.get("icc_profile")) or 34675 in extra,
                has_exif=has_exif,
                has_xmp=has_xmp,
                creation_timestamp=date,
                is_animated=frame_count > 1 and file.actual_format != "tiff",
                frame_count=frame_count,
                decoded_frames=decoded,
            )
            total_pixels = 0
            for frame in range(decoded):
                image.seek(frame)
                _check_dimensions(*image.size, settings)
                total_pixels += image.width * image.height
                if total_pixels > settings.max_decoded_image_pixels:
                    raise InspectionError(
                        ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Превышен лимит декодируемых пикселей."
                    )
                try:
                    image.load()
                except (OSError, ValueError, SyntaxError, EOFError) as exc:
                    raise InspectionError(
                        ErrorCode.DECODE_ERROR, "Не удалось декодировать кадр изображения."
                    ) from exc
            if decoded < frame_count:
                warnings.append(
                    InspectionWarning(code="partial_decode", message="Прочитан только первый кадр.")
                )
    except (Image.DecompressionBombError, MemoryError) as exc:
        raise InspectionError(
            ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Превышены защитные лимиты декодера."
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError, TypeError) as exc:
        raise InspectionError(
            ErrorCode.INVALID_MEDIA, "Заголовок или структура изображения повреждены."
        ) from exc

    return InspectionResult(
        kind=MediaKind.PHOTO,
        depth=depth,
        file=file,
        photo=photo,
        metadata=metadata,
        warnings=warnings,
        tools={"pillow": pillow_version},
    )
