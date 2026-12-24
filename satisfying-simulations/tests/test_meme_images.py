import json

import meme_images


def _make(root):
    (root / "meme_images" / "cats").mkdir(parents=True)
    (root / "meme_images" / "cats" / "nyan.jpg").write_bytes(b"img")
    (root / "meme_images" / "index.json").write_text(json.dumps({
        "version": 1,
        "images": [{"id": "nyan-cat", "name": "Nyan Cat",
                    "category": "cat", "file": "cats/nyan.jpg",
                    "source_url": "https://example.com",
                    "fame_note": "viral", "width": 100, "height": 80}],
    }))


def test_list_and_thumbnail(tmp_path):
    _make(tmp_path)
    data = meme_images.list_images(tmp_path)
    assert data["counts"]["cat"] == 1 and data["total"] == 1
    assert meme_images.resolve_thumbnail(tmp_path, "nyan-cat")
    assert meme_images.resolve_thumbnail(tmp_path, "../secret") is None


def test_delete_requires_confirm_and_removes_only_entry(tmp_path):
    _make(tmp_path)
    try:
        meme_images.delete_image(tmp_path, "nyan-cat")
        raise AssertionError("confirm must be required")
    except ValueError:
        pass
    result = meme_images.delete_image(tmp_path, "nyan-cat", confirm=True)
    assert result["total"] == 0
    assert not (tmp_path / "meme_images" / "cats" / "nyan.jpg").exists()
