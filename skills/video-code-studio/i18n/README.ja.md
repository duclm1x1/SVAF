# GPT コード動画生成スキルパック (`video-code-studio`)

<p align="center">
  <a href="../README.md">简体中文</a> ·
  <a href="./README.zh-TW.md">繁體中文</a> ·
  <a href="./README.en.md">English</a> ·
  <a href="./README.es.md">Español</a> ·
  <a href="./README.ru.md">Русский</a> ·
  <strong>日本語</strong>
</p>

> **GPT・Claude・Gemini・Muse・豆包工作（Doubao Work）・Qwen（千問）・MiniMax・Kimi 全プラットフォーム対応！**  
> **AI コードによる動画制作、ローカル動画フォレンジック＆プロンプト逆算、高精細リメイク品質基準、純コード 1080p60 アニメーション演出**を統合したモジュラー Agent Skill です。**依存ゼロの動画解析＆6 言語インタラクティブ HTML/PDF ビューア**、**3 階層 `DOSSIER.md` ドシエ仕様**、**日英/中英構造化プロンプトブループリント**、**8 分野オープンソース動画エコシステム検索（GitHub リアルタイム検索対応）**をすべて内蔵しています。

---

## 主な機能

1. **依存ゼロの動画フォレンジック解析＆6 言語ビューア（`scripts/video_analyzer.py`）**
   - システムの `python3` と `ffmpeg`/`ffprobe` のみで動作。コンテナ・再エンコード・AIGC 識別子確認、正確フレーム番号（`@f`）付きカット検出、重複率・平坦度・主要 Hex 配色抽出、カット線入り音声波形 `waveform.png`、BPM 推定、`contact_sheet.jpg` および 3 コマ連絡票を自動生成します。
   - AI 向けの低トークン **3 階層 `DOSSIER.md`** と、ブラウザ右上で **6 言語をリアルタイム切替できるオフライン `viewer.html`**（`export-pdf` で印刷用 PDF 出力）を同時生成します。
   - `merge-audit`（視覚監査の統合）、`inspect-window`（高速シーンのグリッド＋ `0.25x` スロー解析動画）、`assemble`（静止画パン/ズームのローカル再生成と元タイムライン・音声への結合）を内蔵しています。
2. **高精細リメイク工学基準＆バイリンガルプロンプトブループリント（`guides/04`–`05`）**
   - 6 段階制作ループ、4 つのクリップ整合ルール、実物商品画像優先＋8 項目目視検証、架空キャラクター設計と同一シーン衣装維持、ネイティブリップシンク連続収録、6 項目の最終検収ゲート（`DELIVERY_QA.md`）を体系化。
3. **8 分野オープンソース動画検索＋GitHub リアルタイム検索（`scripts/skill_finder.py`）**
   - 厳選ローカル索引（`data/ecosystem_index.json`）に加え、`--live` で GitHub 公開リポジトリを直接検索。外部コード導入前の 5 項目安全確認リスト（`--audit-checklist`）も出力可能です。
4. **有料 API 不要の純コード 6 ステップ動画制作 SOP（`guides/06`）**
   - `Canvas 2D` / `Remotion` / `HyperFrames` / `Manim` / `Three.js` / `FFmpeg` の選定表、決定論的描画設計、必須キーフレーム目視検収、NumPy ステレオ音源合成、`ffprobe` 最終検査まで一貫サポート。

---

## モジュラーガイド一覧

| # | ガイド | ファイル |
|---:|---|---|
| 01 | 🔍 動画フォレンジック解析フロー | [01-video-forensics-pipeline.md](../guides/01-video-forensics-pipeline.md) |
| 02 | 🧠 映像制作ソース分類＆音声監査 | [02-visual-source-and-audio-guide.md](../guides/02-visual-source-and-audio-guide.md) |
| 03 | 📋 3 階層ドシエ＆プロンプト逆算 | [03-dossier-and-prompt-reverse-guide.md](../guides/03-dossier-and-prompt-reverse-guide.md) |
| 04 | 🛡️ 高精細リメイク品質基準 | [04-production-fidelity-standards.md](../guides/04-production-fidelity-standards.md) |
| 05 | 🎯 バイリンガルプロンプト設計集 | [05-bilingual-prompt-blueprints.md](../guides/05-bilingual-prompt-blueprints.md) |
| 06 | 🎬 純コード動画制作 6 ステップ SOP | [06-code-video-director-sop.md](../guides/06-code-video-director-sop.md) |
| 07 | 🌐 オープンソース動画エコシステム＆安全 | [07-open-source-video-ecosystem.md](../guides/07-open-source-video-ecosystem.md) |

---

## クイックインストール＆CLI（`zh-CN` / `zh-TW` / `en` / `es` / `ru` / `ja`）

```bash
# Gemini / Antigravity / Muse / 標準 .agents ディレクトリ
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.agents/skills/video-code-studio

# Claude（Claude Code / Claude Desktop）
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.claude/skills/video-code-studio

# GPT（Codex CLI）
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.codex/skills/video-code-studio
```

> 豆包工作（Doubao Work）、Qwen（千問）、MiniMax、Kimi の各エージェントでも、`SKILL.md`、7 本のガイド（`guides/`）、依存ゼロ Python スクリプトを直接読み込めます。

```bash
python3 scripts/video_analyzer.py analyze ref.mp4 -o out/ref --lang ja
python3 scripts/video_analyzer.py digest out/ref --lang ja
python3 scripts/video_analyzer.py merge-audit out/ref --reviewer agent --lang ja
python3 scripts/video_analyzer.py inspect-window ref.mp4 -o out/ref --start 5.0 --end 7.0 --step 0.1 --speed 0.25
python3 scripts/video_analyzer.py assemble out/ref
python3 scripts/video_analyzer.py export-pdf out/ref
python3 scripts/video_analyzer.py config set lang ja

python3 scripts/skill_finder.py --stats --lang ja
python3 scripts/skill_finder.py --live -q "remotion video agent skill" --min-stars 50 --lang ja
```

## ライセンス

[MIT License](../LICENSE) にて公開しています。
