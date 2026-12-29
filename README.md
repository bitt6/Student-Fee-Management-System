# Student Fee Management System

A responsive student workspace and fee-management application. This repository currently contains the initial integrated Flask foundation and UI shell.

## Design direction

- Cream / off-white canvas with red and black accents
- Neo-Brutalist cards, thick outlines and offset shadows
- Restrained transitions and mobile-first responsive layout
- No product name in the visible interface; the page uses **LEARN. IMPROVE. REPEAT.**
- The only learning subjects are Math, Physical Science and Life Science
- PDF Library and Lecture Library are reserved as separate future sections

## Technology

- **Frontend:** Jinja templates, HTML, CSS and vanilla JavaScript
- **Backend / web server:** Python and Flask
- **Database layer:** Flask-SQLAlchemy
- **Database:** PostgreSQL in production; SQLite for local development
- **Migrations:** Flask-Migrate / Alembic
- **Production server:** Gunicorn
- **Hosting target:** Railway
- **Source control and tests:** GitHub and GitHub Actions

The frontend is served by the same Flask application that exposes the backend API. This avoids maintaining two separate web services in the first release.

## Project structure

```text
.
├── app/
│   ├── routes/
│   │   ├── api.py
│   │   └── main.py
│   ├── static/
│   │   ├── css/style.css
│   │   └── js/main.js
│   ├── templates/
│   │   ├── base.html
│   │   └── index.html
│   ├── extensions.py
│   ├── models.py
│   └── __init__.py
├── tests/test_app.py
├── .env.example
├── .gitignore
├── Procfile
├── config.py
├── requirements.txt
├── requirements-dev.txt
└── run.py
```

## Run locally

Python 3.12 or newer is recommended.

1. Create and activate a virtual environment.
2. Install dependencies: `pip install -r requirements-dev.txt`
3. Copy `.env.example` to `.env` and set a strong local `SECRET_KEY`.
4. Initialize migrations once: `flask --app run.py db init`
5. Generate the first migration: `flask --app run.py db migrate -m "initial database schema"`
6. Apply it: `flask --app run.py db upgrade`
7. Start the development server: `python run.py`
8. Open `http://127.0.0.1:5000`.

Do not run `db init` again after a `migrations/` directory has been committed.

## Tests

Run `pytest -q`. GitHub Actions runs the test suite on pushes and pull requests to `main`.

## Railway deployment preparation

- Create a Railway web service from this GitHub repository.
- Add a Railway PostgreSQL database.
- Set `DATABASE_URL` to Railway's database connection variable.
- Set a long random `SECRET_KEY`.
- Set `COOKIE_SECURE=true` when serving through HTTPS.
- The Procfile starts Gunicorn and binds to Railway's `PORT`.

Database migrations must be applied as a controlled deployment step before enabling features that depend on the new schema.

## Current implementation status

This is the **foundation stage**, not the finished fee-management product.

Implemented:
- Flask application factory and route blueprints
- PostgreSQL-compatible database configuration
- Student and monthly fee data models
- Health endpoint
- Responsive visual workspace shell
- Separate subject cards and reserved PDF / lecture sections
- Basic automated tests and GitHub Actions workflow

Not implemented yet:
- Admin and student authentication
- Student create / edit / deactivate workflows
- Payment recording and 12-month fee calculations
- Real database-backed dashboard metrics
- PDF / video storage
- Railway deployment and production database migration

Student and payment records are not exposed through public API endpoints in this foundation stage. Authentication and authorization will be added before those records are made available online.
