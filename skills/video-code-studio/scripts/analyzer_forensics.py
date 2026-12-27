#!/usr/bin/env python3
"""
Video Code Studio — Deterministic Media Forensics, Audio/BPM Probe & Frame Extractor.
Loaded automatically by scripts/video_analyzer.py.
"""

import json
import math
import os
import re
import shutil
import struct
import subprocess
import wave
from collections import Counter

try:
    import numpy as np
    HAS_NUMPY = True
except Exception:
    HAS_NUMPY = False

from analyzer_render import fmt_tc


def run_cmd(cmd):
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def run_cmd_bytes(cmd):
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return proc.returncode, proc.stdout, proc.stderr.decode("utf-8", errors="replace")


def parse_frac(s: str) -> float:
    if not s or s == "0/0":
        return 0.0
    if "/" in s:
        a, b = s.split("/", 1)
        bf = float(b)
        return float(a) / bf if bf else 0.0
    return float(s)


# =========================================================================
# 1. CONTAINER & STREAM INSPECTION
# =========================================================================

def inspect_container(video_path: str) -> dict:
    code, out, err = run_cmd([
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", video_path,
    ])
    if code != 0:
        raise RuntimeError(f"ffprobe failed: {err}")
    data = json.loads(out)
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    v_st = next((s for s in streams if s.get("codec_type") == "video"), {})
    a_st = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = float(fmt.get("duration") or v_st.get("duration") or 0.0)
    fps = parse_frac(v_st.get("avg_frame_rate") or v_st.get("r_frame_rate") or "30/1")
    if fps <= 0:
        fps = 30.0

    tags = {}
    tags.update(fmt.get("tags") or {})
    tags.update(v_st.get("tags") or {})
    blob = json.dumps(tags, ensure_ascii=False).lower()

    reencode_markers = [
        m for m in ["tiktok", "douyin", "bytedance", "wechat", "bilibili", "instagram", "handbrake"]
        if m in blob
    ]
    aigc_markers = [
        f"{k}={v}" for k, v in tags.items()
        if "aigc" in k.lower() or "aigc" in str(v).lower()
    ]
    device_markers = [
        f"{k}={v}" for k, v in tags.items()
        if any(tok in k.lower() or tok in str(v).lower() for tok in ["apple", "iphone", "sony", "canon", "nikon", "dji", "gopro", "xiaomi", "huawei"])
    ]

    width = int(v_st.get("width") or 0)
    height = int(v_st.get("height") or 0)
    black_bar_ratio = 0.0
    if width > 0 and height > 0 and duration > 0.5:
        _, _, cd_err = run_cmd([
            "ffmpeg", "-ss", f"{min(duration * 0.4, max(0.0, duration - 0.5)):.2f}",
            "-i", video_path, "-t", "1.0", "-vf", "cropdetect=24:16:0", "-f", "null", "-",
        ])
        crops = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", cd_err)
        if crops:
            cw, ch, _, _ = [int(x) for x in crops[-1]]
            black_bar_ratio = round(max(0.0, 1.0 - (cw * ch) / max(1, width * height)), 3)

    aspect_key = "portrait" if height > width * 1.1 else ("square" if abs(width - height) <= width * 0.1 else "landscape")
    return {
        "file": os.path.abspath(video_path),
        "filename": os.path.basename(video_path),
        "duration": round(duration, 3),
        "size_bytes": int(fmt.get("size") or 0),
        "bitrate_kbps": round(int(fmt.get("bit_rate") or 0) / 1000, 1),
        "width": width,
        "height": height,
        "aspect_key": aspect_key,
        "fps": round(fps, 3),
        "est_frames": int(round(duration * fps)),
        "video_codec": v_st.get("codec_name") or "unknown",
        "pix_fmt": v_st.get("pix_fmt") or "unknown",
        "has_audio": a_st is not None,
        "audio_codec": a_st.get("codec_name") if a_st else None,
        "audio_rate": int(a_st.get("sample_rate")) if a_st and a_st.get("sample_rate") else None,
        "audio_channels": int(a_st.get("channels")) if a_st and a_st.get("channels") else None,
        "reencoded": len(reencode_markers) > 0,
        "reencode_markers": reencode_markers,
        "aigc_markers": aigc_markers,
        "device_markers": device_markers,
        "black_bar_ratio": black_bar_ratio,
    }


# =========================================================================
# 2. AUDIO PROFILE, TEMPO ESTIMATION & WAVEFORM CHART
# =========================================================================

def inspect_audio(video_path: str, out_dir: str, duration: float, cuts: list) -> dict:
    info = {
        "has_audio": False,
        "mean_db": None,
        "peak_db": None,
        "pauses": [],
        "bpm_est": None,
        "bpm_multiples": [],
        "beat_alignment": None,
        "waveform_img": None,
        "profile_note": "pending_listen",
    }

    _, _, err = run_cmd([
        "ffmpeg", "-v", "info", "-i", video_path,
        "-af", "volumedetect,silencedetect=noise=-35dB:d=0.45", "-f", "null", "-",
    ])
    m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err)
    m_peak = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
    if m_mean:
        info["has_audio"] = True
        info["mean_db"] = float(m_mean.group(1))
    if m_peak:
        info["peak_db"] = float(m_peak.group(1))

    cur_s = None
    for line in err.splitlines():
        ms = re.search(r"silence_start:\s*([\d.]+)", line)
        me = re.search(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)", line)
        if ms:
            cur_s = float(ms.group(1))
        elif me:
            et = float(me.group(1))
            dt = float(me.group(2))
            info["pauses"].append({
                "start": round(cur_s if cur_s is not None else max(0.0, et - dt), 2),
                "end": round(et, 2),
                "dur": round(dt, 2),
            })
            cur_s = None

    if not info["has_audio"]:
        return info

    wave_path = os.path.join(out_dir, "waveform.png")
    c_w, _, _ = run_cmd([
        "ffmpeg", "-y", "-v", "error", "-i", video_path,
        "-filter_complex", "aformat=channel_layouts=mono,showwavespic=s=1600x260:colors=#38bdf8|#0284c7:scale=sqrt",
        "-frames:v", "1", wave_path,
    ])
    if c_w == 0 and os.path.exists(wave_path):
        styled = os.path.join(out_dir, "_wave_bg.png")
        cut_boxes = []
        if duration > 0 and cuts:
            for ct in cuts[:45]:
                cx = max(0, min(1598, int(round((ct / duration) * 1600))))
                cut_boxes.append(f"drawbox=x={cx}:y=0:w=2:h=260:color=#f43f5e@0.78:t=fill")
        fc = "color=c=#0a1120:s=1600x260[bg];[bg][0:v]overlay=0:0"
        if cut_boxes:
            fc += "," + ",".join(cut_boxes)
        c2, _, _ = run_cmd(["ffmpeg", "-y", "-v", "error", "-i", wave_path, "-filter_complex", fc, "-frames:v", "1", styled])
        if c2 == 0 and os.path.exists(styled):
            shutil.move(styled, wave_path)
        info["waveform_img"] = "waveform.png"

    tmp_wav = os.path.join(out_dir, "_tmp_8k.wav")
    c3, _, _ = run_cmd([
        "ffmpeg", "-y", "-v", "error", "-i", video_path,
        "-ac", "1", "-ar", "8000", "-acodec", "pcm_s16le", tmp_wav,
    ])
    if c3 == 0 and os.path.exists(tmp_wav):
        try:
            with wave.open(tmp_wav, "rb") as wf:
                raw = wf.readframes(wf.getnframes())
            n_samp = len(raw) // 2
            if n_samp > 8000:
                if HAS_NUMPY:
                    s_arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                    hop = 160
                    nf = len(s_arr) // hop
                    rms = np.sqrt(np.mean(s_arr[: nf * hop].reshape(nf, hop) ** 2, axis=1) + 1e-12)
                    onset = np.maximum(0.0, np.diff(rms, prepend=rms[0]))
                    onset = onset - np.mean(onset)
                    if np.std(onset) > 1e-5 and len(onset) > 150:
                        scores = []
                        for bpm in range(65, 176):
                            lag = int(round(50.0 * 60.0 / bpm))
                            if lag < len(onset) // 2:
                                corr = float(np.dot(onset[:-lag], onset[lag:]) / (len(onset) - lag))
                                scores.append((corr, bpm))
                        scores.sort(reverse=True)
                        if scores and scores[0][0] > 0:
                            best_bpm = scores[0][1]
                            info["bpm_est"] = best_bpm
                            mults = [best_bpm]
                            if best_bpm * 2 <= 185:
                                mults.append(best_bpm * 2)
                            if best_bpm // 2 >= 60:
                                mults.append(best_bpm // 2)
                            info["bpm_multiples"] = sorted(set(mults))
                            if cuts:
                                period = 60.0 / best_bpm
                                best_align = 0.0
                                for ph in range(10):
                                    off = (ph / 10.0) * period
                                    hits = sum(1 for ct in cuts if min((ct - off) % period, period - ((ct - off) % period)) <= 0.11)
                                    best_align = max(best_align, hits / len(cuts))
                                info["beat_alignment"] = round(best_align, 2)
                    active_ratio = float(np.mean(rms > 0.015))
                    if active_ratio > 0.90 and not info["pauses"]:
                        info["profile_note"] = "continuous_full_mix"
                    elif len(info["pauses"]) >= 2:
                        info["profile_note"] = f"speech_cadence_pauses({len(info['pauses'])})"
                    else:
                        info["profile_note"] = "mixed_bed_or_ambience"
                else:
                    vals = struct.unpack(f"<{n_samp}h", raw)
                    hop = 400
                    rms_l = [math.sqrt(sum(v * v for v in vals[i : i + hop]) / hop) / 32768.0 for i in range(0, n_samp - hop, hop)]
                    active_ratio = sum(1 for r in rms_l if r > 0.015) / max(1, len(rms_l))
                    info["profile_note"] = "continuous_full_mix" if active_ratio > 0.9 else "dynamic_mix"
        finally:
            if os.path.exists(tmp_wav):
                os.remove(tmp_wav)
    return info


# =========================================================================
# 3. CUT DETECTION & PER-CLIP SIGNAL METRICS
# =========================================================================

def find_cuts(video_path: str, duration: float, sensitivity: float = 0.30, min_clip_sec: float = 0.35):
    _, _, err = run_cmd([
        "ffmpeg", "-i", video_path,
        "-filter:v", f"select='gt(scene,{sensitivity})',showinfo", "-f", "null", "-",
    ])
    raw_t = [float(m.group(1)) for m in re.finditer(r"pts_time:([\d.]+)", err)]
    cuts = []
    for t in sorted(raw_t):
        if min_clip_sec <= t <= max(0.0, duration - min_clip_sec):
            if not cuts or (t - cuts[-1]) >= min_clip_sec:
                cuts.append(round(t, 3))

    pts = [0.0] + cuts + [round(duration, 3)]
    clips = []
    for idx in range(len(pts) - 1):
        s, e = pts[idx], pts[idx + 1]
        if e - s < 0.08:
            continue
        clips.append({"id": len(clips) + 1, "start": round(s, 3), "end": round(e, 3), "dur": round(e - s, 3)})
    if not clips and duration > 0:
        clips.append({"id": 1, "start": 0.0, "end": round(duration, 3), "dur": round(duration, 3)})
    return cuts, clips


def measure_delta_curve(video_path: str, duration: float) -> str:
    if duration <= 0:
        return ""
    w, h = 64, 36
    code, raw, _ = run_cmd_bytes([
        "ffmpeg", "-v", "error", "-i", video_path,
        "-vf", f"fps=2,scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ])
    fsz = w * h * 3
    if code != 0 or len(raw) < fsz * 2:
        return ""
    n = len(raw) // fsz
    if HAS_NUMPY:
        arr = np.frombuffer(raw[: n * fsz], dtype=np.uint8).reshape(n, fsz).astype(np.float32)
        diffs = np.mean(np.abs(np.diff(arr, axis=0)), axis=1)
        return "".join(str(min(9, int(round(d / 7.5)))) for d in diffs)
    out = []
    for i in range(1, n):
        f0 = raw[(i - 1) * fsz : i * fsz]
        f1 = raw[i * fsz : (i + 1) * fsz]
        d = sum(abs(a - b) for a, b in zip(f0[::6], f1[::6])) / (fsz / 6)
        out.append(str(min(9, int(round(d / 7.5)))))
    return "".join(out)


def measure_clip_signals(video_path: str, clip: dict, meta: dict) -> dict:
    s = clip["start"]
    win = min(clip["dur"], 2.5)
    w, h = 128, 72
    fsz = w * h * 3
    sfps = min(30.0, max(12.0, meta["fps"]))
    code, raw, _ = run_cmd_bytes([
        "ffmpeg", "-v", "error", "-ss", f"{s:.3f}", "-t", f"{max(0.2, win):.3f}", "-i", video_path,
        "-vf", f"fps={sfps:.2f},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ])
    m = {
        "sampled_frames": 0, "dup_ratio": 0.0, "mean_delta": 0.0,
        "palette_count": 0, "flatness": 0.0, "dark_share": 0.0, "bright_ui_share": 0.0, "swatches": [],
    }
    if code == 0 and len(raw) >= fsz:
        n = len(raw) // fsz
        m["sampled_frames"] = n
        if HAS_NUMPY:
            fr = np.frombuffer(raw[: n * fsz], dtype=np.uint8).reshape(n, h, w, 3)
            if n >= 2:
                d = np.mean(np.abs(fr[1:].astype(np.float32) - fr[:-1].astype(np.float32)), axis=(1, 2, 3))
                m["mean_delta"] = round(float(np.mean(d)), 2)
                m["dup_ratio"] = round(float(np.mean(d < 0.85)), 3)
            mid = fr[n // 2]
            q = (mid >> 4).astype(np.int32)
            packed = (q[:, :, 0] << 8) | (q[:, :, 1] << 4) | q[:, :, 2]
            uniq, cnts = np.unique(packed, return_counts=True)
            m["palette_count"] = int(len(uniq))
            top = np.argsort(-cnts)[:5]
            m["swatches"] = [f"#{((int(uniq[i])>>8)&0xF)*17:02x}{((int(uniq[i])>>4)&0xF)*17:02x}{(int(uniq[i])&0xF)*17:02x}" for i in top]
            gx = np.mean(np.abs(mid[:, 1:, :].astype(np.float32) - mid[:, :-1, :].astype(np.float32)), axis=2)
            gy = np.mean(np.abs(mid[1:, :, :].astype(np.float32) - mid[:-1, :, :].astype(np.float32)), axis=2)
            m["flatness"] = round(float(0.5 * (np.mean(gx < 3.5) + np.mean(gy < 3.5))), 3)
            lum = 0.299 * mid[:, :, 0] + 0.587 * mid[:, :, 1] + 0.114 * mid[:, :, 2]
            m["dark_share"] = round(float(np.mean(lum < 32)), 3)
            m["bright_ui_share"] = round(float(np.mean(lum > 225)), 3)
        else:
            mid_off = (n // 2) * fsz
            mb = raw[mid_off : mid_off + fsz]
            cc = Counter()
            dk = br = 0
            tot = w * h
            for i in range(0, fsz, 3):
                r, g, b = mb[i], mb[i + 1], mb[i + 2]
                cc[((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4)] += 1
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                if lum < 32:
                    dk += 1
                elif lum > 225:
                    br += 1
            m["palette_count"] = len(cc)
            m["dark_share"] = round(dk / tot, 3)
            m["bright_ui_share"] = round(br / tot, 3)
            m["swatches"] = [f"#{((k>>8)&0xF)*17:02x}{((k>>4)&0xF)*17:02x}{(k&0xF)*17:02x}" for k, _ in cc.most_common(5)]

    clues = []
    src = "camera_live"
    alt = "gen_video"
    conf = 0.40
    needs_audit = True

    dup = m["dup_ratio"]
    pcol = m["palette_count"]
    flat = m["flatness"]

    if dup >= 0.85 and m["sampled_frames"] >= 5:
        if pcol < 75 and flat > 0.65:
            src, alt, conf = "procedural_code", "still_plate", 0.72
            clues.append(f"dup={dup:.0%}, palette={pcol}, flatness={flat:.0%} -> static code card")
        else:
            src, alt, conf = "still_plate", "pan_zoom_plate", 0.78
            clues.append(f"dup={dup:.0%} (>=85%) -> still hold plate")
    elif m["bright_ui_share"] > 0.45 and flat > 0.60 and pcol < 140:
        src, alt, conf = "ui_recording", "procedural_code", 0.65
        clues.append(f"bright_ui={m['bright_ui_share']:.0%}, flatness={flat:.0%} -> likely UI/screen capture")
    elif flat > 0.68 and pcol < 85:
        src, alt, conf = "procedural_code", "cel_2d", 0.68
        clues.append(f"low_palette={pcol}, flatness={flat:.0%} -> vector/code or 2D animation")
    elif 28.5 <= meta["fps"] <= 31.5 and 0.14 <= dup <= 0.28 and m["sampled_frames"] >= 10:
        src, alt, conf = "gen_video", "licensed_cinema", 0.58
        clues.append(f"30fps timeline with {dup:.0%} duplicate cadence (24->30 pull-up signature)")
        if meta["aigc_markers"]:
            conf = 0.72
            clues.append("container contains AIGC tag")
    else:
        if meta["aigc_markers"]:
            src, alt, conf = "gen_video", "camera_live", 0.56
            clues.append("container declares AIGC tag (visual check required per clip)")
        elif meta["device_markers"] and meta["fps"] >= 48:
            src, alt, conf = "camera_live", "procedural_code", 0.64
            clues.append(f"native high fps ({meta['fps']}fps) + camera metadata")
        elif meta["black_bar_ratio"] > 0.18:
            src, alt, conf = "licensed_cinema", "gen_video", 0.48
            clues.append(f"letterbox area {meta['black_bar_ratio']:.0%} -> widescreen cinema hint")
        else:
            src, alt, conf = "camera_live", "gen_video", 0.42
            clues.append("pixel statistics alone cannot separate camera vs generative video; flagged for visual audit")

    if meta["reencoded"]:
        clues.append("re-encode markers present; texture-noise evidence down-weighted")

    return {
        "metrics": m,
        "estimate": {
            "source": src,
            "confidence": round(conf, 2),
            "secondary": alt,
            "origin": "signal_probe",
            "needs_visual_audit": needs_audit,
            "clues": clues,
        },
    }


# =========================================================================
# 4. FRAME EXTRACTION, CONTACT SHEET & SLOW-MOTION WINDOW INSPECTOR
# =========================================================================

def extract_clip_frames(video_path: str, clip: dict, frames_dir: str) -> dict:
    s, e = clip["start"], clip["end"]
    dur = max(0.05, e - s)
    t1 = min(e, s + min(0.10, dur * 0.12))
    t2 = s + dur * 0.50
    t3 = max(s, e - min(0.10, dur * 0.12))
    cid = f"{clip['id']:03d}"

    in_p = os.path.join(frames_dir, f"clip_{cid}_in.jpg")
    mid_p = os.path.join(frames_dir, f"_tmp_{cid}_mid.jpg")
    out_p = os.path.join(frames_dir, f"clip_{cid}_out.jpg")
    tri_p = os.path.join(frames_dir, f"clip_{cid}_tri.jpg")

    for ts, dst, sw in [(t1, in_p, 720), (t2, mid_p, 480), (t3, out_p, 720)]:
        run_cmd(["ffmpeg", "-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", video_path, "-frames:v", "1", "-vf", f"scale={sw}:-2", "-q:v", "3", dst])

    if all(os.path.exists(p) for p in [in_p, mid_p, out_p]):
        run_cmd([
            "ffmpeg", "-y", "-v", "error", "-i", in_p, "-i", mid_p, "-i", out_p,
            "-filter_complex", "[0:v]scale=480:-2[a];[1:v]scale=480:-2[b];[2:v]scale=480:-2[c];[a][b][c]hstack=inputs=3",
            "-q:v", "3", tri_p,
        ])
    elif os.path.exists(in_p):
        shutil.copy2(in_p, tri_p)
    if os.path.exists(mid_p):
        os.remove(mid_p)

    return {"tri": f"frames/clip_{cid}_tri.jpg", "in": f"frames/clip_{cid}_in.jpg", "out": f"frames/clip_{cid}_out.jpg"}


def render_contact_sheet(video_path: str, duration: float, out_jpg: str, max_tiles: int = 20):
    n = min(max_tiles, max(6, int(math.ceil(duration / 1.5))))
    cols = 4
    rows = int(math.ceil(n / cols))
    fps_s = max(0.1, n / max(0.5, duration))
    run_cmd([
        "ffmpeg", "-y", "-v", "error", "-i", video_path,
        "-vf", f"fps={fps_s:.4f},scale=420:-2,tile={cols}x{rows}", "-frames:v", "1", "-q:v", "3", out_jpg,
    ])


def export_inspection_window(video_path: str, out_dir: str, start_s: float, end_s: float, step_s: float = 0.1, speed: float = 0.25):
    wdir = os.path.join(out_dir, "window_clips")
    os.makedirs(wdir, exist_ok=True)
    dur = max(0.15, end_s - start_s)
    cnt = max(2, min(25, int(math.ceil(dur / max(0.03, step_s)))))
    cols = min(5, cnt)
    rows = int(math.ceil(cnt / cols))
    fps_v = cnt / dur
    tag = f"{start_s:.1f}s_{end_s:.1f}s".replace(".", "p")
    grid_jpg = os.path.join(wdir, f"win_{tag}_grid.jpg")
    slow_mp4 = os.path.join(wdir, f"win_{tag}_slow.mp4")

    run_cmd([
        "ffmpeg", "-y", "-v", "error", "-ss", f"{start_s:.3f}", "-t", f"{dur:.3f}", "-i", video_path,
        "-vf", f"fps={fps_v:.4f},scale=384:-2,tile={cols}x{rows}", "-frames:v", "1", "-q:v", "2", grid_jpg,
    ])
    pts_mult = 1.0 / max(0.1, min(1.0, speed))
    run_cmd([
        "ffmpeg", "-y", "-v", "error", "-ss", f"{start_s:.3f}", "-t", f"{dur:.3f}", "-i", video_path,
        "-filter:v", f"setpts={pts_mult:.2f}*PTS",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "18",
        "-movflags", "+faststart", slow_mp4,
    ])

    adir = os.path.join(out_dir, "analysis")
    os.makedirs(adir, exist_ok=True)
    h_md = os.path.join(adir, "highlights.md")
    hdr = "# 局部高速瞬间四阶段解析（Highlights & Slow-Motion）\n\n"
    prev = open(h_md, encoding="utf-8").read() if os.path.exists(h_md) else hdr
    entry = (
        f"## 窗口 `{fmt_tc(start_s)}–{fmt_tc(end_s)}`（步长 `{step_s}s` / 慢放 `{speed}x`）\n\n"
        f"- **高密帧网格**：`window_clips/{os.path.basename(grid_jpg)}`\n"
        f"- **慢放解析片**：`window_clips/{os.path.basename(slow_mp4)}`\n"
        f"- **四阶段定位（待视觉补填）**：\n"
        f"  1. `触发前基线`：`<时间点 + 画面初始状态>`\n"
        f"  2. `关键微动作`：`<时间点 + 触发动作或切变帧>`\n"
        f"  3. `状态跃变帧`：`<时间点 + 变化实际发生的精确时刻>`\n"
        f"  4. `结果与反应`：`<时间点 + 揭示与声画卡点>`\n\n"
    )
    with open(h_md, "w", encoding="utf-8") as f:
        f.write(prev + entry)
    return grid_jpg, slow_mp4, h_md
