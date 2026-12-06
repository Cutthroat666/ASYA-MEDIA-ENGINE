# Продолжение в Codex Local

1. Авторизуйтесь в GitHub локально через Git Credential Manager или `gh auth login`. Код бота и его токен для Metadata Engine не требуются.
2. Откройте терминал в каталоге проектов и клонируйте только нужный репозиторий.

```text
git clone https://github.com/Cutthroat666/ASYA-MEDIA-ENGINE.git
cd ASYA-MEDIA-ENGINE
git fetch origin
git switch phase-2/metadata-engine
```

Команда переключения использует опубликованную ветку. Если работу передали Git-архивом (`bundle`), выполните `git fetch <путь-к-bundle> phase-2/metadata-engine:phase-2/metadata-engine` перед переключением. После слияния PR открывайте `main` и выполните `git pull --ff-only`.

3. Откройте каталог в Codex Local и выполните инструкции [README.md](README.md) для Windows или Linux.
4. Начните с AGENTS.md и PROGRESS.md, затем прочтите PROJECT_SPEC.md, ARCHITECTURE.md, DECISIONS.md, ROADMAP.md и TEST_REPORT.md.
5. Установите FFmpeg, FFprobe и ExifTool. Выполните `uv run --locked asya-media doctor`
   и `uv run --locked pytest`. Для знакомства с матрицей используйте
   `uv run --locked asya-media metadata capabilities`.
6. До подтверждения владельца оставьте PR Phase 2 открытым. После слияния и
   подтверждения Phase 3 обновите `main`, создайте новую ветку и следуйте ROADMAP.md.
