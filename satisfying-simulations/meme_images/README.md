# Meme Images library

Famous cat/dog meme images for bouncing-ball formation videos.

- `cats/` 50 cat meme images
- `dogs/` 50 dog meme images
- `index.json` provenance: id, name, category, file, source_url,
  fame_note, license_note, width, height, sha256

Dashboard: TwoBallLoop Studio sidebar **Meme Images** — search,
filter All/Cats/Dogs, thumbnail cards, Delete per image
(click-again confirm; removes file + index entry only).
Routes: `GET /api/meme-images`, `GET /api/meme-images/thumb/<id>`,
`POST /api/meme-images/delete {id, confirm:true}`.
Logic: `../meme_images.py` (path-safe, confirm mandatory).
