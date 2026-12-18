# Source readability rule

Composition source is a maintained creative asset, not generated disposable output.

- Never write HTML, CSS, or JavaScript composition files as one line.
- Keep `<!doctype>`, `<head>`, root metadata, scene hosts, media, styles, and scripts visibly separated.
- Put one meaningful element or timeline statement on each line.
- Use stable IDs and descriptive class names for visual subjects.
- Keep scene styles, markup, and animation code in separate readable blocks.
- Before rendering, format changed HTML with the repository-local Prettier command:
  `.tools/node/bin/npx prettier --write 'compositions/**/*.html'`.
- After formatting, run the normal HyperFrames check and inspect snapshots; formatting must not change timing or assets.
