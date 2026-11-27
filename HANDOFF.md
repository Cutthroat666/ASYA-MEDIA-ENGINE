# Продолжение в Codex Local

1. Авторизуйтесь в GitHub локально через Git Credential Manager или `gh auth login`. Код бота и его токен для Media Inspector не требуются.
2. Откройте терминал в каталоге проектов и клонируйте только нужный репозиторий.

```text
git clone https://github.com/Cutthroat666/ASYA-MEDIA-ENGINE.git
cd ASYA-MEDIA-ENGINE
git fetch origin
git switch phase-1/media-inspector
```

Команда переключения использует опубликованную ветку. Если работу передали Git-архивом (`bundle`), выполните `git fetch <путь-к-bundle> phase-1/media-inspector:phase-1/media-inspector` перед переключением. После слияния PR открывайте `main` и выполните `git pull --ff-only`.

3. Откройте каталог в Codex Local и выполните инструкции [README.md](README.md) для Windows или Linux.
4. Начните с AGENTS.md и PROGRESS.md, затем прочтите PROJECT_SPEC.md, ARCHITECTURE.md, DECISIONS.md, ROADMAP.md и TEST_REPORT.md.
5. Установите FFmpeg и FFprobe, выполните `uv run --locked asya-media doctor` и
   `uv run --locked pytest`. Примеры `inspect` и параметры конфигурации находятся в README.
6. До подтверждения владельца оставьте PR Phase 1 открытым. После слияния и
   подтверждения Phase 2 обновите `main`, создайте новую ветку и следуйте ROADMAP.md.
