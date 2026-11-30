"""Bounded, shell-free subprocess execution for local media tools."""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from typing import BinaryIO

from .errors import ErrorCode, InspectionError


@dataclass(frozen=True)
class ToolOutput:
    stdout: bytes
    stderr: bytes
    returncode: int


def run_tool(args: list[str], *, timeout: float, limit: int, cwd: Path | None = None) -> ToolOutput:
    executable = shutil.which(args[0])
    if executable is None or (os.name == "nt" and Path(executable).suffix.lower() != ".exe"):
        raise InspectionError(
            ErrorCode.TOOL_UNAVAILABLE, "Исполняемый файл инструмента недоступен."
        )

    deadline = monotonic() + timeout
    try:
        process = subprocess.Popen(
            [str(Path(executable).absolute()), *args[1:]],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            bufsize=0,
            env={key: value for key, value in os.environ.items() if key.upper() != "FFREPORT"},
        )
    except OSError as exc:
        raise InspectionError(
            ErrorCode.TOOL_UNAVAILABLE, "Инструмент не удалось запустить."
        ) from exc

    overflow = Event()
    read_failed = Event()

    def drain(pipe: BinaryIO, buffer: bytearray) -> None:
        try:
            with pipe:
                while chunk := pipe.read(8192):
                    if len(buffer) + len(chunk) > limit:
                        overflow.set()
                        if process.poll() is None:
                            process.kill()
                        break
                    buffer.extend(chunk)
        except OSError:
            if not overflow.is_set():
                read_failed.set()

    assert process.stdout is not None and process.stderr is not None
    stdout, stderr = bytearray(), bytearray()
    readers = [
        Thread(target=drain, args=(process.stdout, stdout), daemon=True),
        Thread(target=drain, args=(process.stderr, stderr), daemon=True),
    ]
    for reader in readers:
        reader.start()
    try:
        returncode = process.wait(timeout=max(0.0, deadline - monotonic()))
    except subprocess.TimeoutExpired as exc:
        raise InspectionError(
            ErrorCode.INSPECTION_TIMEOUT, "Инструмент превысил время анализа."
        ) from exc
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        for reader in readers:
            reader.join(timeout=max(0.0, deadline - monotonic()))
    if overflow.is_set():
        raise InspectionError(
            ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Инструмент превысил лимит вывода."
        )
    if any(reader.is_alive() for reader in readers):
        raise InspectionError(
            ErrorCode.INSPECTION_TIMEOUT, "Чтение вывода инструмента не завершилось."
        )
    if read_failed.is_set():
        raise InspectionError(
            ErrorCode.INVALID_TOOL_OUTPUT, "Не удалось прочитать вывод инструмента."
        )
    return ToolOutput(bytes(stdout), bytes(stderr), returncode)


def tool_version(executable: str, *, timeout: float, limit: int, expected: str) -> str:
    result = run_tool([executable, "-version"], timeout=timeout, limit=limit)
    first = result.stdout.decode("utf-8", errors="replace").splitlines()
    if result.returncode or not first or not first[0].startswith(f"{expected} version "):
        raise InspectionError(
            ErrorCode.TOOL_UNAVAILABLE, "Версию инструмента определить не удалось."
        )
    return first[0]
