# BizBot - AI-Powered Business Automation Assistant

Round-1 assessment project for the Codenixia AI / LLM / Automation Internship.
A web app where visitors chat with an AI assistant, submit their details as a lead, and trigger an automation
workflow that drafts and sends a personalised email. An admin dashboard shows all leads, chats and workflow logs.

**Live demo:** `<paste your Render URL>`  |  **Demo video:** `<paste link>`

## Modules (mapped to the brief)

| Required module | Implementation |
|---|---|
| AI assistant / chatbot | `/api/chat` - retrieves relevant facts from `knowledge_base.json` (RAG) and asks Gemini to answer using only that context |
| Lead capture | Form on the home page -> `/api/lead` with server-side validation |
| Data storage | SQLite (`leads`, `chats`, `automation_logs` tables) |
| Automation workflow | Lead saved -> AI email drafted -> sent via SMTP -> admin notified -> every step logged |
| Dashboard / admin | `/admin` (password protected): stats, leads, automation log, chats, CSV export |
| Deployment | `Dockerfile` + `render.yaml`, served with gunicorn |

## Architecture

![architecture](docs/architecture.svg)

```mermaid
flowchart LR
  V[Visitor browser] -->|chat| F[Flask app]
  V -->|lead form| F
  F --> K[(knowledge_base.json)]
  F -->|prompt + context| G[Gemini API]
  F --> D[(SQLite)]
  F -->|background thread| W[Automation workflow]
  W --> G
  W -->|SMTP| E[Email to lead + admin]
  W --> D
  A[Admin browser] --> F
```

## Tech stack
Python 3.12, Flask, SQLite, Gemini REST API (via `requests`), vanilla JS, gunicorn, Docker, Render.

## Project structure
```
app.py                 routes, retrieval, LLM call, workflow
knowledge_base.json    facts the chatbot may use (edit this!)
templates/  static/    HTML pages, CSS, JS
tests/test_app.py      automated tests (pytest)
Dockerfile render.yaml deployment
docs/architecture.svg  architecture diagram
```

## Setup (local)
```bash
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # then fill in values
python app.py                                         # http://localhost:5000
pytest                                                # run tests
```

## Configuration (`.env`)
| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Free key from Google AI Studio. Without it the bot falls back to knowledge-base answers |
| `GEMINI_MODEL` | Model name (default `gemini-flash-latest`) |
| `ADMIN_PASSWORD`, `SECRET_KEY` | Admin login and session signing |
| `SMTP_USER`, `SMTP_PASSWORD`, `ADMIN_EMAIL` | Email automation (Gmail App Password). Without them, emails are drafted and logged but not sent |

## Usage
1. Open the home page, ask questions in the chat.
2. Submit the lead form.
3. Open `/admin`, sign in, and watch the lead and the automation steps appear.

## Deploy on Render
Push to GitHub -> Render -> New Web Service -> select repo -> add environment variables -> deploy.
Health check path: `/health`.

## Design decisions and limitations
- Retrieval is keyword-based to stay simple and explainable; a vector DB (embeddings) is the natural upgrade.
- SQLite on a free host can lose data on redeploy; use a persistent disk or Postgres/MongoDB in production.
- The workflow uses a background thread; a task queue (Celery/RQ) would be the production choice.
- Admin login has no rate limiting yet.
