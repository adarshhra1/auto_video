import json, sys, types, pathlib
base=pathlib.Path(__file__).parent; sys.path.insert(0,str(base))
sys.modules.setdefault("review", types.SimpleNamespace(_load=lambda root: {}, _save=lambda e,r: None))
import registry as reg
# section_of extracted logic via review_server import (needs review stub attrs)
import review_server as rs
def entry(yt, ig=None, decision="approved"):
    return {"name":"x","rendered_mp4":"runs/x/exports/x.mp4","spec_path":"s.json",
            "youtube":yt,"instagram":ig or {"status":"pending","media_id":None,"url":None},
            "review":{"decision":decision}}
assert rs.section_of(entry({"status":"done","video_id":"abc","url":"https://www.youtube.com/watch?v=abc"}))=="uploaded"
assert rs.section_of(entry({"status":"pending","video_id":"abc","url":None}))=="uploaded"
assert rs.section_of(entry({"status":"pending","video_id":None,"url":None}))=="approved_upload"
assert rs.section_of(entry({"status":"not_uploaded","video_id":None,"url":None},decision="awaiting_review"))=="awaiting_review"
# manifest-only receipt merge in load_entries
import tempfile, os
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td); (root/"batch_videos/batches/2026-12-23").mkdir(parents=True)
    (root/"batch_videos/batches/2026-12-23/manifest.json").write_text(json.dumps({"variants":[{"video_id":"x","youtube":{"status":"done","video_id":"abc","url":"https://www.youtube.com/watch?v=abc"},"instagram":{"status":"pending"}}]}))
    rs.review._load=lambda r: {"x": entry({"status":"not_uploaded","video_id":None,"url":None})}
    e=rs.load_entries(root)["x"]; assert e["youtube"]["status"]=="uploaded" and rs.section_of(e)=="uploaded"
# ledger backfill via scan
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td)/"satisfying-simulations"; (root/"runs/x/exports").mkdir(parents=True)
    mp4=root/"runs/x/exports/x.mp4"; mp4.write_bytes(b"fakevideo")
    import hashlib, sqlite3
    sha=hashlib.sha256(b"fakevideo").hexdigest()
    state=pathlib.Path(td)/"youtube-uploader/state"; state.mkdir(parents=True)
    con=sqlite3.connect(state/"twoballloop.sqlite3"); con.execute("CREATE TABLE uploads (sha256 TEXT, video_id TEXT)"); con.execute("INSERT INTO uploads VALUES (?,?)",(sha,"led123")); con.commit(); con.close()
    scanned=reg.scan(root); assert scanned["x"]["youtube"]["video_id"]=="led123", scanned["x"]["youtube"]
print("all uploaded-section tests passed")
