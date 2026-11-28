# company-knowledge-assistant

An AI assistant that answers questions from your company's documents. It runs locally, at no cost.

## Prerequisites

- Git.
- Docker with Compose v2.24 or newer. Check with `docker compose version`.
- For native runs and tests only: [uv](https://docs.astral.sh/uv/) and Node 26.

## Getting started

```bash
git clone <repo-url> company-knowledge-assistant
cd company-knowledge-assistant
cp .env.example .env        # optional: built-in defaults apply without it
docker compose up --build
```

Open http://localhost:5173. The app shell appears, and the badge reads **Backend: healthy** once the backend is ready.

The first build downloads the base images and dependencies, so it takes a few minutes. Later starts are faster.

Stop the app with `Ctrl+C`, or `docker compose down`. Your data is kept in the `app-data` volume between runs.

## Configuration

All settings live in `.env`, and [.env.example](.env.example) explains each one. If you skip the copy step, the backend logs a "no .env file found; using built-in defaults" notice and starts anyway.

After editing `.env`, restart the stack with `docker compose up -d`.

`.env` is git-ignored, so your settings and API keys stay on your machine. The backend never writes an API key to its logs, its error messages or the health endpoint.

## Choosing a language model

`LLM_PROVIDER` in `.env` picks where answers come from. The badge in the web interface shows the active provider and model, and whether the model is available. An unavailable model never makes the backend unhealthy.

| `LLM_PROVIDER` | What it uses | Needs |
|---|---|---|
| `ollama` (default) | A local model served by [Ollama](https://ollama.com) | Ollama running, with `OLLAMA_MODEL` pulled |
| `openai_compat` | A hosted model behind an OpenAI-compatible API | A base URL, an API key and a model name |
| `fake` | Fixed canned replies, no model at all | Nothing |

After changing `.env`, restart: `docker compose up -d`, or stop and start `uv run python -m app` when you run without Docker.

### Local model with Ollama (default)

Install Ollama on your machine, then download the default model:

```bash
ollama pull llama3.2:3b
```

The containers reach it at `http://host.docker.internal:11434`, which works without extra setup on Docker Desktop. On Linux, or in WSL2 without Docker Desktop, see [Containers cannot reach a host Ollama](#containers-cannot-reach-a-host-ollama).

To use another model, set `OLLAMA_MODEL` in `.env` and pull that model. [ADR-001](docs/adr/001-local-model.md) explains why `llama3.2:3b` is the default.

### Bundled Ollama (no install)

If you don't want to install Ollama, start the app with a bundled Ollama container instead:

```bash
docker compose -f compose.yml -f compose.ollama.yml up --build
```

On the first run, the one-off `ollama-pull` container downloads `OLLAMA_MODEL` (about 2 GB) and exits. The model is kept in the `ollama-models` volume, so later starts skip the download. The health check result is cached for 60 seconds, so the badge can still read `unavailable` for up to a minute after the download finishes.

Stop it with the same files: `docker compose -f compose.yml -f compose.ollama.yml down`. The plain `docker compose up` never starts Ollama and never downloads a model.

### Hosted model (`openai_compat`)

Any API that follows the OpenAI chat completions format works. For example, with the free tier of [Groq](https://console.groq.com):

```bash
LLM_PROVIDER=openai_compat
OPENAI_COMPAT_BASE_URL=https://api.groq.com/openai/v1
OPENAI_COMPAT_API_KEY=<your key>
OPENAI_COMPAT_MODEL=<a model from the provider's model list>
```

If any of the three `OPENAI_COMPAT_*` values is missing, the backend refuses to start and names the missing one.

### Checking the model from the command line

The dev check sends one prompt through the active provider and streams the reply:

```bash
cd backend && uv run python -m app.llm.check "Say hello"
```

When the app runs in Docker, run it inside the backend container:

```bash
docker compose exec backend uv run --no-sync python -m app.llm.check "Say hello"
```

It prints the provider and model, then the reply. It exits with 0 on success, 1 when the provider fails (the reason goes to stderr) and 2 when the configuration is invalid.

## Documents

The **Documents** page holds the library the assistant will answer from. Drag files onto the drop area, or click it to choose them. Each file shows its own upload progress, then joins the table, newest first. Click a document's name to open its details: its pieces with their headings and page ranges, and the **Download**, **Re-process** and **Delete** buttons. Each table row also has a **Download** link.

Demo files to try are in [samples/](samples/README.md).

### Supported files and the size limit

| Type | Extensions |
|---|---|
| PDF (with a text layer) | `.pdf` |
| Word | `.docx` |
| Markdown | `.md`, `.markdown` |
| Plain text | `.txt` |

The type is checked against the file's content as well as its extension, so a renamed file of another kind is rejected. Scanned PDFs that hold only images of text have nothing to read, so they fail with `no extractable text`.

Files can be up to 25 MB (1 MB = 1 048 576 bytes). To change the limit, set `MAX_UPLOAD_MB` in `.env` to a whole number from 1 to 1024, then restart with `docker compose up -d`. The new limit applies to the next upload.

Uploading a file whose content is already in the library is refused, whatever its name.

### Statuses

| Status | Meaning |
|---|---|
| `pending` | The upload was accepted and the file is stored. It waits its turn, because documents are processed one at a time. |
| `processing` | The text is being read and split into pieces. |
| `ready` | Done. The pieces are listed in the document's details. |
| `failed` | The document could not be processed. The message says why. The file stays in the library, where you can download, re-process or delete it. |

The table updates by itself; you never need to reload the page.

### Rejection and failure messages

A rejected upload shows its message next to the file in the upload list, and nothing is stored:

| Message | Why |
|---|---|
| `This file is already in the library as "<name>".` | The same content is already in the library, possibly under another name. If that document failed, ` Re-process it instead.` is added. |
| `The file is larger than the 25 MB limit.` | The file is over `MAX_UPLOAD_MB` (the number in the message follows the setting). |
| `This file type is not supported. Supported types: PDF, DOCX, Markdown (.md, .markdown), plain text (.txt).` | The extension is not supported, or the content does not match it. |
| `The file is empty.` | The file has 0 bytes. |
| `Upload failed —` with **Retry** | The upload did not reach the backend, for example because it is not running. Nothing was stored; choose **Retry**. |

A document that was accepted but could not be processed is marked `failed` with one of these messages:

| Message | Why |
|---|---|
| `no extractable text` | The file holds no text, for example a scanned PDF of images only. |
| `the file is password-protected` | The PDF or DOCX is encrypted. Remove the password and upload it again. |
| `the file could not be read` | The file is damaged or not a valid file of its type. |
| `processing was interrupted` | The backend stopped while the document was waiting or being processed. Choose **Re-process**. |

**Re-process** is available for `ready` and `failed` documents. While a document is `pending` or `processing` it is disabled, and the API answers `This document is already being processed.`

### Pieces and chunk settings

Processing splits each document into pieces of whole sentences. Every heading starts a new piece, and each piece records its heading and, for PDFs, the pages it comes from. Two settings in `.env` control the size:

| Setting | Default | Meaning |
|---|---|---|
| `CHUNK_TARGET_TOKENS` | `500` | Largest size of one piece, in tokens (a token is about three-quarters of an English word). 50 to 8192. |
| `CHUNK_OVERLAP_TOKENS` | `50` | How much of the end of one piece is repeated at the start of the next, within a section. 0 or more, and below `CHUNK_TARGET_TOKENS`. |

If the overlap is not below the target, the backend refuses to start with `Invalid configuration: CHUNK_OVERLAP_TOKENS must be less than CHUNK_TARGET_TOKENS.`

Changed chunk settings apply only to documents processed afterwards. Documents already in the library keep their pieces until you choose **Re-process** on them.

### Uploading from the command line

```bash
curl -F file=@samples/pump-manual.pdf localhost:8000/api/documents
```

The backend answers `202` with the new document, in status `pending`, or with an error whose `message` is one of the rejection messages above. List the library with `curl -s localhost:8000/api/documents`. If you changed `BACKEND_PORT`, use that port instead of 8000.

### Where files are stored

Everything lives in the data directory, `DATA_DIR` (the `app-data` volume, mounted at `/data`, under Docker; `backend/data` by default when you run without Docker, since `./data` is relative to `backend/`):

```text
DATA_DIR/
├── knowledge.sqlite3     # the library: documents and their pieces
├── files/<sha256>        # the original uploads, named by the SHA-256 of their content
└── tmp/                  # uploads in progress; emptied at every start
```

The original file is kept byte for byte, and **Download** returns it under its original name. Deleting a document removes its row, its pieces and its stored file. `docker compose down` keeps the volume; `docker compose down -v` deletes it, and the whole library with it.

## Troubleshooting

### Containers cannot reach a host Ollama

The badge reads `LLM: ollama · llama3.2:3b — unavailable (cannot reach http://host.docker.internal:11434 (is Ollama running?))`, even though `curl http://localhost:11434/api/version` works on your machine.

On Linux, and in WSL2 without Docker Desktop, Ollama listens on `127.0.0.1` only, so containers cannot reach it. Make it listen on all interfaces with a systemd override:

```bash
sudo systemctl edit ollama.service
```

Add these lines, then save:

```ini
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
```

```bash
sudo systemctl daemon-reload
sudo systemctl restart ollama
```

Other machines on your network can then reach Ollama too. Block port 11434 in your firewall if that matters to you. Alternatively, use the [bundled Ollama](#bundled-ollama-no-install), which needs no host setup.

### Model not found

The badge reads `unavailable (model 'llama3.2:3b' not found; run: ollama pull llama3.2:3b)`. Ollama is running, but the model in `OLLAMA_MODEL` has not been downloaded. Run the `ollama pull` command shown. `ollama list` shows the models you have.

### Hosted provider errors

- `provider rejected the API key (HTTP 401)`, or `HTTP 403`: the key in `OPENAI_COMPAT_API_KEY` is wrong, expired or revoked. Create a new key in the provider's console, update `.env` and restart.
- `provider rate limit reached (HTTP 429)`: you have used up the free tier's request or token limit. Wait for the limit to reset, which is usually a minute for per-minute limits and the next day for daily ones, or switch to `ollama`.
- `model '…' not found at …`: `OPENAI_COMPAT_MODEL` does not match a model the provider offers. Copy the exact name from the provider's model list.

### Port 5173 or 8000 is already in use

Another program on your machine is using the port. Depending on your system, you see one of two symptoms:

- **Linux or macOS:** `docker compose up` fails with `port is already allocated`.
- **WSL2 with Docker Desktop:** the stack starts without an error, but http://localhost:5173 shows the other program instead of the app. Docker Desktop cannot see programs that listen inside WSL. If you stop the other program instead, the port can stay unreachable from WSL until you run `docker compose restart frontend`.

In both cases, pick a free port in `.env`, then run `docker compose up` again:

```bash
FRONTEND_PORT=5174    # the app is then at http://localhost:5174
BACKEND_PORT=8001     # if port 8000 is the one in use
```

## Running without Docker

Run the backend and the frontend in two terminals, from the repository root. The backend reads the `.env` at the repository root.

```bash
# Terminal 1: backend on http://localhost:8000
cd backend && uv run python -m app
```

```bash
# Terminal 2: frontend on http://localhost:5173
cd frontend && npm ci && npm run dev
```

`FRONTEND_PORT` and `BACKEND_PORT` apply only to Docker. The frontend sends `/api` requests to `API_PROXY_TARGET` (default `http://localhost:8000`).

## Tests

Run the checks from the repository root. They need uv and Node 26, but no Docker.

```bash
# Backend: tests, then lint
cd backend && uv run pytest && uv run ruff check .
```

```bash
# Frontend: tests, lint, then the type check and production build
cd frontend && npm test && npm run lint && npm run build
```

The tests never need a language model, and never call one. Every backend test runs on the `fake` provider, which returns fixed canned replies, whatever `LLM_PROVIDER` says in your `.env` or your shell. Tests also ignore your `.env` and every setting exported in your shell, and each test gets its own empty data directory.

A network guard blocks every outgoing connection during the backend tests. A test that tries to open one fails with `NetworkBlockedError`, which names the address it tried to reach. Tests of the Ollama and hosted providers use a mocked HTTP transport instead of a real server. The frontend tests mock `fetch`.

### API types

The frontend's TypeScript types for the backend API are generated from the backend's OpenAPI schema and committed in `frontend/src/api/`. After you change a backend response model, regenerate them and commit the result:

```bash
cd frontend && npm run gen:api
```

CI runs the same command and fails with `API contract types are stale` when the committed types do not match the backend. CI also runs the backend and frontend checks above, and starts the stack with `docker compose` to check that it becomes healthy.
