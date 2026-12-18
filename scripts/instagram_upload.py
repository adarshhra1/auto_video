#!/usr/bin/env python3
"""Publish an approved Instagram Reel through Meta's Instagram Graph API."""
from __future__ import annotations
import argparse, json, os, time, urllib.parse, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def post(url, values):
    data = urllib.parse.urlencode(values).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r: return json.loads(r.read())

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video-url", required=True, help="Public HTTPS URL reachable by Meta; iCloud/local paths are not accepted")
    ap.add_argument("--metadata", type=Path, required=True)
    ap.add_argument("--instagram-user-id", default=os.getenv("INSTAGRAM_USER_ID"))
    ap.add_argument("--access-token", default=os.getenv("INSTAGRAM_ACCESS_TOKEN"))
    ap.add_argument("--api-version", default=os.getenv("META_GRAPH_API_VERSION", "v27.0"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    meta = json.loads(args.metadata.read_text(encoding="utf-8")); slug = args.metadata.parent.name
    if meta.get("platform") != "instagram": raise SystemExit("Metadata must be generated with --platform instagram")
    review = args.metadata.parent / "youtube_review.json"; cloud = Path(os.getenv("ICLOUD_REVIEW_DIR", "/Users/adarsh/Library/Mobile Documents/com~apple~CloudDocs/check_video")) / "YOUTUBE_REVIEW.md"
    if cloud.exists():
        section = cloud.read_text(encoding="utf-8").split(f"## Video: {slug}", 1)[1] if f"## Video: {slug}" in cloud.read_text(encoding="utf-8") else ""
        section = section.split("\n## Video:", 1)[0]
        status = next((x.split(":", 1)[1].strip().lower() for x in section.splitlines() if x.lower().startswith("status:")), "pending")
        review.write_text(json.dumps({"status": status}, indent=2), encoding="utf-8")
    if not review.exists() or json.loads(review.read_text()).get("status") != "approved": raise SystemExit("Instagram Reel is not approved in YOUTUBE_REVIEW.md")
    if not args.video_url.startswith("https://"): raise SystemExit("--video-url must be a public HTTPS URL")
    plan = {"platform":"instagram", "slug":slug, "video_url":args.video_url, "caption":meta.get("caption", "")}
    if args.dry_run: print(json.dumps({"ok":True,"dry_run":True,"plan":plan}, indent=2)); return
    if not args.instagram_user_id or not args.access_token: raise SystemExit("Set INSTAGRAM_USER_ID and INSTAGRAM_ACCESS_TOKEN")
    base = f"https://graph.facebook.com/{args.api_version}/{args.instagram_user_id}"
    created = post(f"{base}/media", {"media_type":"REELS", "video_url":args.video_url, "caption":meta.get("caption", ""), "access_token":args.access_token})
    cid = created["id"]
    for _ in range(60):
        with urllib.request.urlopen(f"https://graph.facebook.com/{args.api_version}/{cid}?fields=status_code&access_token={urllib.parse.quote(args.access_token)}") as r: state = json.loads(r.read()).get("status_code")
        if state == "FINISHED": break
        if state in {"ERROR", "EXPIRED"}: raise SystemExit(f"Instagram container failed: {state}")
        time.sleep(10)
    else: raise SystemExit("Timed out waiting for Instagram video processing")
    result = post(f"{base}/media_publish", {"creation_id":cid, "access_token":args.access_token})
    (args.metadata.parent / "instagram_upload.json").write_text(json.dumps({"ok":True,"media_id":result.get("id"),"container_id":cid}, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
if __name__ == "__main__": main()
