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
    inspection_root: Path | None = None
    deep_timeout_seconds: PositiveInt = 300
    tool_output_bytes: PositiveInt = 4_194_304
    tool_max_alloc_bytes: PositiveInt = 134_217_728
    max_image_dimension: PositiveInt = 16_384
    max_image_pixels: PositiveInt = 40_000_000
    max_image_frames: PositiveInt = 256
    max_decoded_image_pixels: PositiveInt = 120_000_000
    max_video_pixels: PositiveInt = 40_000_000
    max_media_streams: PositiveInt = 32
    metadata_timeout_seconds: PositiveInt = 60
