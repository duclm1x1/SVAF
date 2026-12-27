#!/usr/bin/env python3
"""
Video Code Studio — 3-Tier Studio Dossier & 6-Language Interactive HTML Viewer Renderer.
Loaded automatically by scripts/video_analyzer.py.
"""

import html as html_lib
import json
import os
from collections import Counter
from datetime import datetime

CONFIG_DIR = os.path.expanduser("~/.video-code-studio")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
I18N_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "analyzer_i18n.json")

_I18N = json.load(open(I18N_FILE, encoding="utf-8"))
SUPPORTED_LANGS = tuple(_I18N["supported_langs"])
LANG_DISPLAY = _I18N["lang_display"]
LANG_ALIASES = _I18N["lang_aliases"]
SOURCE_LABELS = _I18N["source_labels"]
PATHWAY_HINTS = _I18N["pathway_hints"]
ASPECT_LABELS = _I18N["aspect_labels"]
UI_TEXT = _I18N["ui_text"]


def fmt_tc(sec: float) -> str:
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m}:{s:05.2f}"


def normalize_lang(val, default: str = "zh-CN") -> str:
    if not val:
        return default
    return LANG_ALIASES.get(str(val).strip().lower(), default)


def get_default_lang() -> str:
    if os.path.exists(CONFIG_FILE):
        try:
            cfg = json.load(open(CONFIG_FILE, encoding="utf-8"))
            raw = (cfg.get("prefs") or {}).get("lang")
            if raw:
                return normalize_lang(raw, "zh-CN")
        except Exception:
            pass
    return "zh-CN"


def get_source_label(src_id: str, lang: str = "zh-CN") -> str:
    return SOURCE_LABELS.get(lang, SOURCE_LABELS["zh-CN"]).get(src_id, src_id)


def get_pathway(src_id: str, lang: str = "zh-CN") -> str:
    return PATHWAY_HINTS.get(lang, PATHWAY_HINTS["zh-CN"]).get(src_id, UI_TEXT.get(lang, UI_TEXT["zh-CN"])["st_wait"])


def get_ui(lang: str = "zh-CN") -> dict:
    return UI_TEXT.get(lang, UI_TEXT["zh-CN"])



# =========================================================================
# 5. 3-TIER STUDIO DOSSIER & 6-LANGUAGE INTERACTIVE VIEWER.HTML
# =========================================================================

def compute_source_mix(clips: list, total_dur: float) -> dict:
    acc = Counter()
    denom = max(0.01, sum(c["dur"] for c in clips) or total_dur)
    for c in clips:
        acc[c["estimate"]["source"]] += c["dur"]
    return {k: round(v / denom * 100.0, 1) for k, v in acc.most_common()}


def write_audit_templates(out_dir: str, data: dict):
    queue = {
        "guide": "Inspect contact_sheet.jpg and frames/clip_XXX_tri.jpg, fill audit_notes.json, then run `video_analyzer.py merge-audit <dir> --reviewer agent`.",
        "contact_sheet": "contact_sheet.jpg",
        "waveform_img": data["audio"].get("waveform_img"),
        "clips": [],
    }
    notes = {
        "brief": {"overview": "", "opening_hook": ""},
        "assets": {"art_direction": "", "characters": [], "locations": [], "real_media_items": []},
        "audio_audit": {"voice_origin": "", "music_origin": "", "sfx_notes": []},
        "clips": {},
    }
    for c in data["clips"]:
        cid = str(c["id"])
        est = c["estimate"]
        queue["clips"].append({
            "clip": c["id"],
            "timecode": f"{fmt_tc(c['start'])}–{fmt_tc(c['end'])}",
            "frames": f"@f{c['in_frame']}–@f{c['out_frame']}",
            "priority": "high" if est["needs_visual_audit"] or est["confidence"] < 0.65 else "normal",
            "tri_frame": c["frames"]["tri"],
            "initial_source": est["source"],
            "initial_confidence": est["confidence"],
            "clues": est["clues"],
        })
        notes["clips"][cid] = {
            "source_scores": {},
            "post_mods": [],
            "visual_evidence": "",
            "scene_note": "",
            "camera_move": "",
            "overlay_elements": "",
            "embedded_real_assets": [],
            "image_blueprint": "",
            "video_blueprint": "",
            "video_blueprint_en": "",
            "code_spec": "",
        }
    with open(os.path.join(out_dir, "audit_queue.json"), "w", encoding="utf-8") as f:
        json.dump(queue, f, ensure_ascii=False, indent=2)
    notes_p = os.path.join(out_dir, "audit_notes.json")
    if not os.path.exists(notes_p):
        with open(notes_p, "w", encoding="utf-8") as f:
            json.dump(notes, f, ensure_ascii=False, indent=2)


def write_dossier(out_dir: str, data: dict, lang: str = "zh-CN"):
    lang = normalize_lang(lang, "zh-CN")
    ui = get_ui(lang)
    meta = data["meta"]
    audio = data["audio"]
    cad = data["cadence"]
    clips = data["clips"]
    brief = data.get("brief") or {}
    assets = data.get("assets") or {}
    mix = data["source_mix"]
    auditors = data.get("auditors", ["signal_probe"])
    aspect_lbl = ASPECT_LABELS.get(lang, ASPECT_LABELS["zh-CN"]).get(meta["aspect_key"], meta["aspect_key"])

    adir = os.path.join(out_dir, "analysis")
    cdir = os.path.join(adir, "clips")
    os.makedirs(cdir, exist_ok=True)

    mix_str = " / ".join(f"{get_source_label(k, lang)} {v:.0f}%" for k, v in mix.items())
    pending = sum(1 for c in clips if c["estimate"].get("needs_visual_audit"))

    root = [
        "---",
        f"source_file: {meta['filename']}",
        f"lang: {lang}",
        f"duration_sec: {meta['duration']}",
        f"resolution: {meta['width']}x{meta['height']}",
        f"aspect: {aspect_lbl}",
        f"fps: {meta['fps']}",
        f"clips_count: {len(clips)}",
        f"cuts_per_min: {cad['cuts_per_min']}",
        f"has_audio: {str(audio['has_audio']).lower()}",
        f"bpm_est: {audio.get('bpm_est')}",
        f"reencoded: {str(meta['reencoded']).lower()}",
        f"auditors: [{', '.join(auditors)}]",
        f"audit_state: {'audited' if pending == 0 else 'pending_visual_audit'}",
        f"source_mix: {json.dumps(mix, ensure_ascii=False)}",
        "---",
        "",
        f"# DOSSIER — `{meta['filename']}` {ui['dos_suffix']}",
        "",
        f"## {ui['dos_exec']}",
        "",
        f"- **{ui['dos_mix']}**: {mix_str} (`{len(clips)}` {ui['clips_unit']}, `{meta['duration']}s`, `{meta['width']}x{meta['height']} @ {meta['fps']}fps`; "
        + (f"{ui['st_wait']} `{pending}`" if pending else ui["st_ok"]) + ")",
        f"- **{ui['dos_audio']}**: "
        + (
            f"{ui['dig_has_audio']} (`{audio['mean_db']} dB`, peak `{audio['peak_db']} dB`)"
            + (f", BPM `{audio['bpm_est']}` (`{int((audio['beat_alignment'] or 0)*100)}%`)" if audio.get("bpm_est") else "")
            if audio["has_audio"] else ui["silent"]
        ) + f", `{cad['cuts_per_min']}` {ui['cuts_unit']}",
    ]
    if brief.get("overview"):
        root.append(f"- **{ui['brief_lbl']}**{brief['overview']}")
    if brief.get("opening_hook"):
        root.append(f"- **Hook**: {brief['opening_hook']}")

    root.extend([
        "",
        f"## {ui['dos_nav']}",
        "",
        "| File | Tier | Purpose |",
        "|---|:---:|---|",
        "| `viewer.html` | UI | Offline interactive visual report with live 6-language toggle |",
        "| `contact_sheet.jpg` | L1 | Full-video frame overview (inspect first) |",
        "| `analysis/shotlist.md` | L2 | Per-clip table with timecodes, source estimate, confidence & route |",
        "| `analysis/cadence.md` | L2 | Exact `@f` frame indices, 0.5s delta curve & dominant Hex swatches |",
        "| `analysis/audio_map.md` | L2 | Loudness, `waveform.png`, BPM estimate & pause markers |",
        "| `analysis/assets.md` | L2 | Art direction, characters, settings & real source-media list |",
        "| `analysis/overlays.md` | L2 | Subtitles, titles, stickers & PiP schedule (isolated from base) |",
        "| `analysis/prompts.md` | L2 | Consolidated AI image/video blueprints & pure-code specs |",
        "| `analysis/clips/c001.md..` | L3 | Per-clip deep card (3-frame strip, evidence & blueprints) |",
        "| `audit_queue.json` | L2 | Multimodal visual audit queue & `audit_notes.json`回填模板 |",
        "",
        f"## {ui['dos_warn']}",
        "",
        f"- Pending visual audit: `{pending}/{len(clips)}` clips. Inspect `contact_sheet.jpg` & `frames/clip_XXX_tri.jpg`, fill `audit_notes.json`, and run `merge-audit`." if pending else "- All clips visually audited and fused.",
    ])
    with open(os.path.join(out_dir, "DOSSIER.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(root) + "\n")

    # analysis/shotlist.md
    sl = [
        "# Shotlist (Clip-by-Clip Table)",
        "",
        "| # | Timecode (`@f`) | Dur | Source | Conf | Observation | Overlays | Pathway | State |",
        "|---:|---|---:|---|---:|---|---|---|---|",
    ]
    for c in clips:
        est = c["estimate"]
        aud = c.get("audit") or {}
        obs = (aud.get("scene_note") or "<pending visual check>").replace("|", "\\|")
        if aud.get("camera_move"):
            obs += f" [{aud['camera_move']}]"
        ov = (aud.get("overlay_elements") or "-").replace("|", "\\|")
        st = ui["st_wait"] if est.get("needs_visual_audit") else ui["st_ok"]
        sl.append(
            f"| {c['id']} | {fmt_tc(c['start'])}–{fmt_tc(c['end'])} (`@f{c['in_frame']}–@f{c['out_frame']}`) | {c['dur']:.2f}s | `{est['source']}` | {int(est['confidence']*100)}% | {obs} | {ov} | {get_pathway(est['source'], lang)} | {st} |"
        )
    with open(os.path.join(adir, "shotlist.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(sl) + "\n")

    # analysis/cadence.md
    cd = [
        "# Cadence, Exact Frame Points & Color Swatches",
        "",
        f"- **Native FPS**: `{meta['fps']} fps`",
        f"- **Clips**: `{len(clips)}` | **Density**: `{cad['cuts_per_min']}` {ui['cuts_unit']} | **Mean clip**: `{cad['mean_clip_sec']}s`",
        f"- **Est. BPM**: `{audio.get('bpm_est') or '-'}` | **Beat alignment**: `{str(int(audio['beat_alignment']*100))+'%' if audio.get('beat_alignment') is not None else 'N/A'}`",
        f"- **0.5s frame-delta sequence (0=static, 9=peak motion/cut)**: `{cad['delta_curve'] or 'N/A'}`",
        "",
        "| Clip | In (`@f`) | Out (`@f`) | Dur | Dominant Hex Swatches | Dup Ratio | Flatness |",
        "|---:|---|---|---:|---|---:|---:|",
    ]
    for c in clips:
        m = c["metrics"]
        hx = " ".join(f"`{x}`" for x in m.get("swatches", [])[:4]) or "-"
        cd.append(f"| #{c['id']:02d} | {fmt_tc(c['start'])} (`@f{c['in_frame']}`) | {fmt_tc(c['end'])} (`@f{c['out_frame']}`) | {c['dur']:.2f}s | {hx} | {m['dup_ratio']:.0%} | {m['flatness']:.0%} |")
    with open(os.path.join(adir, "cadence.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(cd) + "\n")

    # analysis/audio_map.md
    aa = data.get("audio_audit") or {}
    am = [
        "# Audio Map & Rhythm Verification",
        "",
        f"- **Track**: `{str(meta['audio_codec']) + ' ' + str(meta['audio_rate']) + 'Hz ' + str(meta['audio_channels']) + 'ch' if audio['has_audio'] else ui['silent']}`",
        f"- **Loudness**: mean `{audio['mean_db']} dB` / peak `{audio['peak_db']} dB`",
        f"- **Est. BPM**: `{audio.get('bpm_est') or '-'}` (multiples: `{audio.get('bpm_multiples') or []}`)",
        f"- **Waveform chart**: `{audio.get('waveform_img') or '-'}`",
        f"- **Voice origin**: {aa.get('voice_origin') or '<pending listen>'}",
        f"- **Music origin**: {aa.get('music_origin') or '<pending listen>'}",
        f"- **Silent pauses ({len(audio['pauses'])})**: " + (", ".join(f"`{p['start']}s–{p['end']}s`" for p in audio["pauses"][:15]) or "none"),
    ]
    with open(os.path.join(adir, "audio_map.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(am) + "\n")

    # analysis/assets.md
    al = [
        "# Visual Assets & Real Source-Media Registry",
        "",
        f"- **Art Direction**: {assets.get('art_direction') or '<pending visual audit>'}",
        "- **Characters**:",
    ] + [f"  - {x}" for x in (assets.get("characters") or ["<pending>"])] + ["- **Locations**:"] + [
        f"  - {x}" for x in (assets.get("locations") or ["<pending>"])
    ] + ["- **Real Source-Media Items (preserve real pixels)**:"] + [
        f"  - {x}" for x in (assets.get("real_media_items") or ["<pending>"])
    ]
    with open(os.path.join(adir, "assets.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(al) + "\n")

    # analysis/overlays.md
    ovl = [
        "# Post-Production Overlay Schedule",
        "",
        "| Clip | Timecode | Overlay Elements | Embedded Real Media |",
        "|---:|---|---|---|",
    ]
    for c in clips:
        aud = c.get("audit") or {}
        ov_txt = (aud.get("overlay_elements") or "-").replace("|", "\\|")
        emb_txt = ", ".join(aud.get("embedded_real_assets") or []) or "-"
        ovl.append(f"| #{c['id']:02d} | {fmt_tc(c['start'])}–{fmt_tc(c['end'])} | {ov_txt} | {emb_txt} |")
    with open(os.path.join(adir, "overlays.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(ovl) + "\n")

    # analysis/prompts.md + analysis/clips/cXXX.md
    pr = [
        "# Reverse-Engineered Prompt Blueprints & Code Specs",
        "",
        "> To splice replacement clips back onto the exact timeline, create `assembly/sources.json` (`{\"clips\": {\"1\": {\"video\": \"/abs/path.mp4\"}}}`) and run `video_analyzer.py assemble <dir>`.",
        "",
    ]
    for c in clips:
        est = c["estimate"]
        aud = c.get("audit") or {}
        m = c["metrics"]
        sw = ", ".join(m.get("swatches", [])) or "-"
        slbl = get_source_label(est["source"], lang)
        default_cs = f"Frames @f{c['in_frame']}–@f{c['out_frame']} | Palette {sw}"
        block = [
            f"## Clip #{c['id']:02d} ({fmt_tc(c['start'])}–{fmt_tc(c['end'])} | `@f{c['in_frame']}–@f{c['out_frame']}` | {c['dur']:.2f}s)",
            "",
            f"- **Source**: `{est['source']}` ({slbl}, `{int(est['confidence']*100)}%`, alt `{est['secondary']}`, by `{est['origin']}`)",
            f"- **{ui['path_lbl']}**{get_pathway(est['source'], lang)}",
            f"- **Reference frames**: tri `{c['frames']['tri']}` | in `{c['frames']['in']}` | out `{c['frames']['out']}`",
            f"- **Swatches**: {sw} | dup `{m['dup_ratio']:.0%}` | flatness `{m['flatness']:.0%}`",
            f"- **{ui['obs_lbl']}**{aud.get('scene_note') or '<pending visual audit>'}",
            f"- **{ui['clue_lbl']}**{aud.get('visual_evidence') or '; '.join(est['clues'])}",
            f"- **{ui['p_img']}**: {aud.get('image_blueprint') or '<pending>'}",
            f"- **{ui['p_vid']}**: {aud.get('video_blueprint') or '<pending>'}",
            f"- **{ui['p_en']}**: {aud.get('video_blueprint_en') or '<pending>'}",
            f"- **{ui['p_code']}**: {aud.get('code_spec') or default_cs}",
            "",
        ]
        pr.extend(block)
        with open(os.path.join(cdir, f"c{c['id']:03d}.md"), "w", encoding="utf-8") as cf:
            cf.write("\n".join(block))
    with open(os.path.join(adir, "prompts.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(pr))


def write_viewer_html(out_dir: str, data: dict, lang: str = "zh-CN"):
    lang = normalize_lang(lang, "zh-CN")
    ui = get_ui(lang)
    meta = data["meta"]
    audio = data["audio"]
    cad = data["cadence"]
    clips = data["clips"]
    mix = data["source_mix"]
    brief = data.get("brief") or {}
    assets = data.get("assets") or {}
    aspect_key = meta["aspect_key"]
    aspect_lbl = ASPECT_LABELS.get(lang, ASPECT_LABELS["zh-CN"]).get(aspect_key, aspect_key)

    colors = {
        "gen_video": "#a855f7", "procedural_code": "#38bdf8", "camera_live": "#22c55e",
        "cel_2d": "#f59e0b", "render_3d": "#6366f1", "ui_recording": "#14b8a6",
        "pan_zoom_plate": "#ec4899", "still_plate": "#64748b", "talking_avatar": "#f97316",
        "tactile_stopmotion": "#eab308", "licensed_cinema": "#ef4444",
    }

    mix_bars, mix_leg = [], []
    for k, pct in mix.items():
        col = colors.get(k, "#94a3b8")
        lbl = get_source_label(k, lang)
        mix_bars.append(f'<div style="width:{pct}%;background:{col}" data-src-title="{k}" data-pct="{pct:.0f}" title="{lbl} {pct:.0f}%"></div>')
        mix_leg.append(f'<span class="leg"><i style="background:{col}"></i><span data-src="{k}">{lbl}</span> <b>{pct:.0f}%</b></span>')

    lang_btns = "".join(
        f'<button type="button" class="lbtn{" active" if c == lang else ""}" data-set-lang="{c}">{LANG_DISPLAY[c]}</button>'
        for c in SUPPORTED_LANGS
    )

    cards = []
    for c in clips:
        est = c["estimate"]
        aud = c.get("audit") or {}
        m = c["metrics"]
        col = colors.get(est["source"], "#38bdf8")
        st_cls = "warn" if est.get("needs_visual_audit") else "ok"
        st_key = "st_wait" if est.get("needs_visual_audit") else "st_ok"
        slbl = get_source_label(est["source"], lang)
        sw = "".join(f'<span class="sw" style="background:{hx}" title="{hx}"></span>' for hx in m.get("swatches", [])[:5])
        ev = html_lib.escape(aud.get("visual_evidence") or "; ".join(est["clues"]))
        obs = html_lib.escape(aud.get("scene_note") or f"({ui['st_wait']})")
        p_img = html_lib.escape(aud.get("image_blueprint") or f"<{ui['p_img']}>")
        p_vid = html_lib.escape(aud.get("video_blueprint") or f"<{ui['p_vid']}>")
        p_en = html_lib.escape(aud.get("video_blueprint_en") or "<Pending English blueprint>")
        default_cs = f"@f{c['in_frame']}–@f{c['out_frame']} | " + ", ".join(m.get("swatches", []))
        p_code = html_lib.escape(aud.get("code_spec") or default_cs)
        cards.append(f"""
        <article class="card">
          <div class="card-hd">
            <div>
              <span class="cid">Clip #{c['id']:02d}</span>
              <span class="tc">{fmt_tc(c['start'])} – {fmt_tc(c['end'])} ({c['dur']:.2f}s · @f{c['in_frame']}–@f{c['out_frame']})</span>
            </div>
            <div class="tags">
              <span class="tag" style="background:{col}22;border:1px solid {col};color:{col}"><span data-src="{est['source']}">{slbl}</span> · {int(est['confidence']*100)}%</span>
              <span class="tag {st_cls}" data-i18n="{st_key}">{ui[st_key]}</span>
            </div>
          </div>
          <img class="tri" src="{html_lib.escape(c['frames']['tri'])}" alt="Clip {c['id']} frames" loading="lazy" />
          <div class="meta-row">
            <span><b data-i18n="path_lbl">{ui['path_lbl']}</b><span data-path="{est['source']}">{html_lib.escape(get_pathway(est['source'], lang))}</span></span>
            <span><b data-i18n="swatch_lbl">{ui['swatch_lbl']}</b>{sw}</span>
            <span><b data-i18n="dup_lbl">{ui['dup_lbl']}</b>{m['dup_ratio']:.0%} · <b data-i18n="flat_lbl">{ui['flat_lbl']}</b>{m['flatness']:.0%}</span>
          </div>
          <p class="obs"><b data-i18n="obs_lbl">{ui['obs_lbl']}</b>{obs}</p>
          <p class="clue"><b data-i18n="clue_lbl">{ui['clue_lbl']}</b>{ev}</p>
          <div class="pgrid">
            <div class="pbox"><label data-i18n="p_img">{ui['p_img']}</label><pre>{p_img}</pre></div>
            <div class="pbox"><label data-i18n="p_vid">{ui['p_vid']}</label><pre>{p_vid}</pre></div>
            <div class="pbox"><label data-i18n="p_en">{ui['p_en']}</label><pre>{p_en}</pre></div>
            <div class="pbox"><label data-i18n="p_code">{ui['p_code']}</label><pre>{p_code}</pre></div>
          </div>
        </article>""")

    wave_html = (
        f'<img class="wide" src="{html_lib.escape(audio["waveform_img"])}" alt="Audio waveform" />'
        if audio.get("waveform_img") else f'<p class="muted" data-i18n="silent">{ui["silent"]}</p>'
    )
    has_br = bool(brief.get("overview"))
    br_html = html_lib.escape(brief.get("overview") or ui["def_brief"])
    br_attr = "" if has_br else ' data-i18n="def_brief"'
    has_st = bool(assets.get("art_direction"))
    st_html = html_lib.escape(assets.get("art_direction") or ui["def_style"])
    st_attr = "" if has_st else ' data-i18n="def_style"'
    vol_html = f"{audio['mean_db']} dB" if audio["mean_db"] is not None else f'<span data-i18n="silent">{ui["silent"]}</span>'
    sync_s = str(int(audio["beat_alignment"] * 100)) + "%" if audio.get("beat_alignment") is not None else "-"
    i18n_json = json.dumps({
        "initial": lang,
        "filename": meta["filename"],
        "ui": UI_TEXT,
        "sources": SOURCE_LABELS,
        "paths": PATHWAY_HINTS,
        "aspects": ASPECT_LABELS,
    }, ensure_ascii=False).replace("</", "<\\/")

    html_out = f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{html_lib.escape(ui['title'])} — {html_lib.escape(meta['filename'])}</title>
<style>
  :root {{ --bg:#060b16; --panel:#0e172a; --line:#1e293b; --fg:#e2e8f0; --sub:#94a3b8; --acc:#38bdf8; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:26px; background:var(--bg); color:var(--fg); font:14px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Segoe UI",sans-serif; }}
  .shell {{ max-width:1240px; margin:0 auto; }}
  header {{ background:linear-gradient(135deg,#0e172a,#172554); border:1px solid #1e3a8a; border-radius:16px; padding:22px 26px; margin-bottom:20px; }}
  .top-row {{ display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:12px; margin-bottom:6px; }}
  h1 {{ margin:0; font-size:23px; color:#f8fafc; }}
  .lang-bar {{ display:inline-flex; flex-wrap:wrap; gap:4px; background:#060b16aa; border:1px solid #1e3a8a; border-radius:999px; padding:4px; }}
  .lbtn {{ border:0; background:transparent; color:#cbd5e1; padding:4px 10px; border-radius:999px; cursor:pointer; font:12px/1.3 inherit; }}
  .lbtn:hover {{ background:#1e293b; color:#fff; }}
  .lbtn.active {{ background:var(--acc); color:#04111f; font-weight:700; }}
  .subline {{ color:#bae6fd; margin:0 0 14px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px; margin:14px 0; }}
  .kpi {{ background:#091121; border:1px solid var(--line); border-radius:10px; padding:11px 13px; }}
  .kpi small {{ display:block; color:var(--sub); font-size:12px; }}
  .kpi b {{ font-size:16px; color:#f8fafc; }}
  .mix-bar {{ display:flex; height:11px; border-radius:999px; overflow:hidden; background:#1e293b; margin:12px 0 8px; }}
  .leg {{ display:inline-flex; align-items:center; gap:6px; margin-right:14px; font-size:13px; color:#cbd5e1; }}
  .leg i {{ width:10px; height:10px; border-radius:50%; display:inline-block; }}
  section {{ background:var(--panel); border:1px solid var(--line); border-radius:14px; padding:18px 20px; margin-bottom:18px; }}
  h2 {{ margin:0 0 12px; font-size:17px; color:#f8fafc; border-left:4px solid var(--acc); padding-left:10px; }}
  .wide {{ width:100%; border-radius:10px; border:1px solid var(--line); display:block; }}
  .card {{ background:#091121; border:1px solid var(--line); border-radius:12px; padding:15px; margin-bottom:14px; page-break-inside:avoid; }}
  .card-hd {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px; }}
  .cid {{ font-weight:700; font-size:16px; color:var(--acc); margin-right:10px; }}
  .tc {{ color:var(--sub); font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:13px; }}
  .tag {{ font-size:12px; padding:3px 9px; border-radius:999px; font-weight:600; }}
  .tag.ok {{ background:#14532d; color:#86efac; border:1px solid #22c55e; }}
  .tag.warn {{ background:#451a03; color:#fcd34d; border:1px solid #f59e0b; }}
  .tri {{ width:100%; border-radius:8px; border:1px solid #1e293b; margin-bottom:10px; }}
  .meta-row {{ display:flex; flex-wrap:wrap; gap:14px; align-items:center; font-size:13px; color:#cbd5e1; margin-bottom:8px; }}
  .sw {{ display:inline-block; width:14px; height:14px; border-radius:3px; border:1px solid #ffffff33; vertical-align:middle; margin-right:3px; }}
  .obs, .clue {{ margin:5px 0; font-size:13.5px; }}
  .clue {{ color:var(--sub); }}
  .pgrid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:10px; margin-top:10px; }}
  .pbox {{ background:#050912; border:1px solid #1e293b; border-radius:8px; padding:10px; }}
  .pbox label {{ display:block; font-size:11.5px; color:var(--acc); font-weight:600; margin-bottom:5px; }}
  .pbox pre {{ margin:0; white-space:pre-wrap; word-break:break-word; font:12.5px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace; color:#e2e8f0; }}
  .muted {{ color:var(--sub); }}
  @media print {{ .lang-bar {{ display:none !important; }} body {{ background:#fff; color:#111; }} section,.card,header,.kpi,.pbox {{ background:#fff; border-color:#ddd; color:#111; }} .pbox pre {{ color:#111; }} }}
</style>
</head>
<body>
<div class="shell">
  <header>
    <div class="top-row">
      <h1 data-i18n="title">{html_lib.escape(ui['title'])}</h1>
      <nav class="lang-bar" aria-label="Language switcher">{lang_btns}</nav>
    </div>
    <p class="subline"><span data-i18n="file_lbl">{ui['file_lbl']}</span><code>{html_lib.escape(meta['filename'])}</code> | <span data-i18n="gen_lbl">{ui['gen_lbl']}</span>{datetime.now().strftime('%Y-%m-%d %H:%M')} | <span data-i18n="style_lbl">{ui['style_lbl']}</span><span{st_attr}>{st_html}</span></p>
    <div class="mix-bar">{''.join(mix_bars)}</div>
    <div>{''.join(mix_leg)}</div>
    <div class="kpis">
      <div class="kpi"><small data-i18n="kpi_res">{ui['kpi_res']}</small><b>{meta['width']}x{meta['height']} (<span data-aspect="{aspect_key}">{aspect_lbl}</span>)</b></div>
      <div class="kpi"><small data-i18n="kpi_fps">{ui['kpi_fps']}</small><b>{meta['fps']} fps ({meta['est_frames']})</b></div>
      <div class="kpi"><small data-i18n="kpi_dur">{ui['kpi_dur']}</small><b>{meta['duration']}s · {len(clips)} <span data-i18n="clips_unit">{ui['clips_unit']}</span></b></div>
      <div class="kpi"><small data-i18n="kpi_pace">{ui['kpi_pace']}</small><b>{cad['cuts_per_min']} <span data-i18n="cuts_unit">{ui['cuts_unit']}</span></b></div>
      <div class="kpi"><small data-i18n="kpi_bpm">{ui['kpi_bpm']}</small><b>{audio.get('bpm_est') or '-'} BPM ({sync_s})</b></div>
      <div class="kpi"><small data-i18n="kpi_vol">{ui['kpi_vol']}</small><b>{vol_html}</b></div>
    </div>
    <p style="margin:6px 0 0"><b data-i18n="brief_lbl">{ui['brief_lbl']}</b><span{br_attr}>{br_html}</span></p>
  </header>

  <section>
    <h2 data-i18n="sec_sheet">{ui['sec_sheet']}</h2>
    <img class="wide" src="contact_sheet.jpg" alt="Contact sheet" />
  </section>

  <section>
    <h2 data-i18n="sec_wave">{ui['sec_wave']}</h2>
    {wave_html}
    <p class="muted" style="margin:8px 0 0"><span data-i18n="audio_note_lbl">{ui['audio_note_lbl']}</span><code>{html_lib.escape(audio.get('profile_note') or '-')}</code> | <span data-i18n="pauses_lbl">{ui['pauses_lbl']}</span>{len(audio['pauses'])} | <span data-i18n="energy_lbl">{ui['energy_lbl']}</span><code>{html_lib.escape(cad['delta_curve'] or '-')}</code></p>
  </section>

  <section>
    <h2><span data-i18n="sec_clips">{ui['sec_clips']}</span> ({len(clips)})</h2>
    {''.join(cards)}
  </section>
</div>
<script>
(function() {{
  var BUNDLE = {i18n_json};
  function switchLang(code) {{
    if (!BUNDLE.ui[code]) code = "zh-CN";
    var u = BUNDLE.ui[code], s = BUNDLE.sources[code] || {{}}, p = BUNDLE.paths[code] || {{}}, a = BUNDLE.aspects[code] || {{}};
    document.documentElement.lang = code;
    document.title = u.title + " — " + BUNDLE.filename;
    document.querySelectorAll("[data-i18n]").forEach(function(el) {{
      var k = el.getAttribute("data-i18n");
      if (u[k] !== undefined) el.textContent = u[k];
    }});
    document.querySelectorAll("[data-src]").forEach(function(el) {{
      var k = el.getAttribute("data-src");
      if (s[k]) el.textContent = s[k];
    }});
    document.querySelectorAll("[data-src-title]").forEach(function(el) {{
      var k = el.getAttribute("data-src-title"), pct = el.getAttribute("data-pct");
      if (s[k]) el.title = s[k] + " " + pct + "%";
    }});
    document.querySelectorAll("[data-path]").forEach(function(el) {{
      var k = el.getAttribute("data-path");
      if (p[k]) el.textContent = p[k];
    }});
    document.querySelectorAll("[data-aspect]").forEach(function(el) {{
      var k = el.getAttribute("data-aspect");
      if (a[k]) el.textContent = a[k];
    }});
    document.querySelectorAll(".lbtn").forEach(function(b) {{
      b.classList.toggle("active", b.getAttribute("data-set-lang") === code);
    }});
    try {{ localStorage.setItem("vcs_viewer_lang", code); }} catch (e) {{}}
  }}
  document.querySelectorAll(".lbtn").forEach(function(b) {{
    b.addEventListener("click", function() {{ switchLang(b.getAttribute("data-set-lang")); }});
  }});
  switchLang(BUNDLE.initial);
}})();
</script>
</body>
</html>"""
    with open(os.path.join(out_dir, "viewer.html"), "w", encoding="utf-8") as f:
        f.write(html_out)
