# ASA · Autonomous Security Analyst

A local-first defensive security workspace with React, TypeScript, Vite, Lucide, Recharts, Leaflet, a **FastAPI** backend (`Python 3.12+ / 3.15`), and **MongoDB** (`PyMongo AsyncMongoClient`, compatible with MongoDB Atlas and local MongoDB). The eight project pages share the same project context.

## Prerequisites & Setup on macOS, Linux, or Windows

1. **Python 3.12+** (tested on Python 3.15.2) and **Node.js 22.13+** (for the Vite frontend build/dev server).
2. **MongoDB** (local `mongod` or **MongoDB Atlas** cluster).
3. Configure `.env` from `.env.example` and set `MONGO_URI` and `MONGODB_DATABASE`:

```sh
cp .env.example .env
# Edit .env and set MONGO_URI=mongodb+srv://<username>:<password>@<cluster>/<database>?authSource=admin&retryWrites=true&w=majority
```

Percent-encode reserved characters in MongoDB usernames and passwords before placing them in `MONGO_URI`. Atlas SRV connections default to `authSource=admin`; set `authSource` explicitly if the database user authenticates elsewhere. Shell-provided environment variables override values from the root `.env`.

4. Install Python and Node dependencies:

```sh
export PATH="$HOME/.local/node/bin:$PATH"
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
npm install
```

## Migrating Existing SQLite Data to MongoDB

If you have historical ASA records in `data/asa.sqlite`, migrate them safely into MongoDB without deleting or modifying the SQLite database:

```sh
npm run migrate:mongo
```

The migration script (`scripts/migrate_sqlite_to_mongodb.py`) is idempotent: it preserves user IDs, scrypt password hashes, OTP challenges, sessions, projects, files, scans, events, chats, and proposals, and updates MongoDB sequence counters safely on reruns.

## Run Commands

- `npm run dev` starts both the FastAPI backend (`http://127.0.0.1:4010`) and Vite frontend (`http://127.0.0.1:5173`).
- `npm run dev:backend` starts only the FastAPI backend with auto-reload.
- `npm run dev:frontend` starts only the Vite frontend dev server.
- `npm run typecheck` runs TypeScript strict checking (`tsc --noEmit`).
- `npm run build` compiles the production frontend into `frontend/dist`.
- `npm start` starts FastAPI serving the compiled `frontend/dist` bundle on `http://127.0.0.1:4010`.
- `npm test` runs the backend `pytest` suite (including real MongoDB tests when `MONGO_URI` / `MONGODB_URI` or `TEST_MONGO_URI` is set).

Register, take the local development OTP from the server terminal (`[ASA AUTH] Development OTP`), verify, then sign in.

## First project

1. Open **Your Security Projects** after sign-in. **Try sample project** creates a Checkout API snapshot with three scanned source revisions and four clearly labelled illustrative incidents. Use **Open project** to enter Overview.
2. For your own project, select **Create project** and choose a local source folder, or **Connect repository** and enter a public GitHub `owner/repository` or full GitHub URL (`https://github.com/owner/repository`). Both paths import a snapshot. GitHub access uses the public API (or an optional server-side `GITHUB_TOKEN` configured in `.env` for higher rate limits). Snapshot updates are manual through **Code Security → Update source**.
3. Click **Scan project**. The in-process scanner matches five source patterns covering TLS verification, dynamic evaluation, HTML insertion, weak digests, and cookie flags. Inspect the full file, line, and evidence before deciding whether a finding applies. A score of 100 means no configured rule matched.
4. Supported input includes JS, JSX, TS, TSX, MJS, CJS, Python, and JSON. Default import limits allow up to **1,000 files**, **512 KB per file**, and **20 MB total** source size (configurable via `IMPORT_MAX_FILES`, `IMPORT_MAX_FILE_BYTES`, `IMPORT_MAX_TOTAL_BYTES`, `IMPORT_REQUEST_LIMIT_BYTES`, `GITHUB_CONCURRENCY`, and `GITHUB_TIMEOUT_MS` in `.env`). Hidden paths, lockfiles (`*lock.json`), and dependency/build directories (`node_modules`, `dist`, `build`, `vendor`) are excluded.

## Model option 1 · API key

**Settings → Model → Cloud · API key**. Enter a Chat Completions-compatible model available to your account, enter the key, and save. The browser keeps a supplied key only in memory for this project. A page reload clears it. Alternatively, set `OPENAI_API_KEY` server-side in `.env`. Restart after changing environment variables.

## Model option 2 · local Ollama

Install Ollama and pull a model:

```sh
ollama pull qwen2.5:3b
ollama list
```

Start the Ollama service if needed with `ollama serve`. In **Settings → Model**, choose **Local · Ollama**, enter the installed tag (for example `qwen2.5:3b` or `llama3.2`), and save. The backend calls `OLLAMA_URL/api/chat`, defaulting to `http://127.0.0.1:11434`.

## Project structure

| Path | Responsibility |
| --- | --- |
| `frontend/src/pages` | Account, project picker, and workspace screens |
| `frontend/src/layouts` | Authenticated workspace shell and navigation |
| `frontend/src/components` | Map, source controls, and accessible UI primitives |
| `frontend/src/context` | Shared workspace outlet context |
| `frontend/src/services` | Typed HTTP client and source-folder reader |
| `frontend/src/styles` | Application styling and responsive layout rules |
| `frontend/public` | Static artwork and bundled `world.geojson` dataset |
| `shared/types` | Shared TypeScript contracts |
| `backend/app/config` | Root `.env` loader, MongoDB & runtime settings validation |
| `backend/app/database` | Async MongoDB (`AsyncMongoClient`) lifecycle, indexes, counters, and ObjectId serialization |
| `backend/app/models` | Pydantic validation schemas and source/event/settings validators |
| `backend/app/repositories` | MongoDB collections CRUD (`users`, `otp_challenges`, `sessions`, `projects`, `project_files`, `scans`, `events`, `chats`, `proposals`) |
| `backend/app/services` | Scrypt + JWT + OTP/SMTP auth service, SAST scanner, and GitHub importer |
| `backend/app/ai` | Async `httpx` Ollama and OpenAI-compatible client and prompts |
| `backend/app/agents` | Security analyst agent context, chat, and fix proposal workflow |
| `backend/app/routes` | FastAPI routers (`/api/health`, `/api/auth`, `/api/ingest`, `/api/ai`, `/api`) |
| `backend/app/middleware` | CORS, same-site JSON guard, sliding-window rate limits, and session/JWT auth |
| `backend/tests` | Pytest API/migration tests and live MongoDB connectivity tests |
| `scripts` | Development process runner (`dev.mjs`) and SQLite-to-MongoDB migration (`migrate_sqlite_to_mongodb.py`) |
| `data` | Historical SQLite backup (`asa.sqlite`) |

Map data: Natural Earth (public domain), distributed through world-atlas (license in [licenses/world-atlas.txt](file:///Users/saireddy/Downloads/ASA/licenses/world-atlas.txt)).
