#!/usr/bin/env python3
"""Create frame-based thumbnails and covers from a rendered video."""
from __future__ import annotations
import argparse, json, subprocess
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
FFMPEG = ROOT / ".venv/bin/ffmpeg"; FFPROBE = ROOT / ".venv/bin/ffprobe"
def run(cmd): return subprocess.run(cmd, cwd=ROOT, check=True, text=True, capture_output=True)
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--video",type=Path,required=True); ap.add_argument("--title",required=True); ap.add_argument("--out-dir",type=Path,required=True); a=ap.parse_args(); a.out_dir.mkdir(parents=True,exist_ok=True)
    duration=float(run([str(FFPROBE),"-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",str(a.video)]).stdout.strip()); at=max(.2,min(duration*.15,max(.2,duration-.2)))
    words=a.title.split(); lines=[]; line=""
    for word in words:
        if len(line)+len(word)+1>28 and line: lines.append(line); line=word
        else: line=(line+" "+word).strip()
    if line: lines.append(line)
    title_file=a.out_dir/"thumbnail_title.txt"; title_file.write_text("\n".join(lines[:3]),encoding="utf-8")
    font="/System/Library/Fonts/Supplemental/Arial Bold.ttf" if Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf").exists() else "/System/Library/Fonts/Arial.ttf"
    overlay=f"drawtext=fontfile='{font}':textfile='{title_file}':fontcolor=white:fontsize=52:line_spacing=8:box=1:boxcolor=black@0.72:boxborderw=22:x=54:y=54"
    yt=a.out_dir/"youtube_thumbnail.jpg"; ig=a.out_dir/"instagram_cover.jpg"
    run([str(FFMPEG),"-y","-ss",str(at),"-i",str(a.video),"-frames:v","1","-vf",f"scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,{overlay}","-q:v","2",str(yt)])
    run([str(FFMPEG),"-y","-ss",str(at),"-i",str(a.video),"-frames:v","1","-vf",f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,{overlay}","-q:v","2",str(ig)])
    title_file.unlink(missing_ok=True); print(json.dumps({"ok":True,"youtube_thumbnail":str(yt),"instagram_cover":str(ig),"frame_s":round(at,2)},indent=2))
if __name__=="__main__": main()
