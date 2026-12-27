# GPT Code Video Skills (`video-code-studio`)

<p align="center">
  <a href="../README.md">简体中文</a> ·
  <a href="./README.zh-TW.md">繁體中文</a> ·
  <strong>English</strong> ·
  <a href="./README.es.md">Español</a> ·
  <a href="./README.ru.md">Русский</a> ·
  <a href="./README.ja.md">日本語</a>
</p>

> **Compatible across GPT, Claude, Gemini, Muse, Doubao Work (豆包工作), Qwen, MiniMax, and Kimi!**  
> An all-in-one, original modular **Agent Skill for programmatic video production, local video forensics & prompt extraction, high-fidelity video replication standards, and deterministic 1080p60 pure-code animation** — featuring a **zero-dependency video analyzer with a live 6-language interactive HTML/PDF viewer**, a **3-tier `DOSSIER.md` analysis layout**, **bilingual structured prompt blueprints**, and an **8-track open-source video ecosystem finder with live GitHub search**.

---

## Core Capabilities

1. **Zero-Dependency Local Video Forensics, 6-Language Viewer & Prompt Extraction (`scripts/video_analyzer.py`)**
   - Uses only system `python3` + `ffmpeg`/`ffprobe` to run container/re-encode/AIGC checks, scene-cut detection with exact `@f` frame indices, per-clip duplicate-frame/flatness/dominant-Hex-swatch metrics, cut-marked audio waveform (`waveform.png`), tempo BPM & beat-alignment estimation, full contact sheet (`contact_sheet.jpg`), and per-clip 3-frame strips.
   - Generates both a token-efficient **3-tier Studio Dossier (`DOSSIER.md` + `analysis/*.md`)** for AI agents and an offline interactive **`viewer.html`** with a **live 6-language switcher** in the header and 1-command `export-pdf`.
   - Includes `merge-audit` (fuses visual inspection notes with signal metrics), `inspect-window` (dense contact grid + `0.25x` slow-motion breakdown MP4 for fast action, tricks, or anomalies), and `assemble` (rebuilds static/pan-zoom plates locally and splices replacement clips back onto the original timeline with audio).
2. **Commercial-Grade Replication Standards & Bilingual Prompt Blueprints (`guides/04`–`05`)**
   - Covers the 6-stage production lifecycle, 4 segment integrity rules (script-paced clip length & `±5%/±8%` runtime tolerance, clean full-frame base clips isolated from overlays, no synthetic cutout hacks without true matting, deterministic code compositing for UI/layer motion), real-product-image priority with 8-dimension visual checks, fictional presenter & scene wardrobe continuity, native lip-synced continuous takes, and a 6-gate `DELIVERY_QA.md` checklist.
3. **8-Track Open-Source Video Finder + Live GitHub Search (`scripts/skill_finder.py`)**
   - Queries a curated local index (`data/ecosystem_index.json`) across 8 video engineering tracks and supports `--live` real-time public GitHub search plus a 5-point local security checklist (`--audit-checklist`).
4. **Zero-API Pure-Code Director 6-Step SOP (`guides/06`)**
   - Stack decision matrix (`HTML5 Canvas 2D`, `Remotion`, `HyperFrames`, `Manim`, `Three.js`, `FFmpeg`), stateless `renderFrame(frame)` architecture, mandatory keyframe visual QA, procedural 48kHz stereo audio via NumPy, and final `ffprobe` verification.

---

## Modular Guides

| # | Guide | File |
|---:|---|---|
| 01 | 🔍 Video Forensics Pipeline | [01-video-forensics-pipeline.md](../guides/01-video-forensics-pipeline.md) |
| 02 | 🧠 Visual Source Matrix & Audio Audit | [02-visual-source-and-audio-guide.md](../guides/02-visual-source-and-audio-guide.md) |
| 03 | 📋 3-Tier Dossier & Reverse Prompting | [03-dossier-and-prompt-reverse-guide.md](../guides/03-dossier-and-prompt-reverse-guide.md) |
| 04 | 🛡️ High-Fidelity Production Standards | [04-production-fidelity-standards.md](../guides/04-production-fidelity-standards.md) |
| 05 | 🎯 Bilingual Prompt Blueprints | [05-bilingual-prompt-blueprints.md](../guides/05-bilingual-prompt-blueprints.md) |
| 06 | 🎬 Pure-Code 6-Step Director SOP | [06-code-video-director-sop.md](../guides/06-code-video-director-sop.md) |
| 07 | 🌐 Open-Source Video Ecosystem & Safety | [07-open-source-video-ecosystem.md](../guides/07-open-source-video-ecosystem.md) |

---

## Quick Installation & CLI Usage

```bash
# Gemini / Antigravity / Muse / Standard .agents directory
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.agents/skills/video-code-studio

# Claude (Claude Code / Claude Desktop)
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.claude/skills/video-code-studio

# GPT (Codex CLI)
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.codex/skills/video-code-studio
```

> Doubao Work (豆包工作), Qwen, MiniMax, and Kimi Agents can also load `SKILL.md`, all 7 modular guides (`guides/`), and the zero-dependency Python tools directly.

```bash
# Video analysis & 6-language interactive viewer (zh-CN | zh-TW | en | es | ru | ja)
python3 scripts/video_analyzer.py analyze ref.mp4 -o out/ref --lang en
python3 scripts/video_analyzer.py digest out/ref --lang en
python3 scripts/video_analyzer.py merge-audit out/ref --reviewer agent --lang en
python3 scripts/video_analyzer.py inspect-window ref.mp4 -o out/ref --start 5.0 --end 7.0 --step 0.1 --speed 0.25
python3 scripts/video_analyzer.py assemble out/ref
python3 scripts/video_analyzer.py export-pdf out/ref
python3 scripts/video_analyzer.py config set lang en

# Open-source video tools finder (offline + live GitHub search)
python3 scripts/skill_finder.py --stats --lang en
python3 scripts/skill_finder.py --live -q "remotion video agent skill" --min-stars 50 --lang en
python3 scripts/skill_finder.py --audit-checklist --lang en
```

## License

Released under the [MIT License](../LICENSE).
