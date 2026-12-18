#!/usr/bin/env python3
"""Upload a rendered video to the YouTube channel mapped to its format/profile."""
from __future__ import annotations

import argparse, json, os, urllib.error, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ICLOUD = Path("/Users/adarsh/Library/Mobile Documents/com~apple~CloudDocs/check_video")

def request(url, *, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"YouTube API {e.code}: {body[:1000]}") from e

def token(channel):
    form = urllib.parse.urlencode({
        "client_id": os.environ[channel["client_id_env"]],
        "client_secret": os.environ[channel["client_secret_env"]],
        "refresh_token": os.environ[channel["refresh_token_env"]],
        "grant_type": "refresh_token",
    }).encode()
    _, _, body = request("https://oauth2.googleapis.com/token", data=form, headers={"Content-Type":"application/x-www-form-urlencoded"})
    return json.loads(body)["access_token"]

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--metadata", type=Path, required=True)
    ap.add_argument("--channel", required=True, help="Key in the channel config, e.g. finance")
    ap.add_argument("--config", type=Path, default=ROOT / "config/youtube_channels.json")
    ap.add_argument("--privacy", choices=["private", "unlisted", "public"])
    ap.add_argument("--publish-at", help="RFC3339 time; requires --privacy private")
    ap.add_argument("--thumbnail", type=Path)
    ap.add_argument("--force", action="store_true", help="Upload even if this work item already has an upload record")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--icloud-dir", type=Path, default=DEFAULT_ICLOUD, help="Import <slug>_REVIEW.md from this synced folder before checking approval")
    args = ap.parse_args()
    meta = json.loads(args.metadata.read_text(encoding="utf-8"))
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if args.channel not in config: raise SystemExit(f"Unknown channel {args.channel!r}; configured: {', '.join(config)}")
    channel = config[args.channel]
    if not args.video.is_file(): raise SystemExit(f"Video not found: {args.video}")
    if meta.get("platform") != "youtube": raise SystemExit("Metadata must be generated with --platform youtube")
    record = args.metadata.parent / "youtube_upload.json"
    if record.exists() and not args.force:
        raise SystemExit(f"Upload record exists: {record}; use --force to upload again")
    privacy = args.privacy or channel.get("default_privacy", "private")
    review_path = args.metadata.parent / "youtube_review.json"
    cloud_review = args.icloud_dir / "YOUTUBE_REVIEW.md"
    if cloud_review.exists():
        text = cloud_review.read_text(encoding="utf-8")
        slug_heading = f"## Video: {args.metadata.parent.name}"
        section = text.split(slug_heading, 1)[1] if slug_heading in text else ""
        section = section.split("\n## Video:", 1)[0]
        marker = next((line.split(":", 1)[1].strip().lower() for line in section.splitlines() if line.lower().startswith("status:")), "pending")
        comments = [line[2:].strip() for line in section.splitlines() if line.startswith("- ") and "(" not in line and "Add requested fixes" not in line]
        review_path.write_text(json.dumps({"status": marker, "comments": [{"text": c, "source": str(cloud_review)} for c in comments], "imported_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()}, indent=2), encoding="utf-8")
    if not review_path.exists(): raise SystemExit(f"No approval record: {review_path}. Review the video first.")
    review = json.loads(review_path.read_text(encoding="utf-8"))
    if review.get("status") != "approved": raise SystemExit(f"Video is not approved; current review status: {review.get('status', 'pending')}")
    thumbnail = args.thumbnail or (args.metadata.parent / "thumbnails/youtube_thumbnail.jpg")
    if not thumbnail.is_file(): raise SystemExit(f"Missing YouTube thumbnail: {thumbnail}")
    if args.publish_at and privacy != "private": raise SystemExit("--publish-at requires --privacy private")
    body = {"snippet": {"title": meta["title"], "description": meta.get("description", ""), "tags": meta.get("tags", []), "categoryId": str(meta.get("category_id", 27))}, "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    if args.publish_at: body["status"]["publishAt"] = args.publish_at
    plan = {"channel": args.channel, "expected_channel_id": channel.get("channel_id"), "video": str(args.video), "title": body["snippet"]["title"], "privacy": privacy, "bytes": args.video.stat().st_size}
    if args.dry_run: print(json.dumps({"ok": True, "dry_run": True, "plan": plan}, indent=2)); return
    for key in ("client_id_env", "client_secret_env", "refresh_token_env"):
        if not os.environ.get(channel[key]): raise SystemExit(f"Missing environment variable {channel[key]}")
    access = token(channel)
    _, headers, response = request("https://www.googleapis.com/youtube/v3/channels?part=id&mine=true", headers={"Authorization": f"Bearer {access}"})
    actual = json.loads(response)["items"][0]["id"]
    if channel.get("channel_id", "").startswith("UC_"): raise SystemExit("Replace the placeholder channel_id in the config before uploading")
    if actual != channel["channel_id"]: raise SystemExit(f"OAuth token belongs to {actual}, expected {channel['channel_id']}")
    upload_url = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
    _, h, _ = request(upload_url, data=json.dumps(body).encode(), method="POST", headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(args.video.stat().st_size)})
    location = h.get("Location") or h.get("location")
    if not location: raise SystemExit("YouTube did not return a resumable upload URL")
    with args.video.open("rb") as f: data = f.read()
    _, _, response = request(location, data=data, method="PUT", headers={"Authorization": f"Bearer {access}", "Content-Type": "video/mp4", "Content-Length": str(len(data))})
    result = json.loads(response)
    if thumbnail:
        thumb_url = f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={result['id']}"
        request(thumb_url, data=thumbnail.read_bytes(), method="POST", headers={"Authorization": f"Bearer {access}", "Content-Type": "image/jpeg"})
    record.write_text(json.dumps({"ok": True, "video_id": result["id"], "channel": args.channel, "channel_id": actual, "privacy": privacy}, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "video_id": result["id"], "url": f"https://youtu.be/{result['id']}", "channel": args.channel}, indent=2))

if __name__ == "__main__": main()
