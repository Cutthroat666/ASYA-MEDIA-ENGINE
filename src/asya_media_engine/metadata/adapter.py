"""An ExifTool adapter with bounded UTF-8 JSON and fixed command construction."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import JsonValue, TypeAdapter, ValidationError

from ..config import Settings
from ..inspector.errors import ErrorCode, InspectionError
from ..inspector.tools import ToolOutput, run_tool
from .models import MetadataOperation
from .policy import DELETE_SELECTORS, WRITE_SELECTORS, validate_value

_JSON = TypeAdapter(list[dict[str, JsonValue]])


class ExifToolAdapter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _run(self, arguments: list[str], cwd: Path | None = None) -> ToolOutput:
        return run_tool(
            [self.settings.exiftool, "-config", "", *arguments],
            timeout=self.settings.metadata_timeout_seconds,
            limit=self.settings.tool_output_bytes,
            cwd=cwd,
        )

    def version(self) -> str:
        result = self._run(["-ver"])
        version = result.stdout.decode("ascii", errors="replace").strip()
        if result.returncode or not re.fullmatch(r"\d+\.\d+(?:_\d+)?", version):
            raise InspectionError(
                ErrorCode.TOOL_UNAVAILABLE, "Не удалось определить версию ExifTool."
            )
        return version

    @staticmethod
    def parse_json(output: bytes) -> dict[str, JsonValue]:
        try:
            # Treat a duplicate key as an adapter error rather than silently losing metadata.
            def unique(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
                result: dict[str, JsonValue] = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("Duplicate ExifTool JSON key")
                    result[key] = value
                return result

            entries = _JSON.validate_python(json.loads(output, object_pairs_hook=unique))
            if len(entries) != 1:
                raise ValueError("Expected a single ExifTool report")
            return entries[0]
        except (ValueError, RecursionError, ValidationError) as exc:
            raise InspectionError(
                ErrorCode.INVALID_TOOL_OUTPUT, "ExifTool вернул некорректный JSON."
            ) from exc

    def read(self, snapshot: Path) -> tuple[dict[str, JsonValue], bool]:
        result = self._run(
            [
                "-j",
                "-G0:1:4",
                "-a",
                "-s",
                "-n",
                "-struct",
                "-x",
                "System:all",
                f"./{snapshot.name}",
            ],
            snapshot.parent,
        )
        if result.returncode:
            raise InspectionError(ErrorCode.INVALID_MEDIA, "ExifTool не смог прочитать метаданные.")
        tags = self.parse_json(result.stdout)
        if any(key.rsplit(":", 1)[-1] == "Error" and key.startswith("ExifTool:") for key in tags):
            raise InspectionError(ErrorCode.INVALID_MEDIA, "ExifTool обнаружил ошибку метаданных.")
        warning = bool(result.stderr.strip()) or any(
            key.startswith("ExifTool:") and key.endswith(":Warning") for key in tags
        )
        return tags, warning

    def write(self, working_copy: Path, operations: list[MetadataOperation]) -> None:
        if not operations:
            return
        arguments = ["-charset", "UTF8", "-overwrite_original"]
        for operation in operations:
            selector = operation.selector
            if not operation.values and selector in DELETE_SELECTORS:
                arguments.append(f"-{selector}=")
            elif operation.values and selector in WRITE_SELECTORS:
                for value in operation.values:
                    validate_value(value)
                    arguments.append(f"-{selector}={value}")
            else:
                raise InspectionError(
                    ErrorCode.UNSUPPORTED_OPERATION, "Тег отсутствует в разрешённом списке."
                )
        validate_value(working_copy.name)
        arguments.append(f"./{working_copy.name}")
        with TemporaryDirectory(dir=working_copy.parent, prefix="args-") as directory:
            # Only controlled ASCII filenames go through Windows argv.
            name = Path(directory).name + "/write.args"
            (working_copy.parent / name).write_text("\n".join(arguments) + "\n", encoding="utf-8")
            result = self._run(["-@", name], working_copy.parent)
        if result.returncode or result.stderr.strip():
            raise InspectionError(
                ErrorCode.METADATA_WRITE_FAILED, "ExifTool не подтвердил безопасную запись."
            )
