"""Local path validation, content signatures and a stable inspection snapshot."""

import ctypes
import hashlib
import os
import stat
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory, gettempdir

from ..config import Settings
from .errors import ErrorCode, InspectionError
from .models import FileInformation

PHOTO_SUFFIXES = {
    "jpeg": {".jpg", ".jpeg", ".jpe"},
    "png": {".png"},
    "webp": {".webp"},
    "tiff": {".tif", ".tiff"},
}
VIDEO_SUFFIXES = {"mp4": {".mp4", ".m4v"}, "mov": {".mov"}, "webm": {".webm"}, "mkv": {".mkv"}}
SUFFIXES = PHOTO_SUFFIXES | VIDEO_SUFFIXES


def local_path(path: Path) -> Path:
    text = str(path)
    windows_path = PureWindowsPath(text)
    if (
        ".." in path.parts
        or text.startswith(("//", "\\\\"))
        or (":" in text if os.name != "nt" else ":" in text[len(windows_path.drive) :])
        or (os.name == "nt" and (windows_path.is_reserved() or (path.drive and not path.root)))
    ):
        raise InspectionError(ErrorCode.UNSAFE_MEDIA, "Нужен обычный локальный путь без ссылок.")
    absolute = path.absolute()
    if sys.platform == "win32":
        drive_type = ctypes.windll.kernel32.GetDriveTypeW
        drive_type.argtypes = [ctypes.c_wchar_p]
        drive_type.restype = ctypes.c_uint
        if drive_type(str(absolute.anchor)) != 3:  # DRIVE_FIXED
            raise InspectionError(
                ErrorCode.UNSAFE_MEDIA, "Путь должен находиться на локальном диске."
            )
    return absolute


def path_stat(path: Path) -> os.stat_result:
    for component in [*reversed(path.parents), path]:
        info = component.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise InspectionError(
                ErrorCode.UNSAFE_MEDIA, "Символические ссылки и reparse points запрещены."
            )
    return info


def _open_source(path: Path) -> int:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    if sys.platform == "win32":
        return os.open(path, flags)
    flags |= os.O_NOFOLLOW | os.O_NONBLOCK
    # Open each directory by descriptor so a checked component cannot redirect the read.
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(path.anchor, directory_flags)
    try:
        for part in path.parts[1:-1]:
            next_descriptor = os.open(part, directory_flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        return os.open(path.name, flags, dir_fd=descriptor)
    finally:
        os.close(descriptor)


def _vint(header: bytes, offset: int, *, strip: bool) -> tuple[int, int]:
    first = header[offset]
    width = 9 - first.bit_length()
    if not 1 <= width <= 8 or offset + width > len(header):
        raise ValueError("Invalid EBML integer")
    value = int.from_bytes(header[offset : offset + width], "big")
    if strip:
        value ^= 1 << (7 * width)
    return value, offset + width


def _ebml_format(header: bytes) -> str:
    try:
        size, offset = _vint(header, 4, strip=True)
        end = offset + size
        if end > len(header):
            raise ValueError("Invalid EBML header length")
        while offset < end:
            element, offset = _vint(header, offset, strip=False)
            length, offset = _vint(header, offset, strip=True)
            end_element = offset + length
            if end_element > end:
                raise ValueError("Invalid EBML element length")
            if element == 0x4282:
                match header[offset:end_element]:
                    case b"webm":
                        return "webm"
                    case b"matroska":
                        return "mkv"
                    case _:
                        raise InspectionError(
                            ErrorCode.UNSUPPORTED_FORMAT, "Тип EBML не поддерживается."
                        )
            offset = end_element
    except (ValueError, IndexError) as exc:
        raise InspectionError(ErrorCode.INVALID_MEDIA, "Повреждён заголовок EBML.") from exc
    raise InspectionError(ErrorCode.INVALID_MEDIA, "В заголовке EBML отсутствует DocType.")


def _detect_format(header: bytes, suffix: str) -> str:
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "webp"
    if header.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if header.startswith(b"\x1a\x45\xdf\xa3"):
        return _ebml_format(header)
    if header[4:8] == b"ftyp" and len(header) >= 16:
        brand = header[8:12]
        if brand == b"qt  ":
            return "mov"
        if brand in {b"mp41", b"mp42", b"avc1", b"dash", b"M4V ", b"MSNV"} or (
            brand == b"isom"
            or brand in {b"iso2", b"iso3", b"iso4", b"iso5", b"iso6", b"iso7", b"iso8", b"iso9"}
        ):
            return "mp4"
        raise InspectionError(
            ErrorCode.UNSUPPORTED_FORMAT, "Марка контейнера ISO BMFF не поддерживается."
        )
    if header[4:8] in {b"moov", b"mdat", b"wide", b"free", b"skip"}:
        return "mov"
    if any(suffix in aliases for aliases in SUFFIXES.values()):
        raise InspectionError(
            ErrorCode.INVALID_MEDIA, "Сигнатура файла отсутствует или не распознана."
        )
    raise InspectionError(ErrorCode.UNSUPPORTED_FORMAT, "Формат файла не поддерживается.")


def _check_size(size: int, settings: Settings) -> None:
    if size == 0:
        raise InspectionError(ErrorCode.EMPTY_FILE, "Файл пуст.")
    if size > settings.max_input_bytes:
        raise InspectionError(ErrorCode.FILE_TOO_LARGE, "Файл превышает установленный лимит.")


@contextmanager
def input_snapshot(source: Path, settings: Settings) -> Iterator[tuple[Path, FileInformation]]:
    path = local_path(source)
    if settings.inspection_root is not None:
        root = local_path(settings.inspection_root)
        if not path.is_relative_to(root):
            raise InspectionError(ErrorCode.UNSAFE_MEDIA, "Файл вне разрешённого каталога.")

    with ExitStack() as cleanup:
        try:
            original = path_stat(path)
            if not stat.S_ISREG(original.st_mode):
                raise InspectionError(
                    ErrorCode.UNSAFE_MEDIA, "Источник должен быть обычным файлом."
                )
            _check_size(original.st_size, settings)
            with os.fdopen(_open_source(path), "rb") as stream:
                live = os.fstat(stream.fileno())
                if not stat.S_ISREG(live.st_mode) or not os.path.samestat(original, live):
                    raise InspectionError(ErrorCode.UNSAFE_MEDIA, "Файл изменился при открытии.")
                _check_size(live.st_size, settings)
                extension = path.suffix.lower()
                header = stream.read(65_536)
                _check_size(len(header), settings)
                actual = _detect_format(header, extension)
                if extension not in SUFFIXES[actual]:
                    code = (
                        ErrorCode.INVALID_MEDIA
                        if any(extension in aliases for aliases in SUFFIXES.values())
                        else ErrorCode.UNSUPPORTED_FORMAT
                    )
                    raise InspectionError(code, "Расширение не соответствует содержимому файла.")

                temp_root = local_path(Path(gettempdir()))
                try:
                    path_stat(temp_root)
                    directory = cleanup.enter_context(
                        TemporaryDirectory(prefix="asya-inspect-", dir=temp_root)
                    )
                except OSError as exc:
                    raise InspectionError(
                        ErrorCode.FILE_ACCESS_DENIED, "Временный каталог недоступен."
                    ) from exc
                snapshot = Path(directory) / "input.media"
                digest = hashlib.sha256()
                size = 0
                with snapshot.open("xb") as copy:
                    chunk = header
                    while chunk:
                        size += len(chunk)
                        _check_size(size, settings)
                        digest.update(chunk)
                        copy.write(chunk)
                        chunk = stream.read(1_048_576)
                end = os.fstat(stream.fileno())
                if (
                    size != live.st_size
                    or live.st_mtime_ns != end.st_mtime_ns
                    or size != end.st_size
                ):
                    raise InspectionError(ErrorCode.UNSAFE_MEDIA, "Файл изменился во время чтения.")
        except FileNotFoundError as exc:
            raise InspectionError(ErrorCode.FILE_NOT_FOUND, "Файл не найден.") from exc
        except OSError as exc:
            raise InspectionError(
                ErrorCode.FILE_ACCESS_DENIED, "Не удалось прочитать файл или создать копию."
            ) from exc

        yield (
            snapshot,
            FileInformation(
                filename=path.name,
                extension=extension,
                actual_format=actual,
                size_bytes=size,
                sha256=digest.hexdigest(),
            ),
        )
