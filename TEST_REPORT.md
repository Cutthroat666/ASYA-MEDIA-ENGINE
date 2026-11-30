# Проверки Phase 0

## Среда

Codex Cloud, Linux x86_64, CPython 3.12.14, Git 2.56.1, GitHub CLI 2.46.0, uv 0.13.9. FFmpeg и FFprobe 7.1.5, Docker CLI 29.9.2, Node 24.22.3. ExifTool отсутствовал. Для Foundation указанные внешние медиаинструменты и Docker не требуются.

| Проверка | Результат |
|---|---|
| `uv sync --locked` | Установка по lock-файлу успешна |
| `uv run --locked ruff check` и `ruff format --check` | Замечаний нет |
| `uv run --locked mypy` | 6 проверенных файлов, ошибок нет |
| `uv run --locked pytest` | 7 тестов прошли. Настройки, режим, количество вариантов, IANA/DST, проверка формы хеша и JSON-журнал |
| `uv build` | Собраны wheel и sdist |
| `uv venv`, `uv pip install` и проверка импортов | Wheel установлен в отдельную среду, импорты и базовые значения подтверждены |
| `git diff --check`, `git check-ignore` | Проверены пробелы и правила исключения локальных данных |

Первичная сборка до создания Python-пакета остановилась на обнаружении пакета. После создания структуры тесты на ещё отсутствующие модули остановились на импорте. Первичная проверка типов отметила приватный аргумент тестового вызова Pydantic. Изоляция рабочим каталогом устранила зависимость тестов от локального `.env`.

Windows предусмотрен в матрице GitHub Actions. Локальный запуск Windows, интеграция Telegram и обработка медиа в этом отчёте не проверялись.

## Phase 1 — локальная проверка

Codex Cloud Linux x86_64, Python 3.12.14, Pillow 12.3.0, FFmpeg и FFprobe 7.1.5.
`uv sync --locked`, Ruff, Mypy, Pytest и сборка wheel/sdist прошли. Pytest выполнил
40 тестов, включая семь Foundation. Интеграционные тесты генерируют медиа через Pillow
и FFmpeg, вызывают реальные декодеры и проверяют хеши оригиналов до и после инспекции.
CLI вручную проверен через `doctor`, `inspect --deep --json` для тестового H.264 MP4
и `inspect --json` для RGBA PNG. Матрица CI выполняет эти проверки на Ubuntu и Windows.

### Реальный JSON для синтетического PNG

```json
{
  "schema_version": 1,
  "kind": "photo",
  "depth": "fast",
  "file": {
    "filename": "synthetic.png",
    "extension": ".png",
    "actual_format": "png",
    "size_bytes": 80,
    "sha256": "168f86be7f8027a9f865742c149c20906267e5b93c2c953c4979aeec25d87fd8"
  },
  "photo": {
    "width": 32,
    "height": 16,
    "display_width": 32,
    "display_height": 16,
    "aspect_ratio": "2",
    "color_mode": "RGBA",
    "bit_depth": 8,
    "has_alpha": true,
    "exif_orientation": null,
    "has_icc_profile": false,
    "has_exif": false,
    "has_xmp": false,
    "creation_timestamp": null,
    "is_animated": false,
    "frame_count": 1,
    "decoded_frames": 1
  },
  "video": null,
  "metadata": {
    "format_tags": {},
    "stream_tags": {},
    "technical": {},
    "device": {},
    "dates": {},
    "gps": {},
    "provenance": {}
  },
  "warnings": [],
  "tools": {
    "pillow": "12.3.0"
  }
}
```

Первый CI на Windows выявил, что Mypy не сужал платформу по проверке `os.name`
и пытался анализировать POSIX-флаги. Ошибку воспроизвели через `mypy --platform win32`
и исправили явной проверкой `sys.platform`. Проверки и тесты для обеих платформ
сохранены.

## Phase 2

До изменений прошли 40 тестов Foundation и Media Inspector. Локальное окружение:
Python 3.12.14, Pillow 12.3.0, FFmpeg и FFprobe 7.1.5, ExifTool 13.64.
В проверку вошли Ruff, Mypy, Pytest, сборка, `doctor` и локальные CLI-сценарии.
Тестовые файлы сгенерированы Pillow и FFmpeg. ExifTool применяется к синтетическим
образцам, в тестах отказа дополнительно моделируются тайм-аут и конфликт пути.

Для JPEG проверены SHA-256 исходника, декодированных пикселей и ICC, ориентация,
сохранение авторских прав и происхождения. Для MP4 и MOV проверены SHA-256 исходных
файлов, закодированных видео и аудио, extradata кодеков и технические параметры.
Также проверены неподдерживаемая запись, отказ при признаке C2PA, очистка временных
копий и запрет публикации при провале readback.

### Сокращённый отчёт CLI, синтетический JPEG

```json
{
  "format": "jpeg",
  "exiftool_version": "13.64",
  "provenance": "declared",
  "tag_counts": {
    "technical": 13,
    "unknown": 3,
    "copyright": 1,
    "provenance": 1
  },
  "warnings": []
}
```

### Фрагмент фактического metadata diff

```json
[
  {
    "group": {
      "source": "exiftool",
      "name": "XMP:XMP-dc"
    },
    "name": "Creator",
    "category": "author",
    "previous": null,
    "new": [
      "Asya Lanskaya"
    ],
    "operation": "added",
    "verification": "observed"
  },
  {
    "group": {
      "source": "exiftool",
      "name": "XMP:XMP-dc"
    },
    "name": "Description",
    "category": "editorial",
    "previous": null,
    "new": "Synthetic portrait",
    "operation": "added",
    "verification": "observed"
  }
]
```

Первый CI выявил два отличия сборок FFmpeg. Под Windows FFmpeg 9.1 использует новый формат
`streamhash` с заголовком и размером пакетов. Добавлена поддержка обеих версий формата
с тестами разбора и сохранением проверки SHA-256 каждого потока. Ubuntu FFprobe 8.0.1
отклонил Opus-заголовок первого тестового WebM. Для сценария чтения WebM используется
синтетический VP9/Vorbis с проверкой аудиодорожки. Отказ при ошибке заголовка сохранён.
