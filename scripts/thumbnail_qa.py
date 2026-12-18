#!/usr/bin/env python3
"""Reject thumbnail assets that are malformed, blank, or obviously overlong."""
from __future__ import annotations
import argparse, json, subprocess
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
FFPROBE = ROOT / ".venv/bin/ffprobe"
def probe(path):
    p=subprocess.run([str(FFPROBE),"-v","error","-select_streams","v:0","-show_entries","stream=width,height","-of","json",str(path)],capture_output=True,text=True,check=True)
    return json.loads(p.stdout)["streams"][0]
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--youtube",type=Path,required=True); ap.add_argument("--instagram",type=Path,required=True); ap.add_argument("--title",required=True); a=ap.parse_args(); issues=[]
    for path,w,h in [(a.youtube,1280,720),(a.instagram,1080,1920)]:
        if not path.is_file(): issues.append(f"missing {path}"); continue
        if path.stat().st_size < 20_000: issues.append(f"suspiciously small {path.name}")
        try:
            d=probe(path)
            if (d.get("width"),d.get("height")) != (w,h): issues.append(f"{path.name} must be {w}x{h}, got {d}")
        except Exception as e: issues.append(f"cannot inspect {path.name}: {e}")
    words=a.title.split(); lines=[]; line=""
    for word in words:
        if len(line)+len(word)+1>28 and line: lines.append(line); line=word
        else: line=(line+" "+word).strip()
    if line: lines.append(line)
    if len(lines)>3: issues.append("title needs more than 3 lines; shorten the title/hook")
    result={"ok":not issues,"issues":issues,"title_lines":lines}
    print(json.dumps(result,indent=2)); raise SystemExit(0 if not issues else 1)
if __name__=="__main__": main()
