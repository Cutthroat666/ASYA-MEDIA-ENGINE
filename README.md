# ASYA MEDIA ENGINE

Проект обработки собственных фотографий и видео для вымышленного AI-аватара Asya Lanskaya. Media Inspector анализирует локальные фото и видео и выдаёт технический отчёт. Обработка, Telegram и Mini App запланированы на следующие фазы.

## Локальная проверка

Установите Git и Python 3.12. Команды выполняйте из корня репозитория. `uv` создаст отдельное окружение `.venv` и установит версии из `uv.lock`. При наличии `uv` нужной версии шаг установки можно пропустить.

### Linux

```bash
python3.12 -m pip install --user uv==0.13.9
```

Если Linux запрещает установку через системный pip или команда `uv` отсутствует в PATH, используйте [официальный установщик uv](https://docs.astral.sh/uv/getting-started/installation/).

### Windows PowerShell

```powershell
py -3.12 -m pip install --user uv==0.13.9
```

Если PowerShell не видит `uv`, добавьте каталог Scripts из сообщения pip в PATH или воспользуйтесь официальным установщиком uv и откройте новое окно PowerShell.

### Одинаковые команды для обеих систем

```text
uv sync --python 3.12 --locked
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked mypy
uv run --locked pytest
uv build
uv run --locked asya-media doctor
```

Для изменения настроек скопируйте `.env.example` в `.env` через `cp .env.example .env` на Linux или `Copy-Item .env.example .env` в PowerShell. Системные переменные `ASYA_*` имеют приоритет перед `.env`. Относительные пути считаются от рабочего каталога. Для инспекции фото достаточно установленного пакета. Для видео и полного набора тестов нужны FFprobe и FFmpeg. ExifTool относится к Phase 2.

## Установка FFmpeg и FFprobe

На Ubuntu/Debian выполните `sudo apt-get update` и `sudo apt-get install ffmpeg`.
В Windows установите сборку из [списка FFmpeg](https://ffmpeg.org/download.html#build-windows),
добавьте каталог `bin` в PATH и откройте новый PowerShell. При наличии Chocolatey можно
выполнить `choco install ffmpeg --yes`. Укажите в `ASYA_FFMPEG` и `ASYA_FFPROBE`
пути к самим `.exe` в каталоге пакета Chocolatey, чтобы тайм-аут завершал декодер напрямую.
Проверьте `ffmpeg -version` и `ffprobe -version`.
Для создания тестовых видео сборка должна содержать кодировщики libx264, AAC и libvpx-vp9.

## CLI

```text
uv run --locked asya-media doctor
uv run --locked asya-media inspect "медиа/фото тест.jpg"
uv run --locked asya-media inspect video.mp4 --deep
uv run --locked asya-media inspect video.mp4 --json
uv run --locked asya-media inspect video.mp4 --deep --output report.json
```

По умолчанию CLI печатает краткий текст. `--json` даёт полный JSON в stdout.
`--output` создаёт новый UTF-8 JSON-файл и отказывается перезаписывать существующий.
`doctor` проверяет Python 3.12, Pillow и его декодеры, FFmpeg, FFprobe, настройки и каталоги.
Коды завершения: `0` при успехе, `2` для ошибки ввода, анализа, записи или аргументов,
`3` для отсутствующего инструмента, недействительных настроек или неуспешного doctor.
Обычные ошибки показывают машинный код и короткое описание без сырых сообщений декодеров.

| Формат | Что проверено |
|---|---|
| JPEG, PNG, WebP, TIFF | Pillow. Фото с EXIF-поворотом, прозрачный PNG, APNG, ориентация TIFF |
| MP4, MOV, WebM, MKV | FFprobe и FFmpeg. H.264, AAC, VP9, несколько аудиодорожек, видео без аудио |
| HEIC | Поддержка отложена до проверки декодера |

Максимальный размер по умолчанию — 500 000 000 байт. Разрешённые варианты расширений:
`.jpg/.jpeg/.jpe`, `.png`, `.webp`, `.tif/.tiff`, `.mp4/.m4v`, `.mov`, `.webm`, `.mkv`.
Возможности конкретных кодеков зависят от установленных сборок.
Подробные ограничения и структура отчёта описаны в [ARCHITECTURE.md](ARCHITECTURE.md), а политика
путей и конфиденциальности — в [SECURITY.md](SECURITY.md).

## Документация

- [Техническое задание](PROJECT_SPEC.md)
- [Архитектура](ARCHITECTURE.md) и [решения](DECISIONS.md)
- [Дорожная карта](ROADMAP.md), [статус](PROGRESS.md) и [результаты проверок](TEST_REPORT.md)
- [Продолжение в Codex Local](HANDOFF.md) и [инструкции для агентов](AGENTS.md)
- [Безопасность](SECURITY.md) и [журнал изменений](CHANGELOG.md)
