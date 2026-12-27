# Jidou

[![CI](https://github.com/jamesbconner/jidou/actions/workflows/ci.yml/badge.svg)](https://github.com/jamesbconner/jidou/actions/workflows/ci.yml)
[![CodeQL](https://github.com/jamesbconner/Jidou/actions/workflows/codeql.yml/badge.svg)](https://github.com/jamesbconner/Jidou/actions/workflows/codeql.yml)
[![Coverage](https://codecov.io/gh/jamesbconner/Jidou/graph/badge.svg)](https://codecov.io/gh/jamesbconner/Jidou)
[![Socket: Active](https://img.shields.io/badge/Socket-Active-brightgreen)](https://socket.dev)
[![License: MIT](https://img.shields.io/github/license/jamesbconner/Jidou)](LICENSE)

[![Version](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fjamesbconner%2FJidou%2Fmain%2Fpyproject.toml&query=%24.project.version&label=version)](CHANGELOG.md)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Fjamesbconner%2FJidou%2Fmain%2Fpyproject.toml)](https://www.python.org/)
[![React](https://img.shields.io/github/package-json/dependency-version/jamesbconner/Jidou/react?filename=frontend%2Fpackage.json)](https://react.dev/)
[![TypeScript](https://img.shields.io/github/package-json/dependency-version/jamesbconner/Jidou/dev/typescript?filename=frontend%2Fpackage.json)](https://www.typescriptlang.org/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)

Jidou ("自動", *automatic*) is a self-hosted TV show and anime management system. It tracks shows via [TMDB](https://www.themoviedb.org/), scans remote SFTP servers for downloaded files, matches files to episodes using an LLM or heuristic fallback, and routes them to your local library — with real-time progress streaming to the browser.

![Dashboard overview](docs/screenshots/dashboard-overview.png)

---

## Quick start

```bash
cp .env.example .env      # set TMDB_API_KEY at minimum
docker compose --profile default up --build -d
docker compose exec jidou-api alembic upgrade head
```

Open http://localhost:3100

---

## Documentation

| | |
|--|--|
| [Quickstart](docs/quickstart.md) | Clone → configure → running in 5 minutes |
| [Setup](docs/setup.md) | Docker, bare-metal, all env vars, SFTP, auth |
| [Features](docs/features.md) | Scanning, matching, routing, watchlist, watched tracking, RSS, import |
| [API Reference](docs/api.md) | REST endpoints, authentication, WebSocket |
| [Architecture](docs/architecture.md) | Design decisions and system structure |
| [Matching Pipeline](docs/matching-pipeline.md) | How a file gets resolved to a show/episode — both the SFTP and path-import pipelines, in detail |
| [Developer Guide](docs/developer.md) | Tooling, conventions, make.py, contributing |
| [Troubleshooting](docs/troubleshooting.md) | Common failures with diagnosis and fixes |

---

## Tech stack

| Layer | Technology |
|-------|-----------|
| API | FastAPI + Uvicorn, Python 3.15 |
| Workers | Celery 5 |
| Database | PostgreSQL 16, SQLAlchemy 2 (async), Alembic |
| Cache / Broker | Redis 7 |
| Frontend | React 19, Vite 8, TypeScript, TailwindCSS 4, TanStack Query |
| Containers | Docker, Docker Compose |
| Quality | ruff, mypy (strict), bandit, pytest, Vitest |
