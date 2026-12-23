"""Local-only FastAPI review gallery (no upload/publish route exists)."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from clipper import __version__
from clipper.config import Config
from clipper.paths import PROJECT_ROOT
from clipper.review.approvals import (
    ApprovalError,
    approve_candidate,
    decision_history,
    effective_approval,
    reject_candidate,
    review_statistics,
)
from clipper.storage.repositories import Repository

TEMPLATES_DIR = PROJECT_ROOT / "templates" / "review"


def create_app(repo: Repository, config: Config, run_id: str | None = None) -> FastAPI:
    app = FastAPI(title="Clipper Local Review", version=__version__, docs_url=None, redoc_url=None)
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    def _run(run: str | None = None) -> str:
        target = run or run_id
        if target:
            return target
        latest = repo.latest_run()
        return latest["run_id"] if latest else ""

    @app.get("/healthz")
    def healthz() -> JSONResponse:
        return JSONResponse({
            "ok": True, "app_version": __version__, "bind_host": config.review_bind_host,
            "publishing_enabled": False, "llm_enabled": False, "hosted_ai_enabled": False,
        })

    @app.get("/", response_class=HTMLResponse)
    def gallery(request: Request, run: str | None = None):
        rid = _run(run)
        rows: list[dict[str, Any]] = []
        if rid:
            candidates = {c["candidate_uid"]: c for c in repo.list_candidates(rid)}
            for render in repo.list_renders(rid):
                cand = candidates.get(render["candidate_uid"], {})
                phases = effective_approval(repo, render["candidate_uid"])
                source = repo.get_source(cand.get("source_uid", ""), rid) if cand.get("source_uid") else None
                sidecar = {}
                if render.get("sidecar_path") and Path(render["sidecar_path"]).exists():
                    import json

                    sidecar = json.loads(Path(render["sidecar_path"]).read_text())
                rows.append({
                    "candidate": cand, "render": render, "approval": phases,
                    "source": source or {}, "sidecar": sidecar,
                    "warnings": (render.get("qc") or {}).get("warnings", []) + sidecar.get("warnings", []),
                })
        stats = review_statistics(repo, rid)["counts"] if rid else {}
        return templates.TemplateResponse(request, "gallery.html", {
            "run_id": rid, "rows": rows, "stats": stats, "config": config,
            "publishing_enabled": False,
        })

    @app.get("/candidate/{candidate_uid}", response_class=HTMLResponse)
    def candidate_detail(request: Request, candidate_uid: str):
        cand = repo.get_candidate(candidate_uid)
        if not cand:
            return HTMLResponse("candidate not found", status_code=404)
        render = repo.latest_render_for_candidate(candidate_uid)
        approval = effective_approval(repo, candidate_uid)
        source = repo.get_source(cand["source_uid"], cand["run_id"])
        sidecar = {}
        if render and render.get("sidecar_path") and Path(render["sidecar_path"]).exists():
            import json

            sidecar = json.loads(Path(render["sidecar_path"]).read_text())
        return templates.TemplateResponse(request, "candidate.html", {
            "candidate": cand, "render": render, "approval": approval, "source": source or {},
            "sidecar": sidecar, "history": decision_history(repo, candidate_uid),
            "config": config, "publishing_enabled": False,
        })

    @app.post("/candidate/{candidate_uid}/decision")
    async def decide(request: Request, candidate_uid: str):
        body = (await request.body()).decode("utf-8", "replace")
        form = parse_qs(body)
        decision = (form.get("decision") or [""])[0]
        reviewer = (form.get("reviewer") or [""])[0]
        checksum = (form.get("output_checksum") or [""])[0]
        reason = (form.get("reason") or [None])[0]
        rights_warning = (form.get("rights_warning") or [None])[0]
        try:
            if decision == "approved":
                approve_candidate(repo, candidate_uid, checksum, reviewer, reason, rights_warning)
            elif decision == "rejected":
                reject_candidate(repo, candidate_uid, checksum, reviewer, reason)
            else:
                return HTMLResponse("invalid decision", status_code=400)
        except ApprovalError as exc:
            return HTMLResponse(f"approval rejected: {exc}", status_code=409)
        return RedirectResponse(f"/candidate/{candidate_uid}", status_code=303)

    @app.get("/media/{render_uid}")
    def media(render_uid: str):
        render = repo.get_render(render_uid)
        if not render or not render.get("output_path") or not Path(render["output_path"]).exists():
            return HTMLResponse("media not found", status_code=404)
        return FileResponse(render["output_path"], media_type="video/mp4")

    @app.get("/poster/{render_uid}")
    def poster(render_uid: str):
        render = repo.get_render(render_uid)
        if not render or not render.get("poster_path") or not Path(render["poster_path"]).exists():
            return HTMLResponse("poster not found", status_code=404)
        return FileResponse(render["poster_path"], media_type="image/jpeg")

    # Deliberately no upload, publish, schedule or token-ranking endpoints exist in v1.
    return app
