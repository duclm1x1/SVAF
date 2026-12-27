#!/usr/bin/env python3
"""
Video Code Studio — Open-Source Video Ecosystem Finder & Security Checklist CLI.
Zero external dependencies (Python 3 stdlib only).
Supports offline curated index search + live GitHub public repository search (--live)
and 6 UI languages: zh-CN, zh-TW, en, es, ru, ja.
"""

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from collections import Counter

INDEX_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "ecosystem_index.json",
)
CONFIG_FILE = os.path.expanduser("~/.video-code-studio/config.json")

UI_LANG_ALIASES = {
    "zh": "zh-CN", "cn": "zh-CN", "zh-cn": "zh-CN", "zh_cn": "zh-CN", "chs": "zh-CN", "zh-hans": "zh-CN",
    "tw": "zh-TW", "hk": "zh-TW", "zh-tw": "zh-TW", "zh_tw": "zh-TW", "zh-hk": "zh-TW", "cht": "zh-TW", "zh-hant": "zh-TW",
    "en": "en", "en-us": "en", "en-gb": "en", "english": "en",
    "es": "es", "es-es": "es", "es-419": "es", "sp": "es", "spanish": "es",
    "ru": "ru", "ru-ru": "ru", "russian": "ru",
    "ja": "ja", "jp": "ja", "ja-jp": "ja", "japanese": "ja",
}

TRACK_LABELS = {
    "zh-CN": {
        "engines": "核心渲染引擎", "motion": "动效与矢量排版", "promo": "产品宣传与商业演示",
        "explainer": "科普与知识可视化", "editing": "智能剪辑与字幕后期", "shorts": "短视频与社交竖屏",
        "animation": "2D/3D 动画与开源生成", "audio_avatar": "语音、口型与音乐视频",
    },
    "zh-TW": {
        "engines": "核心渲染引擎", "motion": "動效與向量排版", "promo": "產品宣傳與商業展示",
        "explainer": "科普與知識視覺化", "editing": "智慧剪輯與字幕後期", "shorts": "短影音與社群豎屏",
        "animation": "2D/3D 動畫與開源生成", "audio_avatar": "語音、口型與音樂影片",
    },
    "en": {
        "engines": "Core Rendering Engines", "motion": "Motion & Vector Graphics", "promo": "Product Promos & Demos",
        "explainer": "Explainers & Visual Math", "editing": "Smart Editing & Subtitles", "shorts": "Short-Form & Social",
        "animation": "2D/3D Animation & Gen", "audio_avatar": "Voice, Lip-Sync & MV",
    },
    "es": {
        "engines": "Motores de Render", "motion": "Motion y Gráficos Vectoriales", "promo": "Promos y Demos",
        "explainer": "Videos Explicativos", "editing": "Edición y Subtítulos", "shorts": "Shorts y Vertical",
        "animation": "Animación 2D/3D e IA", "audio_avatar": "Voz, Lip-Sync y MV",
    },
    "ru": {
        "engines": "Движки рендеринга", "motion": "Моушн и векторная графика", "promo": "Промо и демо",
        "explainer": "Обучающие и визуализация", "editing": "Монтаж и субтитры", "shorts": "Shorts и соцсети",
        "animation": "2D/3D-анимация и ИИ", "audio_avatar": "Голос, липсинк и MV",
    },
    "ja": {
        "engines": "コア描画エンジン", "motion": "モーション＆ベクター", "promo": "製品プロモ＆デモ",
        "explainer": "解説・数理可視化", "editing": "自動編集＆字幕処理", "shorts": "ショート動画・縦型",
        "animation": "2D/3D アニメ＆生成", "audio_avatar": "音声・リップシンク＆MV",
    },
}

UI = {
    "zh-CN": {
        "total": "本地精选开源项目总数", "tracks_hdr": "8 大视频技术赛道分布", "unit": "项",
        "langs_hdr": "主要开发语言分布", "tip_live": "提示：附加 --live -q <关键词> 可实时检索 GitHub 公开仓库。",
        "matched": "离线索引共匹配 {total} 项（展示前 {shown} 项）：",
        "live_matched": "GitHub 实时公开搜索匹配 {total} 个仓库（展示前 {shown} 个）：",
        "col_repo": "开源仓库", "col_track": "赛道", "col_lang": "语言", "col_desc": "能力简介", "col_stars": "Star",
        "audit_title": "第三方开源视频项目引入前 5 项本地安全核查清单",
        "audit_items": [
            "1. 禁止未经人工审查直接执行远程管道脚本（如 curl | bash）或混淆代码。",
            "2. 检查脚本是否读取 ~/.ssh、浏览器 Cookie、系统密钥或无关环境变量并外发。",
            "3. 确认文件写入范围严格限定在当前工程或指定输出目录，不修改全局启动项。",
            "4. 商用项目核对上游仓库 LICENSE（区分 MIT/Apache-2.0 与 GPL/AGPL/商业附加条款）。",
            "5. 常规渲染与封装优先使用内置零依赖方案，避免引入失控的外部依赖树。",
        ],
    },
    "zh-TW": {
        "total": "本地精選開源專案總數", "tracks_hdr": "8 大影片技術賽道分布", "unit": "項",
        "langs_hdr": "主要開發語言分布", "tip_live": "提示：加上 --live -q <關鍵字> 可即時檢索 GitHub 公開倉庫。",
        "matched": "離線索引共符合 {total} 項（顯示前 {shown} 項）：",
        "live_matched": "GitHub 即時公開搜尋符合 {total} 個倉庫（顯示前 {shown} 個）：",
        "col_repo": "開源倉庫", "col_track": "賽道", "col_lang": "語言", "col_desc": "能力簡介", "col_stars": "Star",
        "audit_title": "第三方開源影片專案引入前 5 項本地安全核查清單",
        "audit_items": [
            "1. 禁止未經人工審查直接執行遠端管線腳本（如 curl | bash）或混淆程式碼。",
            "2. 檢查腳本是否讀取 ~/.ssh、瀏覽器 Cookie、系統金鑰或無關環境變數並外傳。",
            "3. 確認檔案寫入範圍嚴格限定在當前專案或指定輸出目錄，不修改全域啟動項。",
            "4. 商用專案核對上游倉庫 LICENSE（區分 MIT/Apache-2.0 與 GPL/AGPL/商業附加條款）。",
            "5. 常規渲染與封裝優先使用內建零依賴方案，避免引入失控的外部依賴樹。",
        ],
    },
    "en": {
        "total": "Curated local open-source entries", "tracks_hdr": "8 Open-Source Video Tracks", "unit": "items",
        "langs_hdr": "Top Languages", "tip_live": "Tip: add --live -q <keywords> to query public GitHub repositories in real time.",
        "matched": "Matched {total} curated entries (showing {shown}):",
        "live_matched": "GitHub live search matched {total} repos (showing top {shown}):",
        "col_repo": "Repository", "col_track": "Track", "col_lang": "Lang", "col_desc": "Summary", "col_stars": "Stars",
        "audit_title": "5-Point Local Security Audit Checklist Before Running External Repos",
        "audit_items": [
            "1. Never execute piped remote scripts (curl | bash) or obfuscated code without manual review.",
            "2. Verify scripts do not read ~/.ssh, browser cookies, or unrelated credentials/env vars.",
            "3. Confirm filesystem writes stay confined to the workspace or explicit output directory.",
            "4. Inspect upstream LICENSE before commercial use (MIT/Apache-2.0 vs GPL/AGPL/commercial riders).",
            "5. Prefer built-in zero-dependency tools for routine rendering and muxing tasks.",
        ],
    },
    "es": {
        "total": "Proyectos open-source seleccionados", "tracks_hdr": "8 Categorías de Video Open-Source", "unit": "elem.",
        "langs_hdr": "Lenguajes Principales", "tip_live": "Consejo: usa --live -q <palabras> para buscar en GitHub en tiempo real.",
        "matched": "Se encontraron {total} proyectos locales (mostrando {shown}):",
        "live_matched": "Búsqueda en vivo de GitHub: {total} repos (mostrando {shown}):",
        "col_repo": "Repositorio", "col_track": "Categoría", "col_lang": "Lenguaje", "col_desc": "Resumen", "col_stars": "Estrellas",
        "audit_title": "Lista de 5 Puntos de Seguridad Local Antes de Ejecutar Repos Externos",
        "audit_items": [
            "1. Nunca ejecutes scripts remotos (curl | bash) ni código ofuscado sin revisión manual.",
            "2. Verifica que no lea ~/.ssh, cookies ni variables de entorno con credenciales.",
            "3. Confirma que las escrituras en disco se limitan al directorio de trabajo.",
            "4. Revisa el archivo LICENSE del repositorio antes de cualquier uso comercial.",
            "5. Prioriza las herramientas locales sin dependencias para renderizado y empaquetado.",
        ],
    },
    "ru": {
        "total": "Проектов в локальном каталоге", "tracks_hdr": "8 направлений open-source видео", "unit": "шт.",
        "langs_hdr": "Основные языки", "tip_live": "Совет: добавьте --live -q <запрос> для живого поиска по GitHub.",
        "matched": "Найдено в каталоге: {total} (показано {shown}):",
        "live_matched": "Живой поиск GitHub: найдено {total} репо (показано {shown}):",
        "col_repo": "Репозиторий", "col_track": "Направление", "col_lang": "Язык", "col_desc": "Описание", "col_stars": "Звёзды",
        "audit_title": "5-пунктовый чек-лист безопасности перед запуском внешних репозиториев",
        "audit_items": [
            "1. Не запускайте удалённые скрипты (curl | bash) или обфусцированный код без проверки.",
            "2. Проверьте, что код не читает ~/.ssh, cookies браузера и чужие секреты.",
            "3. Убедитесь, что запись файлов ограничена рабочей или выходной папкой.",
            "4. Проверяйте файл LICENSE перед коммерческим использованием.",
            "5. Для типового рендеринга и сборки используйте встроенные инструменты без зависимостей.",
        ],
    },
    "ja": {
        "total": "厳選ローカル登録プロジェクト数", "tracks_hdr": "8 つのオープンソース動画分野", "unit": "件",
        "langs_hdr": "主要言語分布", "tip_live": "ヒント: --live -q <キーワード> で GitHub 公開リポジトリをリアルタイム検索できます。",
        "matched": "ローカル索引で {total} 件一致（上位 {shown} 件を表示）：",
        "live_matched": "GitHub リアルタイム検索で {total} 件一致（上位 {shown} 件を表示）：",
        "col_repo": "リポジトリ", "col_track": "分野", "col_lang": "言語", "col_desc": "概要", "col_stars": "Star",
        "audit_title": "外部リポジトリ導入前の 5 項目ローカル安全確認リスト",
        "audit_items": [
            "1. 未確認の遠隔スクリプト（curl | bash）や難読化コードは自動実行しない。",
            "2. ~/.ssh・ブラウザ Cookie・無関係な環境変数の読み取りや外部送信がないか確認する。",
            "3. ファイル書き込みが作業ディレクトリまたは指定出力先に限定されているか確認する。",
            "4. 商用利用前に元リポジトリの LICENSE（MIT/Apache-2.0 と GPL/商用制限）を確認する。",
            "5. 基本的な描画や合成は内蔵の依存ゼロツールを優先する。",
        ],
    },
}


def parse_ui_lang(val):
    if not val:
        return None
    return UI_LANG_ALIASES.get(str(val).strip().lower())


def get_default_lang() -> str:
    if os.path.exists(CONFIG_FILE):
        try:
            cfg = json.load(open(CONFIG_FILE, encoding="utf-8"))
            saved = parse_ui_lang((cfg.get("prefs") or {}).get("lang"))
            if saved:
                return saved
        except Exception:
            pass
    return "zh-CN"


def fmt_stars(n: int) -> str:
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def load_index():
    with open(INDEX_PATH, encoding="utf-8") as f:
        return json.load(f)


def pick_summary(item: dict, ui_lang: str) -> str:
    if ui_lang in ("zh-CN", "zh-TW"):
        return item.get("summary_zh") or item.get("summary_en") or ""
    return item.get("summary_en") or item.get("summary_zh") or ""


def cmd_stats(data: dict, ui_lang: str):
    t = UI[ui_lang]
    tmap = TRACK_LABELS[ui_lang]
    counts = Counter(e["track"] for e in data["entries"])
    print(f"{t['total']}: {len(data['entries'])} | UI: {ui_lang}")
    print(f"\n{t['tracks_hdr']}:")
    for tr in data["tracks"]:
        tid = tr["id"]
        print(f"  {tr['icon']} {tid:13s} | {tmap.get(tid, tr['en']):24s} | {counts[tid]:2d} {t['unit']}")
    langs = Counter(e.get("lang") or "-" for e in data["entries"])
    print(f"\n{t['langs_hdr']}:")
    for lg, cnt in langs.most_common(8):
        print(f"  {lg:14s}: {cnt}")
    print(f"\n{t['tip_live']}")


def cmd_audit(ui_lang: str):
    t = UI[ui_lang]
    print(f"# {t['audit_title']}\n")
    for line in t["audit_items"]:
        print(line)


def live_github_search(query: str, code_lang: str, min_stars: int, limit: int):
    q_parts = [query.strip() or "video animation agent skill"]
    if code_lang:
        q_parts.append(f"language:{code_lang}")
    if min_stars > 0:
        q_parts.append(f"stars:>={min_stars}")
    q_str = urllib.parse.quote(" ".join(q_parts))
    per_page = max(1, min(30, limit or 15))
    url = f"https://api.github.com/search/repositories?q={q_str}&sort=stars&order=desc&per_page={per_page}"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "video-code-studio-skill-finder",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    results = []
    for r in payload.get("items") or []:
        results.append({
            "repo": r.get("full_name", ""),
            "url": r.get("html_url", ""),
            "lang": r.get("language") or "-",
            "stars": int(r.get("stargazers_count") or 0),
            "license": (r.get("license") or {}).get("spdx_id") or "-",
            "summary": (r.get("description") or "").strip(),
        })
    return int(payload.get("total_count") or len(results)), results


def filter_offline(data: dict, track: str, query: str, code_lang: str):
    items = data["entries"]
    if track:
        wanted = {x.strip().lower() for x in track.split(",")}
        items = [e for e in items if e["track"].lower() in wanted]
    if code_lang:
        cl = code_lang.lower()
        items = [e for e in items if cl in (e.get("lang") or "").lower()]
    if query:
        toks = [x.lower() for x in query.split() if x.strip()]

        def matches(e):
            hay = " ".join([
                e.get("repo", ""),
                e.get("track", ""),
                e.get("lang", ""),
                " ".join(e.get("tags") or []),
                e.get("summary_zh", ""),
                e.get("summary_en", ""),
            ]).lower()
            return all(tok in hay for tok in toks)

        items = [e for e in items if matches(e)]
    return items


def main():
    p = argparse.ArgumentParser(
        description="Video Code Studio — Open-source video tools & GitHub live finder (6 languages: zh-CN, zh-TW, en, es, ru, ja)"
    )
    p.add_argument("--stats", action="store_true", help="Show curated 8-track index summary")
    p.add_argument("--audit-checklist", action="store_true", help="Print 5-point local security audit checklist")
    p.add_argument("--live", action="store_true", help="Query public GitHub repositories in real time")
    p.add_argument("-t", "--track", help="Filter offline index by track (engines,motion,promo,explainer,editing,shorts,animation,audio_avatar)")
    p.add_argument("-q", "--query", default="", help="Space-separated search keywords")
    p.add_argument("--lang", help="UI language (zh-CN|zh-TW|en|es|ru|ja) or programming language fallback")
    p.add_argument("--ui-lang", help="Explicit UI language: zh-CN, zh-TW, en, es, ru, ja")
    p.add_argument("--code-lang", help="Filter by programming language (e.g. TypeScript, Python)")
    p.add_argument("--min-stars", type=int, default=0, help="Minimum GitHub stars (used with --live)")
    p.add_argument("-n", "--limit", type=int, default=20, help="Max results (default 20, 0 for all offline)")
    p.add_argument("--format", choices=["table", "detail", "json"], default="table", help="Output format")
    args = p.parse_args()

    ui_lang = parse_ui_lang(args.ui_lang)
    code_lang = args.code_lang
    if args.lang:
        parsed = parse_ui_lang(args.lang)
        if parsed:
            if not ui_lang:
                ui_lang = parsed
        elif not code_lang:
            code_lang = args.lang
    if not ui_lang:
        ui_lang = get_default_lang()

    t = UI[ui_lang]
    if args.audit_checklist:
        cmd_audit(ui_lang)
        return

    if args.live:
        try:
            total, items = live_github_search(args.query, code_lang or "", args.min_stars, args.limit)
        except Exception as exc:
            print(f"GitHub live query error: {exc}", file=sys.stderr)
            sys.exit(1)
        if args.format == "json":
            print(json.dumps({"mode": "live", "ui_lang": ui_lang, "total": total, "results": items}, ensure_ascii=False, indent=2))
            return
        print(t["live_matched"].format(total=total, shown=len(items)) + "\n")
        print(f"| # | {t['col_repo']} | {t['col_stars']} | {t['col_lang']} | License | {t['col_desc']} |")
        print("|---:|---|---:|:---:|:---:|---|")
        for idx, it in enumerate(items, 1):
            desc = (it["summary"] or "-").replace("|", "\\|")
            print(f"| {idx} | [{it['repo']}]({it['url']}) | {fmt_stars(it['stars'])} | {it['lang']} | {it['license']} | {desc} |")
        return

    data = load_index()
    if args.stats:
        cmd_stats(data, ui_lang)
        return

    matched = filter_offline(data, args.track, args.query, code_lang or "")
    shown = matched if args.limit <= 0 else matched[: args.limit]
    if args.format == "json":
        print(json.dumps({"mode": "offline", "ui_lang": ui_lang, "matched": len(matched), "results": shown}, ensure_ascii=False, indent=2))
        return

    print(t["matched"].format(total=len(matched), shown=len(shown)) + "\n")
    if args.format == "detail":
        for idx, it in enumerate(shown, 1):
            print(f"{idx}. {it['repo']} ({it['track']} | {it['lang']})")
            print(f"   URL: {it['url']}")
            print(f"   {t['col_desc']}: {pick_summary(it, ui_lang)}")
            print(f"   Tags: {', '.join(it.get('tags') or [])}\n")
        return

    print(f"| # | {t['col_repo']} | {t['col_track']} | {t['col_lang']} | {t['col_desc']} |")
    print("|---:|---|:---:|:---:|---|")
    for idx, it in enumerate(shown, 1):
        desc = pick_summary(it, ui_lang).replace("|", "\\|")
        print(f"| {idx} | [{it['repo']}]({it['url']}) | `{it['track']}` | {it['lang']} | {desc} |")


if __name__ == "__main__":
    main()
