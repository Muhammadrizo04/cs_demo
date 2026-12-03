"""Turn HLAE recordings into finished highlight videos (one per clip + a montage).

Usage:
    python render.py [--clips selected_clips.json] [--out output] [--no-montage] [--fps 60]

For every clip in recordings/<id>/ it finds the recorded video and audio.wav, adds a short title,
fades in/out, and encodes with the RTX GPU (h264_nvenc). Then it joins all clips into montage.mp4.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REC_DIR = ROOT / "recordings"
FONT = "C\\:/Windows/Fonts/arialbd.ttf"
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi"}


def ffmpeg_bin():
    exe = shutil.which("ffmpeg") or str(ROOT / "tools" / "hlae" / "ffmpeg" / "bin" / "ffmpeg.exe")
    if not Path(exe).exists() and not shutil.which(exe):
        sys.exit("ffmpeg not found")
    return exe


def probe_duration(ffmpeg, path):
    ffprobe = str(Path(ffmpeg).with_name("ffprobe.exe")) if Path(ffmpeg).exists() else "ffprobe"
    if not Path(ffprobe).exists():
        ffprobe = shutil.which("ffprobe") or ffprobe
    out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return None


def find_recording(clip_id):
    # HLAE appends a take counter to the take name: recordings/<id>0000, <id>0001, ...
    takes = sorted(p for p in REC_DIR.glob(f"{clip_id}*") if p.is_dir())
    if not takes:
        return None, None
    base = takes[-1]  # newest take
    videos = sorted((p for p in base.rglob("*") if p.suffix.lower() in VIDEO_EXT),
                    key=lambda p: p.stat().st_size, reverse=True)
    wavs = sorted(base.rglob("*.wav"), key=lambda p: p.stat().st_size, reverse=True)
    return (videos[0] if videos else None), (wavs[0] if wavs else None)


def esc(text):
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’")


def render_clip(ffmpeg, clip, video, wav, out_path, fps):
    dur = probe_duration(ffmpeg, video) or clip.get("duration_s", 20)
    title = esc(f"{clip['label']}  {clip['player']}")
    sub = esc(f"Round {clip['round']}  |  {', '.join(clip['weapons'])}")
    fade_out = max(0.0, dur - 0.6)
    vf = (
        f"scale=1920:1080:flags=lanczos,fps={fps},"
        f"drawtext=fontfile='{FONT}':text='{title}':fontsize=64:fontcolor=white:"
        f"borderw=4:bordercolor=black@0.8:x=80:y=h-220:enable='between(t,0.3,3.5)',"
        f"drawtext=fontfile='{FONT}':text='{sub}':fontsize=36:fontcolor=white@0.9:"
        f"borderw=3:bordercolor=black@0.8:x=80:y=h-140:enable='between(t,0.3,3.5)',"
        f"fade=t=in:st=0:d=0.4,fade=t=out:st={fade_out:.2f}:d=0.6"
    )
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(video)]
    if wav:
        cmd += ["-i", str(wav)]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    cmd += [
        "-map", "0:v:0", "-map", "1:a:0", "-shortest",
        "-vf", vf,
        "-af", f"aresample=48000,afade=t=in:st=0:d=0.4,afade=t=out:st={fade_out:.2f}:d=0.6",
        "-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-b:v", "14M", "-maxrate", "20M", "-bufsize", "28M",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(out_path),
    ]
    subprocess.run(cmd, check=True)


def concat(ffmpeg, parts, out_path):
    lst = out_path.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(out_path)], check=True)
    lst.unlink()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", default="highlights.json",
                    help="highlights.json (all found clips) or selected_clips.json (last recorded batch)")
    ap.add_argument("--out", default="output")
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--no-montage", action="store_true")
    args = ap.parse_args()

    ffmpeg = ffmpeg_bin()
    clips = json.loads(Path(args.clips).read_text(encoding="utf-8"))
    if isinstance(clips, dict):  # highlights.json format
        clips = clips["highlights"]
    out_dir = Path(args.out)
    out_dir.mkdir(exist_ok=True)

    done = []
    for c in clips:
        video, wav = find_recording(c["id"])
        if not video:
            print(f"  skip {c['id']}: no recording in {REC_DIR / c['id']}")
            continue
        out = out_dir / f"{c['id']}_{c['player']}.mp4".replace(" ", "_")
        print(f"  render {c['id']} ({c['player']} {c['label']}) -> {out}")
        render_clip(ffmpeg, c, video, wav, out, args.fps)
        done.append(out.resolve())

    if not done:
        sys.exit("nothing rendered")
    if not args.no_montage and len(done) > 1:
        montage = out_dir / "montage.mp4"
        concat(ffmpeg, done, montage)
        print(f"montage -> {montage}")
    print(f"done: {len(done)} clip(s) in {out_dir}")


if __name__ == "__main__":
    main()
