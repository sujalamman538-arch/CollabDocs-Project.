# CollabDocs

CollabDocs is a Django REST Framework backend for collaborative workspaces and documents.

## Features

- UUID-based users, workspaces, members, documents, versions, comments, tags and audit logs
- Token authentication
- Workspace membership roles: admin, editor and viewer
- Document version history and workspace/document statistics
- Comment threads, tag management and audit trails

## Setup

Requires Python 3.13+.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python manage.py migrate
python manage.py runserver
```

SQLite is used by default. To use PostgreSQL, set `DB_ENGINE=postgresql` and the PostgreSQL variables in `.env`.

## API

- `POST /api/token/` - obtain a token
- `POST /api/users/` - register
- `POST /api/workspaces/` - create a workspace
- `GET|PUT|PATCH|DELETE /api/workspaces/{uuid}/` - retrieve or update a workspace
- `GET|POST|PUT|PATCH|DELETE /api/workspaces/{uuid}/members/`
- `GET|POST /api/documents/` - document collections
- `GET|PUT|PATCH|DELETE /api/documents/{uuid}/`
- `GET /api/documents/{uuid}/versions/`
- `GET /api/documents/{uuid}/stats/`
- `GET|POST /api/documents/{uuid}/comments/`
- `GET|POST|PUT|PATCH|DELETE /api/comments/{uuid}/`
- `POST /api/documents/{uuid}/tags/`
- `GET|POST|PUT|PATCH|DELETE /api/tags/{uuid}/`

Creating a tag requires a non-empty `documents` list; the caller must be an editor or admin in each selected document's workspace. Renaming or deleting a shared tag likewise requires editor/admin access to every workspace using that tag.

Use `Authorization: Token <token>` for authenticated endpoints.

## Tests

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```
