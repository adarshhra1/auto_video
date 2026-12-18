#!/usr/bin/env python3
"""Local review queue for rendered YouTube videos."""
from __future__ import annotations

import argparse, json, mimetypes, threading, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ICLOUD = Path("/Users/adarsh/Library/Mobile Documents/com~apple~CloudDocs/check_video")

def now(): return datetime.now(timezone.utc).isoformat()
def review_path(slug): return ROOT / "work" / slug / "youtube_review.json"

def items():
    for meta_path in sorted((ROOT / "work").glob("*/metadata.json")):
        meta = json.loads(meta_path.read_text())
        if meta.get("platform") not in {"youtube", "instagram"}: continue
        slug = meta_path.parent.name
        video = ROOT / "output" / f"{slug}.mp4"
        if not video.exists(): continue
        rp = review_path(slug)
        review = json.loads(rp.read_text()) if rp.exists() else {"status": "pending", "comments": []}
        yield {"slug": slug, "meta": meta, "video": video, "review": review}

def save(slug, status=None, comment=None):
    rp = review_path(slug)
    data = json.loads(rp.read_text()) if rp.exists() else {"status": "pending", "comments": []}
    if status: data["status"] = status
    if comment: data.setdefault("comments", []).append({"text": comment, "at": now()})
    data["updated_at"] = now()
    rp.write_text(json.dumps(data, indent=2), encoding="utf-8")

def export_review(slug, dest):
    found = next((x for x in items() if x["slug"] == slug), None)
    if not found: raise SystemExit(f"No rendered YouTube video found for {slug}")
    dest.mkdir(parents=True, exist_ok=True)
    m, r = found["meta"], found["review"]
    feedback = "\n".join(f"- {c['text']} ({c['at']})" for c in r.get("comments", [])) or "- Add requested fixes here"
    platform = m.get("platform", "youtube")
    text = f'''# {platform.title()} Review: {slug}

## Approval

Status: {r.get("status", "pending").upper()}

To approve this exact video for upload, change the line above to:

Status: APPROVED

Use `Status: CHANGES_REQUESTED` and add feedback below if it needs revisions.

## Video

- File: `{found["video"].name}`
- Title/Hook: {m.get("title", m.get("cover_text", ""))}
- Thumbnail: Add or replace a thumbnail beside this file and note its filename here.

## Description

{m.get("description", m.get("caption", ""))}

## Feedback

{feedback}
'''
    index = dest / "YOUTUBE_REVIEW.md"
    existing = index.read_text(encoding="utf-8") if index.exists() else "# YouTube Review Queue\n\n"
    heading = f"## Video: {slug}"
    if heading in existing:
        start = existing.index(heading); next_heading = existing.find("\n## Video:", start + len(heading))
        existing = existing[:start] + text.replace(f"# YouTube Review: {slug}", heading).strip() + "\n\n" + (existing[next_heading + 1:] if next_heading >= 0 else "")
    else:
        existing += text.replace(f"# YouTube Review: {slug}", heading).strip() + "\n\n"
    index.write_text(existing, encoding="utf-8")
    import shutil
    shutil.copy2(found["video"], dest / found["video"].name)
    print(f"Updated review queue: {index}")

def page():
    cards = []
    for x in items():
        m, r = x["meta"], x["review"]
        comments = "".join(f"<li>{c['text']} <small>{c['at']}</small></li>" for c in r.get("comments", []))
        cards.append(f'''<article><h2>{m.get("title", x["slug"])} <small>{r.get("status", "pending")}</small></h2>
        <video controls preload="metadata" src="/video/{x["slug"]}"></video>
        <p><b>Description:</b> {m.get("description", "")[:500]}</p>
        <form method="post" action="/review/{x["slug"]}"><input type="hidden" name="status" value="approved"><button>Approve for upload</button></form>
        <form method="post" action="/review/{x["slug"]}"><input name="comment" placeholder="What needs fixing?"><button>Save comment / request changes</button></form>
        <ul>{comments}</ul></article>''')
    return """<!doctype html><meta name=viewport content='width=device-width'><title>YouTube review queue</title><style>body{font:16px system-ui;max-width:900px;margin:auto;padding:20px;background:#f5f5f5}article{background:white;padding:18px;margin:18px 0;border-radius:10px}video{width:100%;max-height:70vh;background:#111}input{padding:10px;width:65%}button{padding:10px;margin:4px}small{color:#777}</style><h1>YouTube review queue</h1><p>Watch each render, inspect its title and description, then approve only when ready.</p>""" + "".join(cards)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        p = urllib.parse.urlparse(self.path).path
        if p == "/": return self.send_html(page())
        if p.startswith("/video/"):
            path = ROOT / "output" / (p.removeprefix("/video/") + ".mp4")
            if not path.exists(): return self.send_error(404)
            data = path.read_bytes(); self.send_response(200); self.send_header("Content-Type", "video/mp4"); self.send_header("Content-Length", len(data)); self.end_headers(); self.wfile.write(data); return
        self.send_error(404)
    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if not p.startswith("/review/"): return self.send_error(404)
        slug = p.removeprefix("/review/"); n = int(self.headers.get("Content-Length", 0)); form = urllib.parse.parse_qs(self.rfile.read(n).decode())
        save(slug, form.get("status", [None])[0], form.get("comment", [None])[0])
        self.send_response(303); self.send_header("Location", "/"); self.end_headers()
    def send_html(self, html):
        data = html.encode(); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", len(data)); self.end_headers(); self.wfile.write(data)
    def log_message(self, *_): pass

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    sub.add_parser("list")
    e = sub.add_parser("export"); e.add_argument("slug"); e.add_argument("--icloud-dir", type=Path, default=DEFAULT_ICLOUD)
    a = sub.add_parser("approve"); a.add_argument("slug")
    c = sub.add_parser("comment"); c.add_argument("slug"); c.add_argument("text")
    args = ap.parse_args()
    if args.cmd == "export": export_review(args.slug, args.icloud_dir)
    elif args.cmd == "serve":
        server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler); print("Review queue: http://127.0.0.1:8765"); server.serve_forever()
    elif args.cmd == "list": print(json.dumps([{"slug":x["slug"], "title":x["meta"].get("title"), "status":x["review"].get("status", "pending")} for x in items()], indent=2))
    elif args.cmd == "approve": save(args.slug, "approved"); print(f"Approved {args.slug}")
    else: save(args.slug, "changes_requested", args.text); print(f"Comment saved for {args.slug}")

if __name__ == "__main__": main()
