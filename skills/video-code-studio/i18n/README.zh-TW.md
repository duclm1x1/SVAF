# GPT程式碼生成影片技能包

<p align="center">
  <a href="../README.md">简体中文</a> ·
  <strong>繁體中文</strong> ·
  <a href="./README.en.md">English</a> ·
  <a href="./README.es.md">Español</a> ·
  <a href="./README.ru.md">Русский</a> ·
  <a href="./README.ja.md">日本語</a>
</p>

> **GPT、Claude、Gemini、Muse、豆包工作、千問、MiniMax、Kimi 全平台皆適用！**  
> 一站式 **AI 程式碼生成影片、參考影片逆向取證與提示詞反推、高保真影片復刻與純程式碼動畫導演 Agent Skill** —— 全套採用原創模組化架構，內建**零依賴本地影片解析與 6 語種互動網頁/PDF 報告引擎**、**3 級省 Token 拆片檔案規範（`DOSSIER.md`）**、**高保真復刻工程標準與雙語提示詞藍圖**、**8 賽道開源影片生態離線精選 + GitHub 即時檢索工具**，以及**純程式碼 1080p60 有聲影片自主導演 SOP**。

---

## 核心功能亮點

1. **內建零依賴影片逆向取證與 6 語言互動報告引擎（`scripts/video_analyzer.py`）**
   - 僅需系統 `python3` + `ffmpeg`/`ffprobe`，自動完成封裝/轉碼/AIGC 標記檢測、智慧切鏡與 `@f` 精確影格定位、重複影格率/平坦度/主導 Hex 色板採樣、帶紅色切點線的音軌波形 `waveform.png`、BPM 節拍與卡點對齊率估算，以及全片聯繫表 `contact_sheet.jpg` 與三聯關鍵影格。
   - 同步產出 **3 級 `DOSSIER.md` 拆片檔案**與離線互動網頁 **`viewer.html`**（右上角內建 **6 語種即時切換按鈕**，支援 `export-pdf` 匯出 PDF）。
   - 支援 `merge-audit` 視覺審片融合、`inspect-window` 高速瞬間 `0.25x` 慢放拆解，以及 `assemble` 本地靜圖推拉重建與時間軸無損拼裝。
2. **商業級高保真復刻工程標準與雙語提示詞藍圖（`guides/04`–`05`）**
   - 內建 6 階段閉環、4 條片段紅線（口播定長與 `±5%/±8%` 總時長控制、乾淨底片分離包裝層、無真實去背不做假遮擋、非物理圖層運動走程式碼分層合成）、商品實圖優先與 8 維目視比對、虛構角色與同場造型連貫鎖定、原生對口型連續錄製及 6 重終驗門禁（`DELIVERY_QA.md`）。
3. **8 賽道開源影片生態離線索引 + GitHub 即時搜尋（`scripts/skill_finder.py`）**
   - 離線精選核心引擎與工具（`data/ecosystem_index.json`），搭配 `--live` 即時呼叫 GitHub 公開 API 探索最新專案，並提供 5 項本地安全核查清單（`--audit-checklist`）。
4. **零付費 API 純程式碼自主導演 6 步 SOP（`guides/06`）**
   - 完整覆蓋 Canvas 2D / Remotion / HyperFrames / Manim / Three.js 選型、確定性無狀態渲染、強制關鍵影格視覺自檢、NumPy 程式化立體聲配樂音效與 `ffprobe` 交付終驗。

---

## 核心模組手冊

| 編號 | 模組 | 完整手冊 |
|---:|---|---|
| 01 | 🔍 影片逆向取證工作流 | [01-video-forensics-pipeline.md](../guides/01-video-forensics-pipeline.md) |
| 02 | 🧠 畫面來源與音畫核查 | [02-visual-source-and-audio-guide.md](../guides/02-visual-source-and-audio-guide.md) |
| 03 | 📋 拆片檔案與提示詞反推 | [03-dossier-and-prompt-reverse-guide.md](../guides/03-dossier-and-prompt-reverse-guide.md) |
| 04 | 🛡️ 高保真復刻工程標準 | [04-production-fidelity-standards.md](../guides/04-production-fidelity-standards.md) |
| 05 | 🎯 雙語提示詞生產藍圖 | [05-bilingual-prompt-blueprints.md](../guides/05-bilingual-prompt-blueprints.md) |
| 06 | 🎬 純程式碼導演 6 步 SOP | [06-code-video-director-sop.md](../guides/06-code-video-director-sop.md) |
| 07 | 🌐 開源影片生態與安全核查 | [07-open-source-video-ecosystem.md](../guides/07-open-source-video-ecosystem.md) |

---

## 快速安裝與使用

```bash
# Gemini / Antigravity / Muse / 通用 .agents 規範
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.agents/skills/video-code-studio

# Claude（Claude Code / Claude Desktop）
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.claude/skills/video-code-studio

# GPT（Codex CLI）
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.codex/skills/video-code-studio
```

> 豆包工作、千問（Qwen）、MiniMax、Kimi Agent 同樣支援直接載入 `SKILL.md`、7 份核心手冊與零依賴 Python 腳本。

```bash
# 影片拆解與 6 語種報告（支援 zh-CN / zh-TW / en / es / ru / ja）
python3 scripts/video_analyzer.py analyze ref.mp4 -o out/ref --lang zh-TW
python3 scripts/video_analyzer.py digest out/ref --lang zh-TW
python3 scripts/video_analyzer.py merge-audit out/ref --reviewer agent --lang zh-TW
python3 scripts/video_analyzer.py inspect-window ref.mp4 -o out/ref --start 5.0 --end 7.0 --step 0.1 --speed 0.25
python3 scripts/video_analyzer.py assemble out/ref
python3 scripts/video_analyzer.py export-pdf out/ref
python3 scripts/video_analyzer.py config set lang zh-TW

# 離線 + GitHub 即時生態檢索
python3 scripts/skill_finder.py --stats --lang zh-TW
python3 scripts/skill_finder.py --live -q "remotion video agent skill" --min-stars 50 --lang zh-TW
```

## 開源授權

本專案採用 [MIT License](../LICENSE) 開源釋出。
