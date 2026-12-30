# Student Fee Management System

A responsive student workspace with a Flask backend and a PostgreSQL-ready database.

## Design direction

- Cream / off-white canvas with red and black accents
- Neo-Brutalist cards, thick outlines and offset shadows
- Restrained transitions and mobile-first responsive layout
- No product name in the visible interface; the page uses **LEARN. IMPROVE. REPEAT.**
- The only learning subjects are Math, Physical Science and Life Science
- Learning Library is organized by Math, Physical Science and Life Science, with separate Lecture, PDF and Suggestion sections

## Technology

- Frontend: Jinja templates, HTML, CSS and vanilla JavaScript
- Backend and web server: Python / Flask
- Database: SQLite on a persistent Railway volume in this deployment; Google Drive backups support SQLite
- ORM and schema migrations: Flask-SQLAlchemy and Flask-Migrate / Alembic
- Authentication: Flask-Login, CSRF-protected forms and Werkzeug password hashing
- Login throttling: Flask-Limiter (configure Redis storage for multi-instance production)
- Production server: Gunicorn
- Hosting target: Railway
- Source control and CI: GitHub and GitHub Actions

The frontend and backend are served by the same Flask application. Student and payment records are not exposed through public API routes.

## Current features

- Separate Admin and Student sign-in
- Admin account creation through a server-side CLI command or a one-time token-protected browser setup on a fresh hosted database
- Student records: create, search, edit and deactivate
- Student sign-in using Student ID plus a private Access Code
- Access Codes and Admin passwords are stored as one-way password hashes
- Each new student receives 12 monthly fee records for the current year
- Admin can set a month to Paid, Unpaid or Not started and record amount, date and note
- Student can see only their own current-year payment history
- Future months are not automatically marked Unpaid
- Admin dashboard with live student and current-month fee summary
- Admin-managed Notice Board; students see only published notices on their dashboard
- Three fixed subject areas: Math, Physical Science and Life Science
- Admin-only upload and delete controls for Lecture videos, PDFs and Suggestion PDFs
- Student-only Learning Library with subject and resource-type filters, private previews and downloads
- Direct browser-to-Cloudflare-R2 uploads using short-lived signed URLs, so large videos do not pass through the Railway app server
- CSRF protection on HTML forms, login throttling and basic security headers
- Automated tests for public routes, access control, student creation and fee updates

Production checks still required: a full restore rehearsal, persistent rate-limit storage before scaling beyond one replica, and real mobile/desktop browser end-to-end testing.

## Project layout

```text
.
├── app/
│   ├── routes/
│   │   ├── admin.py
│   │   ├── api.py
│   │   ├── auth.py
│   │   ├── main.py
│   │   └── student.py
│   ├── static/css/style.css
│   ├── static/js/main.js
│   ├── templates/
│   │   ├── admin/
│   │   ├── auth/
│   │   └── student/
│   ├── extensions.py
│   ├── models.py
│   └── __init__.py
├── migrations/
│   └── versions/0001_initial_schema.py
├── tests/
├── .env.example
├── Procfile
├── config.py
├── requirements.txt
└── run.py
```

## Local setup

Python 3.12 or newer is recommended.

1. Clone this repository.
2. Create and activate a virtual environment.
3. Install packages: `pip install -r requirements-dev.txt`
4. Copy `.env.example` to `.env`.
5. Put a long random value in `SECRET_KEY` inside `.env`.
6. For local HTTP development, keep `COOKIE_SECURE=false`.
7. Apply the committed database schema: `flask --app run.py db upgrade`
8. Create the first administrator: `flask --app run.py create-admin`
9. Start the web app: `python run.py`
10. Open `http://127.0.0.1:5000`.

The Admin password is entered through a hidden terminal prompt and is never stored as plain text. Create the admin after the database migration has completed.

## Tests

Run `python -m pytest -q`. GitHub Actions runs these tests on pushes and pull requests to `main`.

## Railway deployment preparation

1. Create a Railway web service from this repository.
2. Attach a persistent Railway volume to the `web` service at `/app/instance`. Do this before entering real student or fee records.
3. Leave `DATABASE_URL` unset to use the configured SQLite database at `/app/instance/fee_tracker.db`. The Google Drive backup code in this project supports file-based SQLite only.
4. Set `SECRET_KEY` to a long, random secret and `COOKIE_SECURE=true` when served over HTTPS.
5. Apply the schema with `flask --app run.py db upgrade` before first use.
6. Create the first administrator with `flask --app run.py create-admin` from a secure interactive server console.

Do not expose the Access Code, Admin password, SECRET_KEY or database URL in public messages or commit them to GitHub.

## Backups

With SQLite on a Railway volume, successful database changes trigger encrypted Google Drive backups automatically. Learning Library files stored in Cloudflare R2 are also mirrored to Drive so they can be restored. Setup and restore steps: [docs/BACKUP.md](docs/BACKUP.md).

## Schema changes

After editing database models, generate a migration with `flask --app run.py db migrate -m "describe the schema change"`. Review the generated migration before committing it, then apply with `flask --app run.py db upgrade`.

## Learning Library storage setup

The Learning Library keeps resource metadata in the app database and stores the actual files in a private Cloudflare R2 bucket. Do not store large lecture files on the Railway application volume. Setup instructions, required Railway variables, CORS policy and upload limits are in [docs/LEARNING_LIBRARY.md](docs/LEARNING_LIBRARY.md). The Library UI can be viewed before R2 is connected, but file upload and preview remain unavailable until the four R2 variables are configured.

## Not implemented yet

- Per-student or class-specific resource publishing
- Data export
- Audit log and production end-to-end browser testing
- Railway database provisioning and live deployment
