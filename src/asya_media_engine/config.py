"""Configuration for the local pipeline."""

from pathlib import Path
from typing import Literal

from pydantic import PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict

type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ASYA_", env_file=".env", extra="ignore")

    data_dir: Path = Path("data")
    max_input_bytes: PositiveInt = 500_000_000
    process_timeout_seconds: PositiveInt = 120
    log_level: LogLevel = "INFO"
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    exiftool: str = "exiftool"
