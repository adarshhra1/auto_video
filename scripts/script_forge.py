#!/usr/bin/env python3
"""Script-first multi-agent pipeline for Reels.

Flow:
  1. Agent A (writer) drafts narration for the topic.
  2. Agent B (critic) explains why viewers would swipe away and gives exact
     rewrite instructions.
  3. Agent A revises. Steps 2-3 repeat for a few rounds.
  4. Agent C (judge) independently scores the final script. Deterministic
     checks enforce word budget, hook strength, and unverified claims.
  5. Only a passing script is marked ready for the user. Nothing is voiced or
     rendered until the user confirms it and `--approve` is recorded.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent

TARGET_WPM = 165
MIN_WPM = 140
MAX_WPM = 180

RUBRIC_WEIGHTS = {
    "hook": 0.25,
    "clarity": 0.15,
    "retention": 0.25,
    "specificity_credibility": 0.15,
    "pacing": 0.10,
    "payoff_cta": 0.10,
}

CLAIM_PATTERNS = [
    re.compile(r"\b\d+(?:\.\d+)?\s?%"),
    re.compile(r"\b\d+(?:\.\d+)?\s?percent\b", re.I),
    re.compile(
        r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|"
        r"forty|fifty|sixty|seventy|eighty|ninety|hundred)\s+percent\b",
        re.I,
    ),
    re.compile(r"\$\s?\d[\d,.]*(?:\s?(?:k|m|bn|million|billion|trillion))?\b", re.I),
    re.compile(r"\b\d[\d,]*(?:\.\d+)?\s?(?:million|billion|trillion)\b", re.I),
    re.compile(r"\b\d+(?:\.\d+)?\s?(?:x|times)\b", re.I),
    re.compile(r"\b\d+\s+(?:out\s+of|in)\s+\d+\b", re.I),
]

WEAK_OPENERS = re.compile(
    r"^(?:in this video|today (?:i|we|you)|have you ever|hey guys|welcome back|"
    r"let me tell you|so today|hi everyone|this video is about)",
    re.I,
)


def load_dotenv() -> dict[str, str]:
    values: dict[str, str] = {}
    env_path = ROOT / ".env"
    if not env_path.exists():
        return values
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def resolve_model_config() -> tuple[str, str, str]:
    """Return (base_url, api_key, model) from environment or .env."""
    file_env = load_dotenv()

    def pick(key: str, default: str = "") -> str:
        return os.environ.get(key) or file_env.get(key) or default

    gemini_base = pick("GEMINI_API_BASE")
    gemini_key = pick("GEMINI_API_KEY")
    openai_key = pick("OPENAI_API_KEY")
    if gemini_base and gemini_key:
        base = gemini_base.rstrip("/")
        model = pick("LLM_MODEL", "gemini-3.1-flash-lite")
        return base, gemini_key, model
    if openai_key:
        return "https://api.openai.com/v1", openai_key, pick("LLM_MODEL", "gpt-4o-mini")
    raise SystemExit(
        "No LLM credentials found. Set GEMINI_API_KEY/GEMINI_API_BASE or OPENAI_API_KEY in .env."
    )


class LLM:
    def __init__(self) -> None:
        self.base, self.key, self.model = resolve_model_config()

    def chat(
        self,
        system: str,
        user: str,
        *,
        temperature: float = 0.4,
        max_tokens: int = 1200,
        attempts: int = 3,
    ) -> str:
        url = f"{self.base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        last_error = ""
        for _ in range(attempts):
            try:
                response = requests.post(url, headers=headers, json=payload, timeout=120)
                if response.status_code >= 400:
                    last_error = f"HTTP {response.status_code}: {response.text[:300]}"
                    continue
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                if content and content.strip():
                    return content.strip()
                last_error = "empty model response"
            except (requests.RequestException, KeyError, ValueError) as exc:
                last_error = str(exc)
        raise SystemExit(f"LLM request failed after {attempts} attempts: {last_error}")


def extract_json(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"```\s*$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object found in model response")
    return json.loads(cleaned[start : end + 1])


def clean_script(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"```\s*$", "", cleaned)
    cleaned = re.sub(r"^(?:script|narration|voiceover)\s*:\s*", "", cleaned, flags=re.I)
    cleaned = cleaned.replace("\u2019", "'").replace("\u2018", "'")
    cleaned = cleaned.replace("\u201c", '"').replace("\u201d", '"')
    lines = [re.sub(r"\s+", " ", line).strip() for line in cleaned.splitlines()]
    # Drop empty runs but keep deliberate beat breaks.
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def word_budget(duration: float) -> tuple[int, int, int]:
    target = round(duration * TARGET_WPM / 60)
    low = round(duration * MIN_WPM / 60)
    high = round(duration * MAX_WPM / 60)
    return low, target, high


def normalize_claims_text(text: str) -> str:
    lowered = text.lower()
    lowered = lowered.replace(",", "")
    lowered = re.sub(r"[\u2019\u2018]", "'", lowered)
    return re.sub(r"\s+", "", lowered)


def find_claims(text: str) -> list[str]:
    found: list[str] = []
    for pattern in CLAIM_PATTERNS:
        for match in pattern.finditer(text):
            token = match.group(0).strip()
            if token and token not in found:
                found.append(token)
    return found


def deterministic_checks(
    script: str,
    *,
    duration: float,
    brief: str,
    allow_unverified_claims: bool,
) -> dict:
    low, target, high = word_budget(duration)
    words = len(script.split())
    first_sentence = re.split(r"(?<=[.!?])\s+", script.strip(), maxsplit=1)[0]
    hook_words = len(first_sentence.split())
    weak_hook = bool(WEAK_OPENERS.match(first_sentence.strip()))
    brief_normalized = normalize_claims_text(brief)
    claims = find_claims(script)
    unverified = [
        claim
        for claim in claims
        if normalize_claims_text(claim) not in brief_normalized
    ]
    return {
        "word_count": words,
        "word_budget": {"low": low, "target": target, "high": high},
        "estimated_wpm_at_target_duration": round(words / duration * 60, 1)
        if duration
        else 0.0,
        "within_budget": low <= words <= high,
        "hook_words": hook_words,
        "hook_too_long": hook_words > 16,
        "weak_opener": weak_hook,
        "statistical_claims": claims,
        "unverified_claims": unverified,
        "claims_allowed": allow_unverified_claims,
    }


def build_context(
    *,
    topic: str,
    genre: str,
    platform: str,
    duration: float,
    brief: str,
    extra_sources: str,
) -> str:
    profile_path = ROOT / "content_profiles" / f"{genre}.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    platform_path = ROOT / "platforms" / f"{platform}.json"
    platform_spec = json.loads(platform_path.read_text(encoding="utf-8"))
    low, target, high = word_budget(duration)
    lines = [
        f"TOPIC: {topic}",
        f"PLATFORM: {platform_spec.get('label', platform)} ({platform})",
        f"GENRE: {profile.get('label', genre)}",
        f"GENRE VOICE: {profile.get('voice', '')}",
        f"HOOK PATTERNS: {', '.join(profile.get('hook_patterns', []))}",
        f"REQUIRED VISUAL BEATS (inform the narration, do not describe visuals): "
        f"{', '.join(profile.get('required_visuals', []))}",
        f"CTA TO END ON: {profile.get('instagram_cta', '')}",
        f"TARGET DURATION: {duration:g} seconds",
        f"WORD BUDGET: {low}-{high} words (aim for {target})",
        "STYLE RULES:",
        "- Spoken narration only: no titles, headings, bullets, scene directions, emojis, or speaker labels.",
        "- Break the narration into short beats on separate lines.",
        "- The first 3-8 words must be a real hook (curiosity, tension, contrarian claim, or concrete stake).",
        "- One concrete idea, example, or turn per beat; cut filler and repetition.",
        "- End with a clear payoff and the CTA.",
        "- Never invent statistics, percentages, studies, quotes, or money figures; only use numbers present in the BRIEF/SOURCES.",
    ]
    if brief.strip():
        lines.append(f"BRIEF:\n{brief.strip()}")
    if extra_sources.strip():
        lines.append(f"SOURCES:\n{extra_sources.strip()}")
    return "\n".join(lines)


WRITER_SYSTEM = """You are Agent A, a senior short-form Reel scriptwriter.
You write tight spoken-word narration that holds attention from the first second.
Rules:
- Write ONLY the spoken narration. No titles, headings, bullets, scene directions, emojis, or speaker labels.
- Split beats onto separate lines.
- Open with a 3-8 word hook that creates curiosity or tension.
- Use concrete, specific language; one idea per beat; zero filler.
- Finish with a payoff and the provided CTA.
- Respect the word budget and speaking pace.
- Never invent statistics, percentages, studies, quotes, or money figures. Only use numbers present in the BRIEF or SOURCES."""

CRITIC_SYSTEM = """You are Agent B, a ruthless retention editor for short-form Reels.
You do not rewrite the script yourself. You explain with specific reasons why viewers would swipe away and give exact instructions the writer can apply.
Judge: hook strength in the first 1.5 seconds, curiosity gap, specificity, pacing and beat density, clarity, credibility (unsupported claims), payoff, and CTA.
Return strict JSON only, no prose outside the JSON, in this shape:
{
  "engagement_score": <number 0-10>,
  "what_works": ["..."],
  "reasons_viewers_swipe": ["..."],
  "rewrite_instructions": ["..."],
  "must_fix": ["..."]
}"""

JUDGE_SYSTEM = """You are Agent C, an independent quality judge for short-form Reels.
You have not seen earlier drafts. Score the final script on this rubric (each 0-10):
- hook: does the first second stop the scroll?
- clarity: is every line immediately understandable?
- retention: does tension/curiosity keep pulling forward with no dead beats?
- specificity_credibility: concrete, believable, no unsupported claims?
- pacing: fits the word budget and short-beat rhythm?
- payoff_cta: satisfying payoff and clear CTA?
Be strict: subtract for filler, slow openings, vague claims, unsupported numbers, repetition, and weak CTAs.
In "unsupported_claims" list ONLY concrete verifiable assertions (statistics, percentages, studies, quotes, historical facts, money figures) that are not supported by the BRIEF/SOURCES. Do NOT list metaphors, opinions, or general explanations.
Judge the actual word count shown to you, not an estimate.
Return strict JSON only, no prose outside the JSON, in this shape:
{
  "scores": {"hook": 0, "clarity": 0, "retention": 0, "specificity_credibility": 0, "pacing": 0, "payoff_cta": 0},
  "verdict": "pass" | "fail",
  "unsupported_claims": ["..."],
  "issues": ["..."],
  "recommended_fixes": ["..."]
}"""


def write_agent(
    lm: LLM,
    context: str,
    previous: str | None = None,
    critique: dict | None = None,
    *,
    low: int = 0,
    high: int = 0,
) -> str:
    if previous is None:
        user = (
            f"{context}\n\n"
            "Write the first draft of the Reel narration now. Return only the narration script."
        )
        return clean_script(lm.chat(WRITER_SYSTEM, user, temperature=0.7, max_tokens=700))
    current_words = len(previous.split())
    user = (
        f"{context}\n\n"
        f"CURRENT DRAFT ({current_words} words):\n{previous}\n\n"
        f"CRITIC FEEDBACK (JSON):\n{json.dumps(critique, indent=2)}\n\n"
        f"Rewrite the draft. Keep what works, fix every must_fix item, and follow every "
        f"rewrite instruction. The final script MUST be {low}-{high} words; match that "
        "exactly. Return only the narration script."
    )
    return clean_script(lm.chat(WRITER_SYSTEM, user, temperature=0.6, max_tokens=700))


def critic_agent(
    lm: LLM, context: str, draft: str, *, low: int, high: int
) -> dict:
    user = (
        f"{context}\n\n"
        f"DRAFT ({len(draft.split())} words; budget {low}-{high}):\n{draft}\n\n"
        "Return your critique as strict JSON in the required shape."
    )
    raw = lm.chat(CRITIC_SYSTEM, user, temperature=0.2, max_tokens=900)
    try:
        return extract_json(raw)
    except ValueError:
        return {
            "engagement_score": 0,
            "what_works": [],
            "reasons_viewers_swipe": ["critic response was not valid JSON"],
            "rewrite_instructions": [raw],
            "must_fix": ["critic response was not valid JSON"],
        }


def judge_agent(
    lm: LLM, context: str, draft: str, *, low: int, high: int
) -> dict:
    user = (
        f"{context}\n\n"
        f"FINAL SCRIPT ({len(draft.split())} words; budget {low}-{high}):\n{draft}\n\n"
        "Score the script and return strict JSON in the required shape."
    )
    raw = lm.chat(JUDGE_SYSTEM, user, temperature=0.1, max_tokens=900)
    try:
        return extract_json(raw)
    except ValueError:
        return {
            "scores": {key: 0 for key in RUBRIC_WEIGHTS},
            "verdict": "fail",
            "unsupported_claims": [],
            "issues": ["judge response was not valid JSON"],
            "recommended_fixes": [raw],
        }


def enforce_budget(
    lm: LLM, context: str, draft: str, *, low: int, high: int, attempts: int = 3
) -> str:
    """Deterministically verify word count and ask the writer to fix drift."""
    for _ in range(attempts):
        words = len(draft.split())
        if low <= words <= high:
            return draft
        target = round((low + high) / 2)
        critique = {
            "engagement_score": None,
            "what_works": ["Keep the existing hook, ideas, and CTA."],
            "reasons_viewers_swipe": [],
            "rewrite_instructions": [
                f"The draft has {words} words but the budget is {low}-{high} words "
                f"(aim {target}). Rewrite so the final word count lands inside that range."
            ],
            "must_fix": [f"Final script must be {low}-{high} words; it is currently {words}."],
        }
        draft = write_agent(
            lm, context, previous=draft, critique=critique, low=low, high=high
        )
    return draft


def score_script(judge: dict) -> tuple[dict[str, float], float]:
    scores: dict[str, float] = {}
    for key in RUBRIC_WEIGHTS:
        try:
            value = float(judge.get("scores", {}).get(key, 0))
        except (TypeError, ValueError):
            value = 0.0
        scores[key] = max(0.0, min(10.0, value))
    weighted = round(
        sum(scores[key] * weight for key, weight in RUBRIC_WEIGHTS.items()), 2
    )
    return scores, weighted


def render_review_markdown(
    *,
    slug: str,
    topic: str,
    genre: str,
    platform: str,
    duration: float,
    draft: str,
    checks: dict,
    scores: dict[str, float],
    weighted: float,
    judge: dict,
    iterations: list[dict],
    passed: bool,
    threshold: float,
    min_criterion: float,
) -> str:
    lines = [
        f"# Script Review: {slug}",
        "",
        f"- Topic: {topic}",
        f"- Genre: {genre}",
        f"- Platform: {platform}",
        f"- Target duration: {duration:g}s",
        f"- Word budget: {checks['word_budget']['low']}-{checks['word_budget']['high']} "
        f"(target {checks['word_budget']['target']})",
        f"- Generated: {datetime.now(timezone.utc).isoformat()}",
        "",
        "## Final Script",
        "",
        draft,
        "",
        "## Scorecard",
        "",
        "| Dimension | Score |",
        "| :--- | ---: |",
    ]
    for key, value in scores.items():
        lines.append(f"| {key} | {value:g}/10 |")
    lines.extend(
        [
            "",
            f"**Weighted total:** {weighted:g}/10 (threshold {threshold:g}, "
            f"min criterion {min_criterion:g})",
            f"**Verdict:** {'PASS' if passed else 'FAIL'}",
            "",
            "## Deterministic Checks",
            "",
            f"- Word count: {checks['word_count']} / budget "
            f"{checks['word_budget']['low']}-{checks['word_budget']['high']} "
            f"({checks['estimated_wpm_at_target_duration']} WPM at {duration:g}s)",
            f"- Within budget: {checks['within_budget']}",
            f"- Hook length: {checks['hook_words']} words "
            f"(weak opener: {checks['weak_opener']}, too long: {checks['hook_too_long']})",
            f"- Statistical claims: {checks['statistical_claims']}",
            f"- Unverified claims: {checks['unverified_claims']} "
            f"(allowed: {checks['claims_allowed']})",
            "",
            "## Judge Notes",
            "",
            f"- Unsupported claims: {judge.get('unsupported_claims', [])}",
            f"- Issues: {judge.get('issues', [])}",
            f"- Recommended fixes: {judge.get('recommended_fixes', [])}",
            "",
            "## Iteration History",
            "",
        ]
    )
    for item in iterations:
        critique = item["critique"]
        lines.extend(
            [
                f"### Round {item['round']}",
                "",
                f"- Engagement score: {critique.get('engagement_score')}",
                f"- What works: {critique.get('what_works', [])}",
                f"- Reasons viewers swipe: {critique.get('reasons_viewers_swipe', [])}",
                f"- Rewrite instructions: {critique.get('rewrite_instructions', [])}",
                f"- Must fix: {critique.get('must_fix', [])}",
                "",
            ]
        )
    return "\n".join(lines)


def run_forge(args: argparse.Namespace) -> int:
    work = ROOT / "work" / args.slug
    work.mkdir(parents=True, exist_ok=True)

    if not args.overwrite and (
        (work / "voiceover.mp3").exists() or (work / "transcript.json").exists()
    ):
        raise SystemExit(
            "Existing audio/transcript found for this slug. Use a new slug or pass "
            "--overwrite so a new script cannot drift from stale audio."
        )

    if args.from_file:
        initial = clean_script(Path(args.from_file).read_text(encoding="utf-8"))
    else:
        initial = ""
    if not initial and not args.topic:
        raise SystemExit("Provide --topic (or --from-file) to write a script.")

    brief_parts = []
    if args.brief_file:
        brief_parts.append(Path(args.brief_file).read_text(encoding="utf-8"))
    if args.brief:
        brief_parts.append(args.brief)
    brief = "\n".join(part.strip() for part in brief_parts if part.strip())
    sources = args.source or ""

    context = build_context(
        topic=args.topic or args.slug.replace("-", " ").title(),
        genre=args.genre,
        platform=args.platform,
        duration=args.duration,
        brief=brief,
        extra_sources=sources,
    )

    low, _target, high = word_budget(args.duration)
    lm = LLM()
    iterations: list[dict] = []
    draft = initial
    if not draft:
        draft = write_agent(lm, context, low=low, high=high)
    for round_index in range(1, args.rounds + 1):
        critique = critic_agent(lm, context, draft, low=low, high=high)
        iterations.append({"round": round_index, "draft": draft, "critique": critique})
        draft = write_agent(
            lm, context, previous=draft, critique=critique, low=low, high=high
        )
    draft = enforce_budget(lm, context, draft, low=low, high=high)

    judge = judge_agent(lm, context, draft, low=low, high=high)
    scores, weighted = score_script(judge)
    checks = deterministic_checks(
        draft,
        duration=args.duration,
        brief=f"{brief}\n{sources}\n{args.topic or ''}",
        allow_unverified_claims=args.allow_unverified_claims,
    )

    failures: list[str] = []
    if weighted < args.threshold:
        failures.append(f"weighted score {weighted:g} < {args.threshold:g}")
    low_criteria = [key for key, value in scores.items() if value < args.min_criterion]
    if low_criteria:
        failures.append(
            f"criteria below {args.min_criterion:g}: "
            + ", ".join(f"{key}={scores[key]:g}" for key in low_criteria)
        )
    if not checks["within_budget"]:
        failures.append(
            f"word count {checks['word_count']} outside budget "
            f"{checks['word_budget']['low']}-{checks['word_budget']['high']}"
        )
    if checks["weak_opener"]:
        failures.append("weak opening line")
    if checks["hook_too_long"]:
        failures.append(f"hook is {checks['hook_words']} words (max 16)")
    if checks["unverified_claims"]:
        failures.append(
            "unverified statistical claims: " + ", ".join(checks["unverified_claims"])
        )
    if judge.get("unsupported_claims") and not args.allow_unverified_claims:
        failures.append(f"judge flagged unsupported claims: {judge['unsupported_claims']}")
    passed = not failures

    script_path = work / "script.txt"
    script_path.write_text(draft + "\n", encoding="utf-8")
    script_hash = sha256_text(script_path.read_text(encoding="utf-8"))

    score_payload = {
        "status": "ready_for_confirmation" if passed else "needs_revision",
        "slug": args.slug,
        "topic": args.topic or args.slug.replace("-", " ").title(),
        "genre": args.genre,
        "platform": args.platform,
        "target_duration_s": args.duration,
        "scores": scores,
        "weighted_total": weighted,
        "threshold": args.threshold,
        "min_criterion": args.min_criterion,
        "checks": checks,
        "judge": judge,
        "failures": failures,
        "script_sha256": script_hash,
        "rounds": args.rounds,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    (work / "script_score.json").write_text(
        json.dumps(score_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (work / "script_iterations.json").write_text(
        json.dumps(
            {
                "topic": score_payload["topic"],
                "drafts": iterations,
                "final_script": draft,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (work / "script_review.md").write_text(
        render_review_markdown(
            slug=args.slug,
            topic=score_payload["topic"],
            genre=args.genre,
            platform=args.platform,
            duration=args.duration,
            draft=draft,
            checks=checks,
            scores=scores,
            weighted=weighted,
            judge=judge,
            iterations=iterations,
            passed=passed,
            threshold=args.threshold,
            min_criterion=args.min_criterion,
        ),
        encoding="utf-8",
    )
    # A fresh draft always invalidates any earlier approval.
    (work / "script_approval.json").unlink(missing_ok=True)

    print(
        json.dumps(
            {
                "status": score_payload["status"],
                "slug": args.slug,
                "weighted_total": weighted,
                "threshold": args.threshold,
                "scores": scores,
                "failures": failures,
                "word_count": checks["word_count"],
                "word_budget": checks["word_budget"],
                "script": str(script_path),
                "review": str(work / "script_review.md"),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    if not passed:
        print("SCRIPT NOT READY. Fix the failures above (add --rounds or --from-file) and rerun.")
        return 2

    print("\n===== SCRIPT READY FOR USER CONFIRMATION =====")
    print(draft)
    print("==============================================")
    print(
        f"\nShow this script and scorecard to the user. If they approve, run:\n"
        f"  .venv/bin/python scripts/script_forge.py --slug {args.slug} --approve\n"
        f"If they request changes, rerun with their feedback in --brief."
    )
    return 0


def show_state(args: argparse.Namespace) -> int:
    work = ROOT / "work" / args.slug
    script = work / "script.txt"
    if not script.exists():
        raise SystemExit(f"No script found at {script}")
    print("===== SCRIPT =====")
    print(script.read_text(encoding="utf-8").strip())
    print("==================")
    score_path = work / "script_score.json"
    if score_path.exists():
        score = json.loads(score_path.read_text(encoding="utf-8"))
        print(
            json.dumps(
                {
                    "status": score.get("status"),
                    "weighted_total": score.get("weighted_total"),
                    "scores": score.get("scores"),
                    "failures": score.get("failures"),
                },
                indent=2,
            )
        )
    approval_path = work / "script_approval.json"
    print(
        "Approval: "
        + (
            json.loads(approval_path.read_text(encoding="utf-8")).get("status", "unknown")
            if approval_path.exists()
            else "not approved"
        )
    )
    return 0


def approve(args: argparse.Namespace) -> int:
    work = ROOT / "work" / args.slug
    script_path = work / "script.txt"
    score_path = work / "script_score.json"
    if not script_path.exists() or not score_path.exists():
        raise SystemExit(
            "No scored script found. Run script_forge.py for this slug first."
        )
    score = json.loads(score_path.read_text(encoding="utf-8"))
    if score.get("status") != "ready_for_confirmation":
        raise SystemExit(
            "Script did not pass quality scoring; cannot approve. Failures: "
            + "; ".join(score.get("failures", []))
        )
    current_hash = sha256_text(script_path.read_text(encoding="utf-8"))
    if current_hash != score.get("script_sha256"):
        raise SystemExit(
            "script.txt changed since it was scored. Rerun script_forge.py and re-confirm."
        )
    approval = {
        "status": "approved",
        "slug": args.slug,
        "script_sha256": current_hash,
        "weighted_total": score.get("weighted_total"),
        "approved_at": datetime.now(timezone.utc).isoformat(),
    }
    (work / "script_approval.json").write_text(
        json.dumps(approval, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "ok": True,
                "approval": str(work / "script_approval.json"),
                "script_sha256": current_hash,
                "next": "Run TTS + transcription, then build the composition.",
            },
            indent=2,
        )
    )
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Write, critique, score, and approve a Reel script before production"
    )
    ap.add_argument("--slug", required=True)
    ap.add_argument("--topic", default=None)
    ap.add_argument("--genre", choices=["finance", "comedy", "education", "general"], default="general")
    ap.add_argument("--platform", choices=["instagram", "youtube"], default="instagram")
    ap.add_argument("--duration", type=float, default=25.0, help="Target duration in seconds")
    ap.add_argument("--rounds", type=int, default=3, help="Critic/revision rounds before judging")
    ap.add_argument("--threshold", type=float, default=8.0, help="Passing weighted score out of 10")
    ap.add_argument("--min-criterion", type=float, default=6.0)
    ap.add_argument("--brief", default="", help="Extra context or facts for the writer")
    ap.add_argument("--brief-file", type=Path, default=None)
    ap.add_argument("--source", default="", help="Allowed sources/facts for numeric claims")
    ap.add_argument("--from-file", type=Path, default=None, help="Start from an existing script")
    ap.add_argument("--overwrite", action="store_true", help="Allow forging over existing audio")
    ap.add_argument(
        "--allow-unverified-claims",
        action="store_true",
        help="Explicitly allow statistical claims not present in the brief/sources",
    )
    ap.add_argument("--approve", action="store_true", help="Record user approval of the scored script")
    ap.add_argument("--show", action="store_true", help="Print the current script and score")
    args = ap.parse_args()

    if args.show:
        raise SystemExit(show_state(args))
    if args.approve:
        raise SystemExit(approve(args))
    raise SystemExit(run_forge(args))


if __name__ == "__main__":
    main()
