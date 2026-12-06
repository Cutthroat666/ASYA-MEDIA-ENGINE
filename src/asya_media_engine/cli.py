"""Command-line entry points for local inspection."""

import argparse
import io
import json
import os
import platform
import sys
from pathlib import Path
from tempfile import gettempdir

from PIL import __version__ as pillow_version
from PIL import features
from pydantic import ValidationError

from .config import Settings
from .inspector.errors import ErrorCode, InspectionError
from .inspector.input import local_path, path_stat
from .inspector.models import InspectionDepth, InspectionResult
from .inspector.service import LocalMediaInspector
from .inspector.tools import tool_version
from .metadata.adapter import ExifToolAdapter
from .metadata.cli import register, run_metadata


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asya-media")
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="Проверить фото или видео")
    inspect.add_argument("source", type=Path)
    inspect.add_argument("--deep", action="store_true", help="Декодировать все кадры")
    inspect.add_argument("--json", action="store_true", help="Вывести JSON")
    inspect.add_argument("--output", type=Path, help="Сохранить JSON в новый файл")
    commands.add_parser("doctor", help="Проверить локальное окружение")
    register(commands.add_parser("metadata", help="Читать и редактировать метаданные"))
    return parser


def _text(result: InspectionResult) -> str:
    lines = [
        f"Файл: {json.dumps(result.file.filename, ensure_ascii=False)}",
        f"Формат: {result.file.actual_format} · {result.file.size_bytes} байт",
        f"SHA-256: {result.file.sha256}",
        f"Глубина: {result.depth.value}",
    ]
    if result.photo is not None:
        photo = result.photo
        lines += [
            f"Изображение: {photo.width} × {photo.height} · {photo.color_mode}",
            f"Размер отображения: {photo.display_width} × {photo.display_height}",
            f"Прочитано кадров: {photo.decoded_frames}/{photo.frame_count}",
        ]
    if result.video is not None:
        video = result.video
        duration = video.duration_seconds if video.duration_seconds is not None else "нет данных"
        lines += [
            f"Контейнер: {video.container} · потоков {video.stream_count}",
            f"Длительность (с): {duration}",
        ]
        for track in video.video_streams:
            lines.append(
                f"Видео #{track.index}: {track.codec or 'неизвестно'} · "
                f"{track.width} × {track.height} · FPS {track.average_frame_rate or 'нет данных'}"
            )
            if track.counted_frames is not None:
                lines.append(f"Подсчитано кадров: {track.counted_frames}")
        lines.append(f"Аудиодорожек: {video.audio_stream_count}")
        for audio in video.audio_streams:
            lines.append(f"Аудио #{audio.index}: {audio.codec or 'неизвестно'}")
    lines.extend(f"Замечание [{warning.code}]: {warning.message}" for warning in result.warnings)
    return "\n".join(lines)


def _write_report(destination: Path, rendered: str) -> None:
    destination = local_path(destination)
    try:
        path_stat(destination.parent)
        with destination.open("x", encoding="utf-8", newline="\n") as output:
            output.write(rendered + "\n")
    except FileExistsError as exc:
        raise InspectionError(ErrorCode.OUTPUT_ERROR, "Файл отчёта уже существует.") from exc
    except OSError as exc:
        raise InspectionError(ErrorCode.OUTPUT_ERROR, "Не удалось записать отчёт.") from exc


def _directory_status(path: Path, *, write: bool, allow_missing: bool = False) -> bool:
    candidate = local_path(path)
    if allow_missing:
        while not candidate.exists() and candidate != candidate.parent:
            candidate = candidate.parent
    path_stat(candidate)
    return candidate.is_dir() and os.access(candidate, os.W_OK if write else os.R_OK)


def _doctor(settings: Settings) -> int:
    checks = {"python": sys.version_info[:2] == (3, 12)}
    print(f"Python: {platform.python_version()}")
    print(f"Pillow: {pillow_version}")
    for feature in ("jpg", "zlib", "webp", "libtiff"):
        checks[f"Pillow {feature}"] = bool(features.check(feature))
    print("Конфигурация: OK")
    for label, path, write, allow_missing in [
        ("Временный каталог", Path(gettempdir()), True, False),
        ("Каталог данных", settings.data_dir, True, True),
        ("Каталог входа", settings.inspection_root or Path.cwd(), False, False),
    ]:
        try:
            checks[label] = _directory_status(path, write=write, allow_missing=allow_missing)
        except (InspectionError, OSError):
            checks[label] = False
    for label, executable in (("FFmpeg", settings.ffmpeg), ("FFprobe", settings.ffprobe)):
        try:
            version = tool_version(
                executable,
                timeout=min(10, settings.process_timeout_seconds),
                limit=settings.tool_output_bytes,
                expected=label.lower(),
            )
            print(f"{label}: {version}")
            checks[label] = True
        except InspectionError as exc:
            print(f"{label}: [{exc.code}] {exc}")
            checks[label] = False
    try:
        print(f"ExifTool (для metadata): {ExifToolAdapter(settings).version()}")
    except InspectionError as exc:
        print(f"ExifTool (для metadata): [{exc.code}] {exc}")
    for label, success in checks.items():
        print(f"{label}: {'OK' if success else 'проверка не пройдена'}")
    return 0 if all(checks.values()) else 3


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    args = _parser().parse_args(argv)
    try:
        try:
            settings = Settings()
        except ValidationError as exc:
            raise InspectionError(
                ErrorCode.INVALID_CONFIGURATION, "Проверьте настройки ASYA_* и .env."
            ) from exc
        if args.command == "doctor":
            return _doctor(settings)
        if args.command == "metadata":
            return run_metadata(args, settings)
        depth = InspectionDepth.DEEP if args.deep else InspectionDepth.FAST
        result = LocalMediaInspector(settings).inspect(args.source, depth=depth)
        rendered = result.model_dump_json(indent=2)
        if args.output is not None:
            _write_report(args.output, rendered)
        if args.json or args.output is None:
            print(rendered if args.json else _text(result))
    except InspectionError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return 3 if exc.code in {ErrorCode.TOOL_UNAVAILABLE, ErrorCode.INVALID_CONFIGURATION} else 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
