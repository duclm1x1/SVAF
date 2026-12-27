# Пакет навыков генерации видео кодом GPT (`video-code-studio`)

<p align="center">
  <a href="../README.md">简体中文</a> ·
  <a href="./README.zh-TW.md">繁體中文</a> ·
  <a href="./README.en.md">English</a> ·
  <a href="./README.es.md">Español</a> ·
  <strong>Русский</strong> ·
  <a href="./README.ja.md">日本語</a>
</p>

> **Подходит для GPT, Claude, Gemini, Muse, Doubao Work (豆包工作), Qwen, MiniMax и Kimi!**  
> Универсальный модульный **Agent Skill для программной генерации видео, локального форензик-анализа с извлечением промптов, стандартов точного воспроизведения и детерминированной 1080p60 анимации чистым кодом** — включает **движок анализа видео без pip-зависимостей с интерактивным HTML/PDF-отчётом на 6 языках**, **3-уровневое досье `DOSSIER.md`**, **двуязычные блюпринты промптов** и **поисковик open-source инструментов по 8 направлениям с живым поиском по GitHub**.

---

## Ключевые возможности

1. **Локальный форензик-анализатор видео, 6-язычный отчёт и извлечение промптов (`scripts/video_analyzer.py`)**
   - Работает только на системном `python3` + `ffmpeg`/`ffprobe`: проверяет контейнер и AIGC-метки, находит склейки с точными кадрами `@f`, измеряет долю дубликатов, плоскость и Hex-палитру, строит осциллограмму `waveform.png` с линиями склеек, оценивает BPM, формирует `contact_sheet.jpg` и 3-кадровые полосы.
   - Генерирует компактное **3-уровневое досье `DOSSIER.md`** для ИИ-агентов и автономный интерактивный **`viewer.html`** (с **переключателем 6 языков в реальном времени** и экспортом в `viewer.pdf`).
   - Команды `merge-audit` (слияние визуальной проверки), `inspect-window` (сетка кадров + замедление `0.25x`) и `assemble` (локальная пересборка статичных сцен и вклейка новых клипов на исходный таймлайн со звуком).
2. **Стандарты высокоточной репликации и двуязычные блюпринты (`guides/04`–`05`)**
   - 6-этапный цикл производства, 4 правила целостности клипов, приоритет реальных фото продукта с 8-факторной проверкой, вымышленная внешность и единый образ сцены, нативный липсинк и финальная приёмка `DELIVERY_QA.md`.
3. **Каталог open-source видео-экосистемы + живой поиск GitHub (`scripts/skill_finder.py`)**
   - Локальный индекс по 8 направлениям (`data/ecosystem_index.json`), флаг `--live` для запросов к публичному API GitHub и 5-пунктовый чек-лист безопасности (`--audit-checklist`).
4. **6-шаговый SOP создания видео чистым кодом (`guides/06`)**
   - Выбор стека (`Canvas 2D`, `Remotion`, `HyperFrames`, `Manim`, `Three.js`, `FFmpeg`), чистая функция `renderFrame(frame)`, обязательная проверка ключевых кадров, процедурный стереозвук и контроль `ffprobe`.

---

## Модульные руководства

| № | Руководство | Файл |
|---:|---|---|
| 01 | 🔍 Конвейер форензик-анализа видео | [01-video-forensics-pipeline.md](../guides/01-video-forensics-pipeline.md) |
| 02 | 🧠 Матрица источников и аудит звука | [02-visual-source-and-audio-guide.md](../guides/02-visual-source-and-audio-guide.md) |
| 03 | 📋 3-уровневое досье и промпты | [03-dossier-and-prompt-reverse-guide.md](../guides/03-dossier-and-prompt-reverse-guide.md) |
| 04 | 🛡️ Стандарты точной репликации | [04-production-fidelity-standards.md](../guides/04-production-fidelity-standards.md) |
| 05 | 🎯 Двуязычные блюпринты промптов | [05-bilingual-prompt-blueprints.md](../guides/05-bilingual-prompt-blueprints.md) |
| 06 | 🎬 6-шаговый SOP видео на чистом коде | [06-code-video-director-sop.md](../guides/06-code-video-director-sop.md) |
| 07 | 🌐 Open-source экосистема и безопасность | [07-open-source-video-ecosystem.md](../guides/07-open-source-video-ecosystem.md) |

---

## Быстрая установка и CLI (`zh-CN` / `zh-TW` / `en` / `es` / `ru` / `ja`)

```bash
# Gemini / Antigravity / Muse / Стандартный путь .agents
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.agents/skills/video-code-studio

# Claude (Claude Code / Claude Desktop)
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.claude/skills/video-code-studio

# GPT (Codex CLI)
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.codex/skills/video-code-studio
```

> Doubao Work (豆包工作), Qwen, MiniMax и Kimi также поддерживают прямую загрузку `SKILL.md`, всех 7 руководств (`guides/`) и Python-скриптов без зависимостей.

```bash
python3 scripts/video_analyzer.py analyze ref.mp4 -o out/ref --lang ru
python3 scripts/video_analyzer.py digest out/ref --lang ru
python3 scripts/video_analyzer.py merge-audit out/ref --reviewer agent --lang ru
python3 scripts/video_analyzer.py inspect-window ref.mp4 -o out/ref --start 5.0 --end 7.0 --step 0.1 --speed 0.25
python3 scripts/video_analyzer.py assemble out/ref
python3 scripts/video_analyzer.py export-pdf out/ref
python3 scripts/video_analyzer.py config set lang ru

python3 scripts/skill_finder.py --stats --lang ru
python3 scripts/skill_finder.py --live -q "remotion video agent skill" --min-stars 50 --lang ru
```

## Лицензия

Распространяется под лицензией [MIT](../LICENSE).
