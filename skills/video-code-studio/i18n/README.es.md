# Paquete de Habilidades de Video con Código GPT (`video-code-studio`)

<p align="center">
  <a href="../README.md">简体中文</a> ·
  <a href="./README.zh-TW.md">繁體中文</a> ·
  <a href="./README.en.md">English</a> ·
  <strong>Español</strong> ·
  <a href="./README.ru.md">Русский</a> ·
  <a href="./README.ja.md">日本語</a>
</p>

> **¡Compatible con GPT, Claude, Gemini, Muse, Doubao Work (豆包工作), Qwen, MiniMax y Kimi!**  
> Un **Agent Skill modular para producción de video con código, análisis forense local con extracción de prompts, estándares de replicación de alta fidelidad y animación 1080p60 sin APIs pagas** — incluye un **analizador de video sin dependencias con visor HTML/PDF interactivo en 6 idiomas**, **dossier `DOSSIER.md` en 3 niveles**, **blueprints bilingües de prompts** y un **buscador open-source en 8 categorías con búsqueda en vivo en GitHub**.

---

## Capacidades Principales

1. **Analizador Forense Local, Visor en 6 Idiomas y Extracción de Prompts (`scripts/video_analyzer.py`)**
   - Funciona únicamente con `python3` + `ffmpeg`/`ffprobe`: inspecciona contenedor/AIGC, detecta cortes con fotograma exacto (`@f`), mide duplicados, planitud y paleta Hex dominante, genera forma de onda (`waveform.png`) con líneas de corte, estima BPM y crea `contact_sheet.jpg` + tiras de 3 fotogramas por clip.
   - Produce el paquete **`DOSSIER.md` de 3 niveles** para agentes y el visor web offline **`viewer.html`** (con **selector en vivo de 6 idiomas** y exportación a `viewer.pdf`).
   - Incluye `merge-audit` (fusión multimodal), `inspect-window` (cámara lenta `0.25x` + cuadrícula densa) y `assemble` (reconstrucción local de placas estáticas y empalme al timeline original con audio).
2. **Estándares de Replicación y Blueprints Bilingües (`guides/04`–`05`)**
   - Ciclo de 6 fases, 4 reglas de integridad de segmento, prioridad de imagen real de producto con verificación visual de 8 puntos, personajes ficticios y continuidad de vestuario, lip-sync nativo y control final de 6 puertas (`DELIVERY_QA.md`).
3. **Buscador de Ecosistema Open-Source + Búsqueda en Vivo en GitHub (`scripts/skill_finder.py`)**
   - Índice curado en 8 categorías (`data/ecosystem_index.json`), modo `--live` conectado a la API pública de GitHub y lista local de seguridad de 5 puntos (`--audit-checklist`).
4. **SOP de Dirección 100% en Código en 6 Pasos (`guides/06`)**
   - Matriz de motores (`Canvas 2D`, `Remotion`, `HyperFrames`, `Manim`, `Three.js`, `FFmpeg`), renderizado determinista, inspección visual obligatoria de fotogramas clave, audio estéreo procedural y verificación con `ffprobe`.

---

## Guías Modulares

| # | Guía | Archivo |
|---:|---|---|
| 01 | 🔍 Flujo de Análisis Forense | [01-video-forensics-pipeline.md](../guides/01-video-forensics-pipeline.md) |
| 02 | 🧠 Matriz de Fuentes Visuales y Audio | [02-visual-source-and-audio-guide.md](../guides/02-visual-source-and-audio-guide.md) |
| 03 | 📋 Dossier en 3 Niveles y Prompts | [03-dossier-and-prompt-reverse-guide.md](../guides/03-dossier-and-prompt-reverse-guide.md) |
| 04 | 🛡️ Estándares de Replicación Fiel | [04-production-fidelity-standards.md](../guides/04-production-fidelity-standards.md) |
| 05 | 🎯 Blueprints Bilingües de Prompts | [05-bilingual-prompt-blueprints.md](../guides/05-bilingual-prompt-blueprints.md) |
| 06 | 🎬 SOP de Dirección 100% en Código | [06-code-video-director-sop.md](../guides/06-code-video-director-sop.md) |
| 07 | 🌐 Ecosistema Open-Source y Seguridad | [07-open-source-video-ecosystem.md](../guides/07-open-source-video-ecosystem.md) |

---

## Instalación y Uso CLI (`zh-CN` / `zh-TW` / `en` / `es` / `ru` / `ja`)

```bash
# Gemini / Antigravity / Muse / Estándar .agents
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.agents/skills/video-code-studio

# Claude (Claude Code / Claude Desktop)
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.claude/skills/video-code-studio

# GPT (Codex CLI)
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.codex/skills/video-code-studio
```

> Doubao Work (豆包工作), Qwen, MiniMax y Kimi también cargan directamente `SKILL.md`, las 7 guías (`guides/`) y los scripts de Python sin dependencias.

```bash
python3 scripts/video_analyzer.py analyze ref.mp4 -o out/ref --lang es
python3 scripts/video_analyzer.py digest out/ref --lang es
python3 scripts/video_analyzer.py merge-audit out/ref --reviewer agent --lang es
python3 scripts/video_analyzer.py inspect-window ref.mp4 -o out/ref --start 5.0 --end 7.0 --step 0.1 --speed 0.25
python3 scripts/video_analyzer.py assemble out/ref
python3 scripts/video_analyzer.py export-pdf out/ref
python3 scripts/video_analyzer.py config set lang es

python3 scripts/skill_finder.py --stats --lang es
python3 scripts/skill_finder.py --live -q "remotion video agent skill" --min-stars 50 --lang es
```

## Licencia

Distribuido bajo licencia [MIT](../LICENSE).
