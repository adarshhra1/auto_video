import review_server as rs

def _entry(name, yt=None, ig=None):
    return {"name": name, "title": name,
            "youtube": {"status": "uploaded" if yt else "not_uploaded",
                        "url": yt},
            "instagram": {"status": "uploaded" if ig else "unknown",
                          "url": ig,
                          "uploaded_at": "2026-12-24T09:14:41+00:00" if ig else None}}

def test_meme_upload_progress_counts_receipts():
    entries = {
        "formation-20261224-meme-a-v1": _entry(
            "formation-20261224-meme-a-v1", yt="https://youtu.be/a",
            ig="https://instagram.com/reel/a/"),
        "formation-20261224-meme-b-v1": _entry(
            "formation-20261224-meme-b-v1",
            ig="https://instagram.com/reel/b/"),
        "formation-20261224-meme-c-v1": _entry(
            "formation-20261224-meme-c-v1"),
        "simple-other-v1": _entry("simple-other-v1",
                                  yt="https://youtu.be/x"),
    }
    prog = rs.meme_upload_progress(entries)
    assert prog["total"] == 3
    assert prog["youtube"] == {
        "uploaded": 1, "remaining": 2,
        "last_name": "formation-20261224-meme-a-v1",
        "last_url": "https://youtu.be/a", "last_at": None}
    assert prog["instagram"]["uploaded"] == 2
    assert prog["instagram"]["remaining"] == 1
    panel = rs._meme_upload_progress_html(None, entries)
    assert "1/3 uploaded" in panel and "2/3 uploaded" in panel
    assert "meme-videos-daily-upload" in panel
