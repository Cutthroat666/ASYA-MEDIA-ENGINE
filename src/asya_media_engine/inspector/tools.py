"""Bounded, shell-free subprocess execution for local media tools."""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from typing import BinaryIO

from .errors import ErrorCode, InspectionError


@dataclass(frozen=True)
class ToolOutput:
    stdout: bytes
    stderr: bytes
    returncode: int


def run_tool(args: list[str], *, timeout: float, limit: int) -> ToolOutput:
    executable = shutil.which(args[0])
    if executable is None or (os.name == "nt" and Path(executable).suffix.lower() != ".exe"):
        raise InspectionError(
            ErrorCode.TOOL_UNAVAILABLE, "Исполняемый файл инструмента недоступен."
        )

    try:
        process = subprocess.Popen(
            [executable, *args[1:]],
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

    def drain(pipe: BinaryIO, buffer: bytearray) -> None:
        with pipe:
            while chunk := pipe.read(8192):
                if len(buffer) + len(chunk) > limit:
                    overflow.set()
                    if process.poll() is None:
                        process.kill()
                    break
                buffer.extend(chunk)

    assert process.stdout is not None and process.stderr is not None
    stdout, stderr = bytearray(), bytearray()
    readers = [
        Thread(target=drain, args=(process.stdout, stdout), daemon=True),
        Thread(target=drain, args=(process.stderr, stderr), daemon=True),
    ]
    for reader in readers:
        reader.start()
    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise InspectionError(
            ErrorCode.INSPECTION_TIMEOUT, "Инструмент превысил время анализа."
        ) from exc
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        for reader in readers:
            reader.join()
    if overflow.is_set():
        raise InspectionError(
            ErrorCode.RESOURCE_LIMIT_EXCEEDED, "Инструмент превысил лимит вывода."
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
