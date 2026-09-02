# cityzen_backend

FastAPI backend for the UrbanBetter Cityzen platform — auth (incl. Google
OAuth), role-based access for Admin / Hub Supervisor / Comms / Hub
Coordinator / Run Leader / Run Tracker / Runner, hubs & runs management,
S3-backed media, and an AI chat assistant.

## Status

Active foundation: password authentication, user dashboard statistics,
public run/readings APIs, and project creation/list/detail are implemented.
Hubs, communications, media, Google OAuth, and the AI assistant remain
scaffolded. Install with `pip install -e ".[dev]"` for local development.

## Projects

- `GET /projects` lists projects and supports optional `status` and `hub_id`
  filters.
- `GET /projects/{project_id}` returns one complete project.
- `POST /projects` creates a project for hub coordinators, run leaders,
  hub supervisors, administrators, and communications staff.

Creation accepts the project name, description, start/end dates, status,
one or more hubs, ordered stages with optional pictures, optional partners,
and one or more activations. Each activation is created in the existing
`runs` table with a `project_id` and `cct_status="draft"`; callers cannot
override that initial run status. Route, distance, time, and the remaining
normal-run details can be completed later through the run workflow.

## Layout

```
app/
├── core/         # settings, JWT/password hashing, logging, shared exceptions
├── db/           # SQLAlchemy async engine/session, declarative Base, mixins
├── models/       # ORM models — being migrated from ub-backend/DataModel (raw Pydantic shapes)
├── deps.py       # get_db, get_current_user, require_role()
├── modules/      # one folder per domain: auth, users, rbac, hubs, runs, comms, media, ai_assistant
│                 #   each has router.py / schemas.py / service.py
└── tasks/        # background jobs (email, ...), via FastAPI BackgroundTasks for now
alembic/          # migrations — env.py reads DB URL from app.core.config
tests/            # mirrors app/modules
main.py           # FastAPI() instance, router mounting, lifespan
```

## Next steps

1. Set up the environment (`pip install -e ".[dev]"`, or `uv sync` once `uv` is installed).
2. Reflect the real schema — **do not** run `alembic revision --autogenerate` yet,
   it compares models to the DB and would emit `DROP TABLE` for everything since
   `app/models/*.py` is still empty. Instead:
   a. `sqlacodegen postgresql+psycopg2://... ` (DB URL from `.env`) to generate
      draft model code from the live `ub` tables (read-only).
   b. Hand-clean that into `app/models/user.py` / `run.py` / `hub.py`, matching
      `app.db.base.Base` / `TimestampMixin`.
   c. Once models match reality: `alembic revision --autogenerate -m "baseline"`
      (should now produce an empty/near-empty diff) then `alembic stamp head` —
      this records the baseline without running any DDL against the live DB.
      Only migrations written *after* this point should ever be executed for real.
3. Implement `app/modules/auth` (register/login/forgot-password/Google OAuth).
4. Implement `app/deps.get_current_user` once the `User` model exists.
5. Fill in the remaining modules (`hubs`, `runs`, `comms`, `media`, `ai_assistant`).

## Related repos

- `ub-backend` — legacy raw-SQL/psycopg2 API this project supersedes.
- `ub-chatbot` — existing Streamlit RAG assistant; `ai_assistant` module
  reuses its Pinecone/embedding approach as native FastAPI endpoints.

  ## To seed into prod, first run:
  ssh -i "C:\Users\User\Documents\python\UrbanBetter\ub-data-sshkey.pem" -N -L 15432:ubdb-2.cpioa08os8x7.us-east-1.rds.amazonaws.com:5432 ubuntu@ec2-54-162-251-165.compute-1.amazonaws.com

