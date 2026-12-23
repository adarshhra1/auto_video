#!/usr/bin/env python3
"""Review/approval + comment-revision CLI for simulation videos.

Adarsh decides which rendered videos upload. Only `approved` uploads;
`awaiting_review` / `rejected` / `revise_requested` are skipped by
batch_videos/runner.py. He can also just tell any agent in chat
"approve X, reject Y, revise Z: <comment>" and the agent records it
here verbatim.

    cd satisfying-simulations
    ../.venv/bin/python review.py list [--decision awaiting_review]
    ../.venv/bin/python review.py approve NAME [NAME...]
    ../.venv/bin/python review.py reject NAME [NAME...] [--comment "..."]
    ../.venv/bin/python review.py revise NAME --comment "what to change"
    ../.venv/bin/python review.py show NAME
    ../.venv/bin/python review.py revisions      # next-run work queue

Revision loop (next agent run, before any new batch):
  1. `review.py revisions` lists revise_requested entries + comments.
  2. For each, copy its spec JSON to a NEW spec (never edit the old
     one), apply the comment as spec-field changes, validate, keep
     invariants (1 ball dead centre, sensor-only blade splits into
     two, no text). Ambiguous/impossible comment: ask Adarsh, do not
     guess.
  3. Render the revised video, then record it:
       review.py create-revision OLD --new-name NEW \
         --spec-path specs/approved/NEW.json \
         --rendered-mp4 runs/<date>_NEW/exports/NEW.mp4 \
         --interpretation "how the comment was applied" \
         --fields-changed field1,field2
     Revised entry starts awaiting_review, linked revision_of=OLD;
     OLD is marked superseded (never uploaded, cleanup-eligible).
Decisions are written to registry.json (+ review.md/review.html
regenerated) and mirrored into any batch manifest containing the
variant, so the runner's upload gate sees them.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import registry as reg  # noqa: E402


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load(root: Path) -> dict:
    entries = reg.load_registry(root / "registry.json")
    if not entries:
        entries = reg.merge({}, reg.scan(root))
    for entry in entries.values():
        reg.ensure_review(entry)
    return entries


def _save(entries: dict, root: Path) -> None:
    reg.save_registry(entries, root)
    _mirror_to_manifests(entries, root)


def _mirror_to_manifests(entries: dict, root: Path) -> int:
    """Copy review state into batch manifests (runner upload gate)."""
    changed = 0
    batches = root / "batch_videos" / "batches"
    if not batches.is_dir():
        return 0
    for manifest_path in sorted(batches.glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text())
        except ValueError:
            continue
        dirty = False
        for variant in manifest.get("variants", []):
            name = variant.get("video_id") or variant.get("name")
            if name in entries:
                review = reg.ensure_review(entries[name])
                if variant.get("review") != review:
                    variant["review"] = dict(review)
                    dirty = True
        if dirty:
            manifest_path.write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
            changed += 1
    return changed


def resolve(entries: dict, name: str) -> str:
    """Exact name, else unique substring match (batch variant ids)."""
    if name in entries:
        return name
    matches = [n for n in entries if name in n]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise SystemExit(f"unknown video: {name} (run review.py list)")
    raise SystemExit(f"ambiguous {name!r}: {sorted(matches)}")


def apply_decision(entries: dict, names, decision: str,
                   comment: str | None = None) -> list[str]:
    if decision not in reg.DECISIONS:
        raise ValueError(f"bad decision {decision}")
    done = []
    for name in names:
        key = resolve(entries, name)
        review = reg.ensure_review(entries[key])
        review["decision"] = decision
        review["decided_at"] = _now()
        if comment is not None:
            review["comment"] = comment  # Adarsh's words, verbatim
        if decision == "revise_requested":
            review["superseded"] = False
        done.append(key)
    return done


def create_revision(entries: dict, old_name: str, new_name: str,
                    spec_path: str | None = None,
                    rendered_mp4: str | None = None,
                    mutation: str | None = None,
                    interpretation: str | None = None,
                    fields_changed=None) -> dict:
    old_key = resolve(entries, old_name)
    old = entries[old_key]
    old_review = reg.ensure_review(old)
    if new_name in entries and new_name != old_key:
        raise SystemExit(f"revision name already exists: {new_name}")
    entry = reg.blank_entry(new_name, spec_path)
    entry["parent_seed"] = old_key
    entry["mutation"] = mutation or (
        f"Revision of {old_key}: {old_review.get('comment') or ''}".strip())
    entry["rendered_mp4"] = rendered_mp4
    entry["caption_story"] = old.get("caption_story")
    review = reg.ensure_review(entry)
    review.update({
        "decision": "awaiting_review",
        "comment": old_review.get("comment"),
        "decided_at": None,
        "revision_of": old_key,
        "revised_by": None,
        "revision_count": int(old_review.get("revision_count") or 0) + 1,
        "superseded": False,
        "interpretation": interpretation,
        "fields_changed": list(fields_changed or []),
    })
    entries[new_name] = entry
    old_review["revised_by"] = new_name
    old_review["superseded"] = True
    return entry


def _duration(entry: dict, root: Path) -> str:
    # Duration is not stored in the registry; spec JSONs carry a
    # duration range when present. Best effort, never ffprobe here.
    spec = entry.get("spec_path")
    if spec:
        path = root / spec
        if path.is_file():
            try:
                data = json.loads(path.read_text())
                for key in ("duration_seconds", "target_duration_seconds"):
                    if data.get(key):
                        return f"{data[key]}s"
                rng = data.get("duration_range_seconds")
                if rng:
                    return f"{rng}s"
            except ValueError:
                pass
    return "-"


def _fmt(entry: dict, root: Path) -> str:
    r = reg.ensure_review(entry)
    return (f"{entry['name']}  [{r['decision']}]"
            f"{' [superseded]' if r.get('superseded') else ''}\n"
            f"  change: {entry.get('mutation') or '-'}\n"
            f"  file: {entry.get('rendered_mp4') or 'not rendered'}"
            f"  duration: {_duration(entry, root)}\n"
            f"  comment: {r.get('comment') or '-'}"
            + (f"\n  revision_of: {r['revision_of']}"
               f" (#{r.get('revision_count')})" if r.get("revision_of") else "")
            + (f"\n  revised_by: {r['revised_by']}" if r.get("revised_by") else ""))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    sub = parser.add_subparsers(dest="command", required=True)
    lst = sub.add_parser("list", help="list videos by decision")
    lst.add_argument("--decision", default="awaiting_review",
                     choices=[*reg.DECISIONS, "all"])
    lst.add_argument("--include-unrendered", action="store_true")
    for name in ("approve", "reject"):
        p = sub.add_parser(name)
        p.add_argument("names", nargs="+")
        p.add_argument("--comment", default=None)
    rev = sub.add_parser("revise", help="request a change with a comment")
    rev.add_argument("name")
    rev.add_argument("--comment", required=True)
    show = sub.add_parser("show")
    show.add_argument("name")
    sub.add_parser("revisions", help="revise_requested queue for next run")
    cr = sub.add_parser("create-revision",
                        help="record a rendered revision of a video")
    cr.add_argument("old")
    cr.add_argument("--new-name", required=True)
    cr.add_argument("--spec-path", default=None)
    cr.add_argument("--rendered-mp4", default=None)
    cr.add_argument("--mutation", default=None)
    cr.add_argument("--interpretation", default=None)
    cr.add_argument("--fields-changed", default="",
                    help="comma-separated spec fields changed")
    args = parser.parse_args(argv)
    root = args.root
    entries = _load(root)

    if args.command == "list":
        rows = [e for e in entries.values()
                if (args.decision == "all"
                    or reg.ensure_review(e)["decision"] == args.decision)
                and (args.include_unrendered or e.get("rendered_mp4"))]
        for entry in sorted(rows, key=lambda e: e["name"]):
            print(_fmt(entry, root))
        print(f"{len(rows)} video(s), decision={args.decision}")
        return 0
    if args.command == "show":
        print(json.dumps(entries[resolve(entries, args.name)], indent=2))
        return 0
    if args.command == "revisions":
        rows = [e for e in entries.values()
                if reg.ensure_review(e)["decision"] == "revise_requested"
                and not reg.ensure_review(e).get("superseded")]
        for entry in sorted(rows, key=lambda e: e["name"]):
            print(_fmt(entry, root))
        print(f"{len(rows)} revision(s) requested")
        return 0
    if args.command in ("approve", "reject"):
        decision = "approved" if args.command == "approve" else "rejected"
        done = apply_decision(entries, args.names, decision, args.comment)
        _save(entries, root)
        print(f"{decision}: {', '.join(done)}")
        return 0
    if args.command == "revise":
        done = apply_decision(entries, [args.name], "revise_requested",
                              args.comment)
        _save(entries, root)
        print(f"revise_requested: {done[0]} — next agent run will "
              "apply the comment to a new spec JSON and render it")
        return 0
    if args.command == "create-revision":
        entry = create_revision(
            entries, args.old, args.new_name, spec_path=args.spec_path,
            rendered_mp4=args.rendered_mp4, mutation=args.mutation,
            interpretation=args.interpretation,
            fields_changed=[f.strip() for f in
                            args.fields_changed.split(",") if f.strip()])
        _save(entries, root)
        print(f"created revision {entry['name']} "
              f"(awaiting_review, revision_of={args.old})")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
