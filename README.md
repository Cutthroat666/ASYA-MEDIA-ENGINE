# ASYA MEDIA ENGINE

Проект обработки собственных фотографий и видео для вымышленного AI-аватара Asya Lanskaya. Phase 0 содержит устанавливаемый Python-пакет, модели, настройки, журналирование и интерфейсы. Команды обработки медиа и пользовательские интерфейсы появятся в следующих фазах.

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
uv run --locked python -c "from asya_media_engine.config import Settings; print(Settings().model_dump_json())"
```

Для изменения настроек скопируйте `.env.example` в `.env` через `cp .env.example .env` на Linux или `Copy-Item .env.example .env` в PowerShell. Системные переменные `ASYA_*` имеют приоритет перед `.env`. Относительные пути считаются от рабочего каталога. Для проверок Phase 0 FFmpeg, FFprobe и ExifTool не требуются.

## Документация

- [Техническое задание](PROJECT_SPEC.md)
- [Архитектура](ARCHITECTURE.md) и [решения](DECISIONS.md)
- [Дорожная карта](ROADMAP.md), [статус](PROGRESS.md) и [результаты проверок](TEST_REPORT.md)
- [Продолжение в Codex Local](HANDOFF.md) и [инструкции для агентов](AGENTS.md)
- [Безопасность](SECURITY.md) и [журнал изменений](CHANGELOG.md)
