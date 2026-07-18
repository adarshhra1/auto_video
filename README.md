# AI Documentary Studio

A production-grade automated pipeline that generates polished educational YouTube documentaries from a single topic input. Optimized for high-throughput generation using n8n workflow orchestration, FastAPI stage endpoints, and real DALL-E 3 illustration rendering with automatic background removal.

```
Topic -> Research -> Script -> Storyboard -> Style -> Assets -> Illustration -> Metadata
```

---

## Architecture and Key Features

### 1. n8n Workflow Orchestration
The pipeline is designed to run asynchronously using n8n as the central orchestrator. n8n dispatches requests to individual stage-granular endpoints, polls progress, handles retries, and returns structured success/failure responses.

### 2. Stage-Granular API
FastAPI exposes endpoints for every step of the creative pipeline, enabling external orchestrators to execute and retry stages independently:
- POST /stage/research
- POST /stage/script
- POST /stage/storyboard
- POST /stage/style
- POST /stage/assets
- POST /stage/illustration
- POST /stage/metadata

### 3. Real Illustration Generation
The illustration agent calls OpenAI's DALL-E 3 API to generate consistent graphical assets. For character assets, the pipeline automatically strips background colors using the rembg library to produce transparent PNG files suitable for overlay and video animation.

### 4. Cross-Project Character Cache
To control API costs and ensure stylistic continuity across documentaries, character and animal assets are registered in a global Character Library. Subsequent generation requests check this library before calling DALL-E 3, reusing existing files when matches are found.

### 5. Resiliency Layer
- Tenacity-based retry handlers wrap LLM, image generation, and external HTTP operations.
- Safe file I/O operations write state atomically via temporary files.
- Automated validation checks inspect inputs/outputs at stage boundaries to catch discrepancies.
- Structured JSON lines are logged to logs/pipeline.log alongside rich console reporting.

---

## Quick Start

### 1. Setup the Environment
Clone the repository and run the bootstrap script to configure the Python virtual environment and install dependencies:

```bash
bash setup.sh
source venv/bin/activate
```

### 2. Configure Environment Variables
Copy .env.example to .env and configure your credentials:

```bash
# Add your OpenAI API key
OPENAI_API_KEY=sk-your-openai-api-key
```

### 3. Run the n8n Stack
Ensure Docker is installed, then launch the n8n and PostgreSQL services:

```bash
docker compose up -d
```
Access the n8n UI at http://localhost:5678 (admin / documentary2024) and import the workflow defined in n8n/workflow.json.

### 4. Run the API Server
Launch the FastAPI development server:

```bash
uvicorn api.server:app --reload --port 8000
```

---

## CLI Usage

You can also run the pipeline locally via the CLI interface:

```bash
# Run the complete pipeline for a topic
python main.py --topic "Mahabharata"

# Perform a dry run (plans script and assets without calling DALL-E 3)
python main.py --topic "Mahabharata" --dry-run

# Skip Phase 3-5 stub stages
python main.py --topic "Mahabharata" --skip-stubs

# Resume an interrupted project
python main.py --topic "Mahabharata" --resume

# List all projects in progress
python main.py --list

# List all registered assets in the character library
python main.py --library
```

---

## Output Directory Structure

```
projects/
  mahabharata/
      director/state.json       - Global project state (resumable)
      logs/pipeline.log         - Structured JSON logging events
      research/
         timeline.json         - Chronological timeline
         characters.json       - Character definitions
         locations.json        - Key locations
         glossary.json         - Historical term glossary
         bibliography.json     - Scholarly references
      script/script.json        - Complete narrator script
      scenes/scene_001.json     - Scene-specific storyboard directives
      storyboard/storyboard.json
      style/style_bible.json    - Visual style guide and color palette
      assets/
         asset_manifest.json    - Deduplicated visual assets specification
         raw/                   - Raw DALL-E 3 outputs
         transparent/           - Transparent cutouts after background removal
      metadata/metadata.json    - SEO title, description, tags, and timestamps
```

---

## Development Status

| Stage | Status | Components |
|---|---|---|
| Phase 1 | Complete | Research, Script, Storyboard, Style, Assets, Metadata |
| Phase 2 | Complete | n8n orchestration, real DALL-E 3 generation, rembg cutouts, character library |
| Phase 3 | Stub | ElevenLabs narration, Remotion/GSAP animations, Music, SFX |
| Phase 4 | Stub | FFmpeg video render, Subtitles, Thumbnail generation |
| Phase 5 | Stub | Quality control checks, automated YouTube upload |
