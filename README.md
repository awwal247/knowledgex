<!-- knowledgex/README.md -->
# KnowledgeX

AI document intelligence and document manipulation. Flask, Jinja2, vanilla JavaScript and CSS only.

## Local setup
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill in what you have; dev works with defaults
export FLASK_APP=wsgi.py
flask init-db                   # dev only: creates SQLite tables
flask run
```
Development uses SQLite and skips Turnstile and malware scanning when they are not configured. Production refuses to start without every required secret (see `app/config.py`).

## Migrations (PostgreSQL / production)
```bash
flask db init        # first time only; creates ./migrations
flask db migrate -m "initial schema"
flask db upgrade
```
Enable the `vector` extension on the database first (`CREATE EXTENSION IF NOT EXISTS vector;`). Review the generated migration before applying it.

## Tests
```bash
pytest
```
External services are not called by the tests.

## Production
`gunicorn -c gunicorn.conf.py wsgi:app` behind HTTPS. Set `FLASK_ENV=production`, `TRUSTED_PROXY_COUNT` to the number of proxies in front of the app, and run `flask process-deletions` on a schedule to finish interrupted account deletions. Health checks: `/healthz`, `/readyz`.

Before public launch: have the Privacy Policy and Terms (`app/templates/legal/`) reviewed by legal counsel, scan the git history for secrets, and verify backups and restore.
