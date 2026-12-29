# Student Fee Management System

A responsive student workspace with a Flask backend and a PostgreSQL-ready database.

## Design direction

- Cream / off-white canvas with red and black accents
- Neo-Brutalist cards, thick outlines and offset shadows
- Restrained transitions and mobile-first responsive layout
- No product name in the visible interface; the page uses **LEARN. IMPROVE. REPEAT.**
- The only learning subjects are Math, Physical Science and Life Science
- PDF Library and Lecture Library are separate placeholders for a later phase

## Technology

- Frontend: Jinja templates, HTML, CSS and vanilla JavaScript
- Backend and web server: Python / Flask
- Database: PostgreSQL in production; SQLite for local development
- ORM and schema migrations: Flask-SQLAlchemy and Flask-Migrate / Alembic
- Authentication: Flask-Login, CSRF-protected forms and Werkzeug password hashing
- Login throttling: Flask-Limiter (configure Redis storage for multi-instance production)
- Production server: Gunicorn
- Hosting target: Railway
- Source control and CI: GitHub and GitHub Actions

The frontend and backend are served by the same Flask application. Student and payment records are not exposed through public API routes.

## Current features

- Separate Admin and Student sign-in
- Admin account creation through a server-side CLI command
- Student records: create, search, edit and deactivate
- Student sign-in using Student ID plus a private Access Code
- Access Codes and Admin passwords are stored as one-way password hashes
- Each new student receives 12 monthly fee records for the current year
- Student-specific monthly fees (no fixed default amount) with a separate fee-due and amount-received value for each month
- Admin can record full or partial payments, payment date and note; remaining balance is calculated automatically
- Changing a student's default monthly fee affects future months only; existing and current-month records remain unchanged
- Student can see only their own current-year payment history
- Future months are not automatically marked Unpaid
- Admin dashboard with live student and current-month fee summary
- Three fixed subject areas: Math, Physical Science and Life Science
- Separate PDF and Lecture sections marked Coming Soon
- CSRF protection on HTML forms, login throttling and basic security headers
- Automated tests for public routes, access control, student creation, full and partial payments, overpayment rejection and historical fee preservation

This is an early working stage. Audit logs, tested backup/restore, persistent rate-limit storage and production end-to-end checks are still needed before real student records are used.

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
2. Add a Railway PostgreSQL database.
3. Set `DATABASE_URL` to the PostgreSQL connection variable provided by Railway.
4. Set `SECRET_KEY` to a long, random secret.
5. Set `COOKIE_SECURE=true` when the website is served over HTTPS.
6. Set `RATELIMIT_STORAGE_URI` to a persistent Redis connection URL for multi-instance production. Without it, login limits are stored only in process memory.
7. Deploy the service. The Procfile starts Gunicorn and binds to Railway's `PORT`.
8. Apply the committed schema once: `flask --app run.py db upgrade`.
9. Run `flask --app run.py create-admin` in a secure interactive server console to create the first admin.

Do not expose the Access Code, Admin password, SECRET_KEY or database URL in public messages or commit them to GitHub.

## Monthly fee and payment model

Each student has an editable default monthly fee. Each month stores its own fee-due snapshot and a separate `paid_amount`. Partial payment is shown when `paid_amount` is greater than zero but less than the amount due. The balance is `amount - paid_amount`. Changing the default fee affects future months only; historical and current-month fee records are preserved.

After merging this feature, apply the schema migration with `flask --app run.py db upgrade` before starting the updated app.

## Schema changes

After editing database models, generate a migration with `flask --app run.py db migrate -m "describe the schema change"`. Review the generated migration before committing it, then apply with `flask --app run.py db upgrade`.

## Not implemented yet

- PDF / video upload and object storage
- Notices management
- Subject lesson/content management
- Automated Google Drive backup and restore (planned / separate pull request)
- Audit log and production end-to-end browser testing
- Railway database provisioning and live deployment
