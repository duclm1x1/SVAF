#!/usr/bin/env python3
"""
Video Code Studio — Zero-Dependency Video Forensics, Dossier Builder,
Interactive 6-Language Viewer & Local Timeline Assembler.
Requires only Python 3 stdlib (optional numpy speedup) + ffmpeg/ffprobe.
"""

import argparse
import json
import os
import shutil
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyzer_forensics import (
    export_inspection_window,
    extract_clip_frames,
    find_cuts,
    inspect_audio,
    inspect_container,
    measure_clip_signals,
    measure_delta_curve,
    render_contact_sheet,
    run_cmd,
)
from analyzer_render import (
    ASPECT_LABELS,
    CONFIG_DIR,
    CONFIG_FILE,
    SUPPORTED_LANGS,
    compute_source_mix,
    fmt_tc,
    get_default_lang,
    get_pathway,
    get_source_label,
    get_ui,
    normalize_lang,
    write_audit_templates,
    write_dossier,
    write_viewer_html,
)


# =========================================================================
# 6. CLI SUBCOMMANDS
# =========================================================================

def cmd_analyze(args):
    if not os.path.exists(args.video):
        print(f"Error: input video not found: {args.video}", file=sys.stderr)
        sys.exit(1)
    os.makedirs(args.output, exist_ok=True)
    fdir = os.path.join(args.output, "frames")
    os.makedirs(fdir, exist_ok=True)

    meta = inspect_container(args.video)
    cuts, clips = find_cuts(args.video, meta["duration"], sensitivity=args.cut_sensitivity, min_clip_sec=args.min_clip)
    audio = inspect_audio(args.video, args.output, meta["duration"], cuts)
    dcurve = measure_delta_curve(args.video, meta["duration"])
    render_contact_sheet(args.video, meta["duration"], os.path.join(args.output, "contact_sheet.jpg"))

    fps = meta["fps"]
    enriched = []
    for c in clips:
        c["in_frame"] = int(round(c["start"] * fps))
        c["out_frame"] = int(round(c["end"] * fps))
        c["frames"] = extract_clip_frames(args.video, c, fdir)
        sig = measure_clip_signals(args.video, c, meta)
        c["metrics"] = sig["metrics"]
        c["estimate"] = sig["estimate"]
        c["audit"] = {}
        enriched.append(c)

    durs = [c["dur"] for c in enriched] or [0.0]
    cadence = {
        "cuts_count": len(cuts),
        "cuts_sec": cuts,
        "cuts_per_min": round(len(cuts) / max(0.05, meta["duration"] / 60.0), 1),
        "mean_clip_sec": round(sum(durs) / len(durs), 2),
        "min_clip_sec": round(min(durs), 2),
        "max_clip_sec": round(max(durs), 2),
        "delta_curve": dcurve,
    }

    lang = normalize_lang(args.lang, get_default_lang())
    data = {
        "schema_version": "1.0",
        "lang": lang,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "meta": meta,
        "audio": audio,
        "cadence": cadence,
        "source_mix": compute_source_mix(enriched, meta["duration"]),
        "auditors": ["signal_probe"],
        "brief": {},
        "assets": {},
        "audio_audit": {},
        "clips": enriched,
    }
    with open(os.path.join(args.output, "analysis_data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    write_audit_templates(args.output, data)
    write_dossier(args.output, data, lang=lang)
    write_viewer_html(args.output, data, lang=lang)

    ui = get_ui(lang)
    print(f"[{lang}] {ui['title']} -> {os.path.abspath(args.output)}")
    print(f"  - Spec: {meta['width']}x{meta['height']} @ {meta['fps']}fps, {meta['duration']}s")
    print(f"  - Clips: {len(enriched)} ({cadence['cuts_per_min']} {ui['cuts_unit']}), BPM: {audio.get('bpm_est') or '-'}")
    print(f"  - Outputs: DOSSIER.md + analysis/*.md + contact_sheet.jpg + waveform.png + viewer.html (6-lang UI)")
    print(f"  - Next: visually review frames -> audit_notes.json -> `merge-audit {args.output} --reviewer agent --lang {lang}`")


def cmd_digest(args):
    p = os.path.join(args.out_dir, "analysis_data.json") if os.path.isdir(args.out_dir) else args.out_dir
    if not os.path.exists(p):
        print(f"Error: missing {p}", file=sys.stderr)
        sys.exit(1)
    d = json.load(open(p, encoding="utf-8"))
    lang = normalize_lang(args.lang, d.get("lang") or get_default_lang())
    ui = get_ui(lang)
    m, a, cad = d["meta"], d["audio"], d["cadence"]
    aspect_lbl = ASPECT_LABELS.get(lang, ASPECT_LABELS["zh-CN"]).get(m["aspect_key"], m["aspect_key"])
    mix = " / ".join(f"{get_source_label(k, lang)} {v:.0f}%" for k, v in d["source_mix"].items())
    wait_ids = [c["id"] for c in d["clips"] if c["estimate"].get("needs_visual_audit")]
    print(f"{ui['dig_file']}: {m['filename']} | {m['width']}x{m['height']} ({aspect_lbl}) @ {m['fps']}fps | {m['duration']}s | {len(d['clips'])} {ui['clips_unit']} ({cad['cuts_per_min']} {ui['cuts_unit']}) [lang={lang}]")
    print(f"{ui['dig_mix']}: {mix}")
    print(f"{ui['dig_audio']}: {ui['dig_has_audio'] if a['has_audio'] else ui['silent']} | mean {a['mean_db']} dB | BPM: {a.get('bpm_est') or '-'} | align: {a.get('beat_alignment')}")
    print(f"{ui['dig_audit']}: auditors={d.get('auditors')} | pending={wait_ids}")
    print(f"{ui['dig_clips']}:")
    for c in d["clips"]:
        est = c["estimate"]
        aud = c.get("audit") or {}
        slbl = get_source_label(est["source"], lang)
        print(f"  #{c['id']:02d} [{fmt_tc(c['start'])}–{fmt_tc(c['end'])} @f{c['in_frame']}] {est['source']}({slbl} {int(est['confidence']*100)}%) | {aud.get('scene_note') or est['clues'][0]}")


def cmd_merge_audit(args):
    dp = os.path.join(args.out_dir, "analysis_data.json")
    np_ = os.path.join(args.out_dir, "audit_notes.json")
    if not os.path.exists(dp) or not os.path.exists(np_):
        print("Error: missing analysis_data.json or audit_notes.json", file=sys.stderr)
        sys.exit(1)
    data = json.load(open(dp, encoding="utf-8"))
    notes = json.load(open(np_, encoding="utf-8"))
    meta = data["meta"]

    if notes.get("brief"):
        data["brief"] = {k: v for k, v in notes["brief"].items() if v}
    if notes.get("assets"):
        data["assets"] = {k: v for k, v in notes["assets"].items() if v}
    if notes.get("audio_audit"):
        data["audio_audit"] = {k: v for k, v in notes["audio_audit"].items() if v}

    rev_name = args.reviewer or "agent"
    if rev_name not in data.get("auditors", []):
        data.setdefault("auditors", []).append(rev_name)

    updated = []
    nclips = notes.get("clips") or {}
    for c in data["clips"]:
        aud = nclips.get(str(c["id"]))
        if not aud:
            continue
        c["audit"] = aud
        scores = aud.get("source_scores") or {}
        if scores:
            top_s, top_v = max(scores.items(), key=lambda kv: float(kv[1]))
            top_v = float(top_v)
            prev_s = c["estimate"]["source"]
            dup = c["metrics"]["dup_ratio"]
            strong_gen = (28.5 <= meta["fps"] <= 31.5 and 0.14 <= dup <= 0.28 and bool(meta["aigc_markers"]))
            if strong_gen and top_s == "camera_live":
                c["estimate"]["confidence"] = min(0.65, top_v)
                c["estimate"]["clues"].append("visual note leans live-action but conflicts with 24->30 pull-up + AIGC tag")
                c["estimate"]["needs_visual_audit"] = True
            else:
                if len(data["clips"]) == 1 and top_s == "gen_video" and not meta["aigc_markers"] and dup < 0.14 and not aud.get("visual_evidence"):
                    top_v = min(top_v, 0.70)
                ranked = sorted(scores.items(), key=lambda kv: -float(kv[1]))
                alt_s = ranked[1][0] if len(ranked) > 1 else c["estimate"]["secondary"]
                c["estimate"]["source"] = top_s
                c["estimate"]["confidence"] = round(top_v, 2)
                c["estimate"]["secondary"] = alt_s
                c["estimate"]["origin"] = f"fused({rev_name})"
                c["estimate"]["needs_visual_audit"] = False
                if aud.get("visual_evidence"):
                    c["estimate"]["clues"].append(f"[{rev_name}] {aud['visual_evidence']}")
                if prev_s != top_s:
                    updated.append(f"#{c['id']:02d}: {prev_s} -> {top_s} ({int(top_v*100)}%)")

    lang = normalize_lang(args.lang, data.get("lang") or get_default_lang())
    data["lang"] = lang
    data["source_mix"] = compute_source_mix(data["clips"], meta["duration"])
    with open(dp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    write_dossier(args.out_dir, data, lang=lang)
    write_viewer_html(args.out_dir, data, lang=lang)
    print(f"[{lang}] Merged visual audit ({rev_name}); DOSSIER.md, analysis/*.md & viewer.html refreshed ({len(updated)} updated).")
    for u in updated:
        print(f"  * {u}")


def cmd_inspect_window(args):
    g, s, m = export_inspection_window(args.video, args.output, args.start, args.end, args.step, args.speed)
    print(f"Window inspection exported:\n  - Grid: {g}\n  - Slow MP4: {s}\n  - Notes: {m}")


def cmd_assemble(args):
    dp = os.path.join(args.out_dir, "analysis_data.json")
    if not os.path.exists(dp):
        print("Error: missing analysis_data.json (run analyze first)", file=sys.stderr)
        sys.exit(1)
    d = json.load(open(dp, encoding="utf-8"))
    meta = d["meta"]
    src_video = meta["file"]
    adir = os.path.join(args.out_dir, "assembly")
    sdir = os.path.join(adir, "segments")
    os.makedirs(sdir, exist_ok=True)

    sp = args.sources or os.path.join(adir, "sources.json")
    repl = (json.load(open(sp, encoding="utf-8")).get("clips") or {}) if os.path.exists(sp) else {}

    w, h, fps = meta["width"], meta["height"], meta["fps"]
    segs = []
    manifest = [
        "# Timeline Assembly Manifest",
        "",
        "| Clip | Dur | Status | Source File |",
        "|---:|---:|---|---|",
    ]
    for c in d["clips"]:
        dur = max(0.1, c["dur"])
        seg_out = os.path.join(sdir, f"seg_{c['id']:03d}.mp4")
        u = repl.get(str(c["id"])) or repl.get(f"clip_{c['id']:03d}")
        if u and u.get("video") and os.path.exists(u["video"]):
            run_cmd([
                "ffmpeg", "-y", "-v", "error", "-i", u["video"], "-t", f"{dur:.3f}",
                "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={fps}",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "18", seg_out,
            ])
            manifest.append(f"| #{c['id']:02d} | {dur:.2f}s | Replaced | `{os.path.basename(u['video'])}` |")
        elif c["estimate"]["source"] in ("still_plate", "pan_zoom_plate") and os.path.exists(os.path.join(args.out_dir, c["frames"]["in"])):
            img_p = os.path.join(args.out_dir, c["frames"]["in"])
            nf = max(2, int(round(dur * fps)))
            vf = (
                f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},zoompan=z='min(zoom+0.0008,1.08)':d={nf}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps={fps}"
                if c["estimate"]["source"] == "pan_zoom_plate"
                else f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
            )
            run_cmd([
                "ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", img_p, "-t", f"{dur:.3f}",
                "-vf", vf, "-r", f"{fps}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "18", seg_out,
            ])
            manifest.append(f"| #{c['id']:02d} | {dur:.2f}s | Rebuilt locally | `{c['frames']['in']}` |")
        else:
            run_cmd([
                "ffmpeg", "-y", "-v", "error", "-ss", f"{c['start']:.3f}", "-t", f"{dur:.3f}", "-i", src_video,
                "-vf", f"scale={w}:{h},fps={fps}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "18", seg_out,
            ])
            manifest.append(f"| #{c['id']:02d} | {dur:.2f}s | Original placeholder | source clip |")
        segs.append(seg_out)

    clist = os.path.join(adir, "concat.txt")
    with open(clist, "w", encoding="utf-8") as f:
        for sf in segs:
            f.write(f"file '{os.path.abspath(sf)}'\n")
    out_mp4 = args.output or os.path.join(adir, "preview.mp4")
    mux = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", clist]
    if meta["has_audio"] and os.path.exists(src_video):
        mux.extend(["-i", src_video, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest"])
    else:
        mux.extend(["-c:v", "copy"])
    mux.extend(["-movflags", "+faststart", out_mp4])
    run_cmd(mux)

    mpath = os.path.join(adir, "manifest.md")
    with open(mpath, "w", encoding="utf-8") as f:
        f.write("\n".join(manifest) + "\n")
    print(f"Assembly finished:\n  - Preview MP4: {os.path.abspath(out_mp4)}\n  - Manifest: {os.path.abspath(mpath)}")


def cmd_export_pdf(args):
    hp = os.path.abspath(os.path.join(args.out_dir, "viewer.html"))
    pp = os.path.abspath(os.path.join(args.out_dir, "viewer.pdf"))
    if not os.path.exists(hp):
        print("Error: viewer.html not found", file=sys.stderr)
        sys.exit(1)
    cands = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
    ]
    chrome = next((c for c in cands if c and os.path.exists(c)), None)
    if not chrome:
        print("Error: Chrome/Chromium/Edge not found; print viewer.html from your browser instead.", file=sys.stderr)
        sys.exit(1)
    code, _, err = run_cmd([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", f"--print-to-pdf={pp}", f"file://{hp}"])
    if code != 0 or not os.path.exists(pp):
        print(f"PDF export failed: {err}", file=sys.stderr)
        sys.exit(1)
    print(f"Exported PDF: {pp}")


def cmd_config(args):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    cfg = json.load(open(CONFIG_FILE, encoding="utf-8")) if os.path.exists(CONFIG_FILE) else {
        "prefs": {"lang": "zh-CN", "target_model": "seedance"},
        "audit_log": [],
    }
    if args.action == "show":
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
    elif args.action == "set":
        if not args.key or args.value is None:
            print("Usage: config set <key> <value> (e.g. config set lang zh-CN|zh-TW|en|es|ru|ja)", file=sys.stderr)
            sys.exit(1)
        val = normalize_lang(args.value, args.value) if args.key == "lang" else args.value
        cfg.setdefault("prefs", {})[args.key] = val
        json.dump(cfg, open(CONFIG_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"Saved config: {args.key} = {val}")
    elif args.action == "log-correction":
        if not args.key or args.value is None:
            print("Usage: config log-correction <from_source> <to_source> [--reason ...]", file=sys.stderr)
            sys.exit(1)
        cfg.setdefault("audit_log", []).append({
            "date": datetime.now().strftime("%Y-%m-%d"),
            "from": args.key, "to": args.value, "reason": args.reason or "",
        })
        json.dump(cfg, open(CONFIG_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"Logged correction: {args.key} -> {args.value}")


def build_parser():
    p = argparse.ArgumentParser(description="Video Code Studio — Zero-Dependency Video Analyzer, 6-Language Viewer & Timeline Assembler")
    sub = p.add_subparsers(dest="cmd")

    pa = sub.add_parser("analyze", help="Run full shot-by-shot forensics, DOSSIER.md & 6-language viewer.html")
    pa.add_argument("video", help="Input video path")
    pa.add_argument("-o", "--output", default="out/video_dossier", help="Output directory")
    pa.add_argument("--lang", default=None, help="Output language: zh-CN|zh-TW|en|es|ru|ja")
    pa.add_argument("--cut-sensitivity", type=float, default=0.30, help="Scene cut threshold (default 0.30)")
    pa.add_argument("--min-clip", type=float, default=0.35, help="Minimum clip duration in seconds (default 0.35)")

    pd = sub.add_parser("digest", help="Print token-saving compact summary")
    pd.add_argument("out_dir", help="Analysis directory or analysis_data.json")
    pd.add_argument("--lang", default=None, help="Language: zh-CN|zh-TW|en|es|ru|ja")

    pm = sub.add_parser("merge-audit", help="Fuse audit_notes.json with signal metrics & rebuild reports")
    pm.add_argument("out_dir", help="Analysis directory")
    pm.add_argument("--reviewer", default="agent", help="Reviewer label")
    pm.add_argument("--lang", default=None, help="Language: zh-CN|zh-TW|en|es|ru|ja")

    pw = sub.add_parser("inspect-window", help="Extract dense frame grid + slow-motion MP4 for fast moments")
    pw.add_argument("video", help="Input video path")
    pw.add_argument("-o", "--output", default="out/video_dossier", help="Output directory")
    pw.add_argument("--start", type=float, required=True, help="Start time (seconds)")
    pw.add_argument("--end", type=float, required=True, help="End time (seconds)")
    pw.add_argument("--step", type=float, default=0.1, help="Frame step interval (seconds)")
    pw.add_argument("--speed", type=float, default=0.25, help="Slow-motion speed factor (default 0.25)")

    pas = sub.add_parser("assemble", help="Assemble replacement clips & locally rebuild still/pan-zoom plates")
    pas.add_argument("out_dir", help="Analysis directory")
    pas.add_argument("--sources", default=None, help="Replacement clip JSON (default assembly/sources.json)")
    pas.add_argument("-o", "--output", default=None, help="Output preview MP4 path")

    pp = sub.add_parser("export-pdf", help="Export viewer.html to printable viewer.pdf")
    pp.add_argument("out_dir", help="Analysis directory")

    pc = sub.add_parser("config", help="View or save default preferences")
    pc.add_argument("action", nargs="?", default="show", choices=["show", "set", "log-correction"])
    pc.add_argument("key", nargs="?", default=None)
    pc.add_argument("value", nargs="?", default=None)
    pc.add_argument("--reason", default="")
    return p


def main():
    cmds = {"analyze", "digest", "merge-audit", "inspect-window", "assemble", "export-pdf", "config", "-h", "--help"}
    argv = sys.argv[1:]
    if argv and argv[0] not in cmds and not argv[0].startswith("-"):
        argv = ["analyze"] + argv
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd == "analyze":
        cmd_analyze(args)
    elif args.cmd == "digest":
        cmd_digest(args)
    elif args.cmd == "merge-audit":
        cmd_merge_audit(args)
    elif args.cmd == "inspect-window":
        cmd_inspect_window(args)
    elif args.cmd == "assemble":
        cmd_assemble(args)
    elif args.cmd == "export-pdf":
        cmd_export_pdf(args)
    elif args.cmd == "config":
        cmd_config(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
