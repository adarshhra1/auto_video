# n8n Setup Instructions

## 1. Start n8n with Docker

```bash
cd /Users/adarsh/Everything/YT
docker compose up -d
```

Wait ~15 seconds for PostgreSQL and n8n to start.

## 2. Open n8n

Navigate to: **http://localhost:5678**

Login credentials:
- Username: `admin`
- Password: `documentary2024`

## 3. Import the Workflow

1. Click the **+** icon (top left) to create a new workflow
2. Click the **⋮** (three dots) menu → **Import from File**
3. Select: `n8n/workflow.json`
4. Click **Save** and name it "AI Documentary Studio"

## 4. Start the FastAPI Server

In a new terminal:

```bash
cd /Users/adarsh/Everything/YT
source venv/bin/activate
uvicorn api.server:app --reload --port 8000
```

Verify it's running:
```bash
curl http://localhost:8000/health
```

## 5. Configure n8n to Reach the API

On Mac, Docker containers reach the host via `host.docker.internal`.
The workflow is already configured to use `http://host.docker.internal:8000`.

If that doesn't work, find your host IP:
```bash
ipconfig getifaddr en0
```
Then update the HTTP Request nodes in n8n to use that IP instead.

## 6. Activate the Workflow

In the n8n UI, toggle the workflow to **Active** (top right).

## 7. Trigger the Pipeline

### Option A — via n8n UI
Click **Test Workflow** and send the test payload:
```json
{"topic": "Mahabharata"}
```

### Option B — via curl (webhook)
```bash
# Get your production webhook URL from the Webhook node in n8n
curl -X POST http://localhost:5678/webhook/documentary-studio \
  -H "Content-Type: application/json" \
  -d '{"topic": "Mahabharata"}'
```

### Option C — via FastAPI directly (bypasses n8n)
```bash
# Run the full pipeline without n8n
python main.py --topic "Mahabharata"

# Or call a single stage:
curl -X POST http://localhost:8000/stage/research \
  -H "Content-Type: application/json" \
  -d '{"topic": "Mahabharata"}'
```

## 8. Monitor Progress

- **n8n Execution Log**: http://localhost:5678 → Executions tab
- **Project State**: `cat projects/mahabharata/director/state.json | python -m json.tool`
- **Pipeline Logs**: `tail -f projects/mahabharata/logs/pipeline.log | python -m json.tool`
- **API Status**: `curl http://localhost:8000/status/mahabharata`

## 9. Stop n8n

```bash
docker compose down
```

Data is persisted in Docker volumes (`postgres_data`, `n8n_data`).

## Troubleshooting

**n8n can't reach the API:**
- Ensure FastAPI is running on port 8000
- On Mac: `host.docker.internal` should resolve automatically
- Test: `docker exec documentary_n8n curl http://host.docker.internal:8000/health`

**Workflow import fails:**
- Ensure the n8n version matches (we use latest). Try importing via clipboard:
  `cat n8n/workflow.json | pbcopy` → Import from Clipboard in n8n UI

**Illustration stage times out:**
- DALL-E 3 can be slow for many assets. The n8n timeout is set to 10 minutes.
- Use `--dry-run` mode to plan without generating: add `"dry_run": true` to the illustration stage body.
