#!/usr/bin/env python3
"""Turn a horizontal Twitch clip into a dynamic 9:16 TikTok edit.

Layout : streamer facecam on top, gameplay at the bottom.
Edit   : hook (strongest moment) first + big title, flash/whoosh transition,
         then the full clip with punch-in zooms, hard zoom "cuts" and
         subtitles only on the strong moments.

Usage: python3 make_tiktok.py config.json
See configs/*.json for an example config.
"""
import json
import math
import os
import subprocess
import sys
import tempfile

W, H = 1080, 1920
FPS = 30


def zoom_expr(events, cuts, base=1.0, drift=False):
    """Zoom factor as an ffmpeg expression of t (seconds, segment-local).

    events: list of [time, strength] -> punch-in that decays quickly.
    cuts:   list of [time, zoom]     -> hard zoom level change (jump-cut feel).
    drift:  slow breathing zoom to keep static shots alive (off by default).
    """
    level = str(base)
    for t, z in sorted(cuts):
        level = f"if(gte(t,{t}),{z},{level})"
    punches = "".join(
        f"+{s}*if(gte(t,{t}),exp(-(t-{t})*2.2)*min(1,(t-{t})*10),0)"
        for t, s in events
    )
    drift_e = "+0.012*sin(t*0.9)" if drift else ""
    return f"({level}{punches}{drift_e})"


def panel(src_label, out_label, box, ow, oh, zexpr):
    """Crop box from source, scale to ow x oh, apply animated zoom."""
    x, y, w, h = box
    return (
        f"[{src_label}]crop={w}:{h}:{x}:{y},scale={ow}:{oh},"
        f"scale=w='trunc({ow}*{zexpr}/2)*2':h='trunc({oh}*{zexpr}/2)*2':eval=frame,"
        f"crop={ow}:{oh}:(iw-{ow})/2:(ih-{oh})/2,setsar=1[{out_label}]"
    )


def lin_expr(keys, offset):
    """Piecewise-linear ffmpeg expression from [[src_time, value], ...].

    offset: source time at segment t=0 (so segment-local t maps to t+offset).
    """
    keys = sorted(keys)
    T = f"(t+{offset})"
    expr = str(keys[-1][1])
    for (t0, v0), (t1, v1) in reversed(list(zip(keys, keys[1:]))):
        seg = f"({v0}+({v1}-{v0})*({T}-{t0})/({t1}-{t0}))"
        expr = f"if(lt({T},{t1}),{seg},{expr})"
    return f"if(lt({T},{keys[0][0]}),{keys[0][1]},{expr})"


def irl_segment(src_label, out_label, cfg, offset, zexpr):
    """IRL layout: 3:4 tracking crop over a blurred full-frame background."""
    cw, ch = cfg.get("irl_crop", [810, 1080])
    ph = int(W * ch / cw) // 2 * 2
    py = (H - ph) // 2
    x = lin_expr(cfg["crop_x"], offset)
    return [
        f"[{src_label}]split[{out_label}_s1][{out_label}_s2]",
        f"[{out_label}_s1]scale={W}:{H}:force_original_aspect_ratio=increase,"
        f"crop={W}:{H},boxblur=28:2,eq=brightness=-0.12[{out_label}_bg]",
        f"[{out_label}_s2]crop={cw}:{ch}:x='max(0,min(iw-{cw},{x}-{cw}/2))':y=0,"
        f"scale={W}:{ph},"
        f"scale=w='trunc({W}*{zexpr}/2)*2':h='trunc({ph}*{zexpr}/2)*2':eval=frame,"
        f"crop={W}:{ph}:(iw-{W})/2:(ih-{ph})/2,setsar=1[{out_label}_fg]",
        f"[{out_label}_bg][{out_label}_fg]overlay=0:{py},setsar=1[{out_label}]",
    ]


def ass_time(t):
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def build_ass(cfg, hook_len, path):
    if cfg.get("layout") == "irl":
        title_y = cfg.get("title_y", 330)
        sub_y = cfg.get("sub_y", 1480)
    else:
        cam_h = cfg["cam_height"]
        title_y = cfg.get("title_y", cam_h)
        sub_y = cfg.get("sub_y", cam_h + 40)  # just under the facecam seam
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {W}",
        f"PlayResY: {H}",
        "WrapStyle: 0",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Sub,Luckiest Guy,92,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,"
        "100,100,2,0,1,9,4,8,60,60,0,1",
        "Style: Title,Anton,150,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,"
        "100,100,1,0,1,10,5,5,50,50,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    pop = r"{\fscx60\fscy60\t(0,90,\fscx112\fscy112)\t(90,170,\fscx100\fscy100)}"

    # hook title
    t = cfg["hook"]["title"]
    lines.append(
        f"Dialogue: 1,{ass_time(0.05)},{ass_time(hook_len)},Title,,0,0,0,,"
        f"{{\\pos({W // 2},{title_y})}}" + pop + t
    )
    for c in cfg.get("hook", {}).get("captions", []):
        lines.append(
            f"Dialogue: 0,{ass_time(c['start'])},{ass_time(c['end'])},Sub,,0,0,0,,"
            f"{{\\pos({W // 2},{H - 380})}}" + pop + c["text"]
        )
    # strong-moment subtitles (times are source times -> shift)
    c0 = cfg["clip"]["start"]
    for c in cfg["captions"]:
        st = c["start"] - c0 + hook_len
        en = c["end"] - c0 + hook_len
        lines.append(
            f"Dialogue: 0,{ass_time(st)},{ass_time(en)},Sub,,0,0,0,,"
            f"{{\\pos({W // 2},{sub_y})}}" + pop + c["text"]
        )
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    cfg = json.load(open(sys.argv[1], encoding="utf-8"))
    src = cfg["source"]
    out = cfg["output"]
    irl = cfg.get("layout") == "irl"
    cam_h = cfg.get("cam_height", 0)
    game_h = H - cam_h
    hs, he = cfg["hook"]["start"], cfg["hook"]["end"]
    cs, ce = cfg["clip"]["start"], cfg["clip"]["end"]
    hook_len = he - hs
    flash = 0.12

    tmp = tempfile.mkdtemp()
    ass = os.path.join(tmp, "subs.ass")
    build_ass(cfg, hook_len, ass)

    # zoom curves (segment-local time)
    drift = cfg.get("drift", False)
    hook_zoom = cfg["hook"].get("zoom", 1.1)  # static zoom on the hook
    hook_punch = cfg["hook"].get("punch", [])  # optional [[t, strength]]
    hz_game = zoom_expr(hook_punch, [], base=hook_zoom)
    hz_cam = zoom_expr([[t, s * 0.8] for t, s in hook_punch], [], base=1.0)
    shift = lambda lst: [[t - cs, v] for t, v in lst]
    mz_game = zoom_expr(
        shift(cfg.get("zoom_events", [])), shift(cfg.get("zoom_cuts", [])), drift=drift
    )
    mz_cam = zoom_expr(
        [[t - cs, v * 0.8] for t, v in cfg.get("zoom_events", [])],
        shift(cfg.get("cam_zoom_cuts", [])),
        drift=drift,
    )

    if irl:
        video = [
            f"[0:v]fps={FPS},split=2[a][c]",
            f"[a]trim={hs}:{he},setpts=PTS-STARTPTS[hs0]",
            f"[c]trim={cs}:{ce},setpts=PTS-STARTPTS[ms0]",
            *irl_segment("hs0", "hirl", cfg, hs, hz_game),
            *irl_segment("ms0", "mirl", cfg, cs, mz_game),
            "[hirl]eq=contrast=1.08:saturation=1.25[hookv]",
            "[mirl]null[mainv]",
        ]
        seam = ""
    else:
        cam, game = cfg["cam_box"], cfg["game_box"]
        video = [
            f"[0:v]fps={FPS},split=4[a][b][c][d]",
            f"[a]trim={hs}:{he},setpts=PTS-STARTPTS[hcs]",
            f"[b]trim={hs}:{he},setpts=PTS-STARTPTS[hgs]",
            f"[c]trim={cs}:{ce},setpts=PTS-STARTPTS[mcs]",
            f"[d]trim={cs}:{ce},setpts=PTS-STARTPTS[mgs]",
            panel("hcs", "hcam", cam, W, cam_h, hz_cam),
            panel("hgs", "hgame", game, W, game_h, hz_game),
            panel("mcs", "mcam", cam, W, cam_h, mz_cam),
            panel("mgs", "mgame", game, W, game_h, mz_game),
            # hook: slight contrast/saturation boost to feel "hot"
            "[hcam][hgame]vstack,eq=contrast=1.08:saturation=1.25[hookv]",
            "[mcam][mgame]vstack[mainv]",
        ]
        # seam line between panels
        seam = f"drawbox=x=0:y={cam_h - 3}:w=iw:h=6:color=black@0.9:t=fill,"
    fc = video + [
        "[hookv][mainv]concat=n=2:v=1:a=0[cat]",
        # white flash on the hook->clip cut
        f"[cat]drawbox=x=0:y=0:w=iw:h=ih:color=white@0.85:t=fill:"
        f"enable='between(t,{hook_len - 0.02},{hook_len + flash})',"
        f"{seam}ass='{ass}',format=yuv420p[v]",
        # audio
        f"[0:a]atrim={hs}:{he},asetpts=PTS-STARTPTS,afade=t=out:st={hook_len - 0.08}:d=0.08[ha]",
        f"[0:a]atrim={cs}:{ce},asetpts=PTS-STARTPTS,afade=t=in:d=0.05[ma]",
        "[ha][ma]concat=n=2:v=0:a=1[aa]",
        # synthetic whoosh on the transition
        "anoisesrc=d=0.5:c=pink:a=0.6,highpass=f=500,lowpass=f=5000,"
        "afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.2,volume=0.5,"
        f"adelay={int((hook_len - 0.3) * 1000)}|{int((hook_len - 0.3) * 1000)},"
        "aformat=channel_layouts=stereo[wh]",
        "[aa]aformat=channel_layouts=stereo[aa2]",
        "[aa2][wh]amix=inputs=2:duration=first:normalize=0,"
        "loudnorm=I=-14:TP=-1.5:LRA=11[a]",
    ]
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-stats", "-i", src,
        "-filter_complex", ";".join(fc),
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", out,
    ]
    subprocess.run(cmd, check=True)
    print("OK ->", out)


if __name__ == "__main__":
    main()
