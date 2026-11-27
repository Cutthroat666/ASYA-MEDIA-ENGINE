# Продолжение в Codex Local

1. Авторизуйтесь в GitHub локально через Git Credential Manager или `gh auth login`. Код бота и его токен для Foundation не требуются.
2. Откройте терминал в каталоге проектов и клонируйте только нужный репозиторий.

```text
git clone https://github.com/Cutthroat666/ASYA-MEDIA-ENGINE.git
cd ASYA-MEDIA-ENGINE
git fetch origin
git switch phase-0/foundation
```

Команда переключения использует опубликованную ветку. Если работу передали Git-архивом (`bundle`), выполните `git fetch <путь-к-bundle> phase-0/foundation:phase-0/foundation` перед переключением. После слияния PR открывайте `main` и выполните `git pull --ff-only`.

3. Откройте каталог в Codex Local и выполните инструкции [README.md](README.md) для Windows или Linux.
4. Начните с AGENTS.md и PROGRESS.md, затем прочтите PROJECT_SPEC.md, ARCHITECTURE.md, DECISIONS.md, ROADMAP.md и TEST_REPORT.md.
5. Убедитесь, что владелец подтвердил Phase 1. Создайте ветку Phase 1 от актуальной `main` после включения Foundation. Первое действие описано в разделе Phase 1 в ROADMAP.md.
