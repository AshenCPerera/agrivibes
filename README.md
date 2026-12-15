# AgriVibe

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Docker with Compose v2
- OpenAI and Pinecone API keys
- Copernicus Data Space OAuth client credentials

## Run locally

```bash
cd fieldsat
uv sync
cp .env.example .env
uv run fieldsat --transport http --port 8001
```

Optional, for the Market Agent (Case 1). The backend starts without it and says prices are unavailable:

```bash
cd market-mcp
uv sync
uv run market-mcp --transport http --port 8002
```

```bash
cd backend
uv sync
cp .env.example .env
uv run fastapi dev
```

```bash
cd frontend
uv sync
cp .env.example .env
AGRIVIBE_BACKEND_MODE=lesson2 uv run python app.py
```

## Run with Docker Compose

```bash
cp .env.example .env
docker compose up -d --build
```

The app runs at http://localhost:7860.

The market prices come from `market-mcp/src/market_mcp/data/prices.csv`, mounted read-only into the
`market` container. Edit it, then `docker compose restart market`: no rebuild needed.

## Deploy from GitHub Container Registry

Every push to `main` that changes a service builds its image and publishes it to GHCR
(`.github/workflows/images.yml`), tagged `latest` and `sha-<commit>`:
`ghcr.io/ashencperera/agrivibe-fieldsat`, `-market`, `-backend` and `-frontend`.
The server only pulls and runs them, so it builds nothing:

```bash
git clone https://github.com/AshenCPerera/agrivibes.git && cd agrivibes
# copy your .env here (never commit it)
docker compose -f compose.yaml -f compose.ghcr.yaml pull
docker compose -f compose.yaml -f compose.ghcr.yaml up -d
```

To update, run the same `pull` and `up -d` again. To run a known version, set
`AGRIVIBE_TAG=sha-<commit>`. Pushes to the `ghcr-images` test branch publish images tagged
`ghcr-images` instead of `latest`; run them with `AGRIVIBE_TAG=ghcr-images`. If the packages are private, sign in first with
`docker login ghcr.io -u <github-user>` and a token that has `read:packages`.

## Extensions

- **Case 1, Market Agent.** A fifth specialist, `ask_market_agent`, reads made-up paddy prices
  (Nadu and Samba, 6 weeks, LKR per kg) from the `market-mcp` server. It answers price questions and
  gives the Advisory Agent price evidence for "sell now or wait?". If the server is down, AgriVibe says
  price information is unavailable and never guesses a price.
- **Case 5, Ask First.** Before any specialist runs, a middleware checks whether a needed detail is
  missing (the field, the problem, or the variety) and asks one short question instead. The reply
  `status` is `needs_clarification`. Turn it off with `ASK_FIRST=false`; at most `MAX_CLARIFICATIONS`
  questions in a row.

Design notes: [docs/implementation-plan-case1-case5.md](docs/implementation-plan-case1-case5.md).

## Tests

```bash
cd backend && uv run pytest
cd frontend && uv run pytest
cd fieldsat && uv run pytest
cd market-mcp && uv run pytest
```

Evals (needs `OPENAI_API_KEY`):

```bash
cd backend
uv run python -m evals.run_evals --set smoke --runs 2 --no-langfuse --no-pinecone
uv run python -m evals.gate
```
