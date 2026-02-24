# Learning Insight Loop

Learning Insight Loop is a demo web app for reviewing student assessments and turning raw answers into teacher-facing actions.

The repository contains:

- A Django API that stores analysis runs, extracts assessment structure, and generates reports.
- A Vite + React frontend that drives the upload, review, and insight workflow.
- Sample fixtures and PDF inputs for demo use.

## What It Does

1. Upload one or more student assessment PDFs.
2. Extract the structure into a reviewable JSON draft.
3. Confirm or edit the extracted assessment.
4. Run the analysis pipeline.
5. Inspect class-level understanding, misconception clusters, and suggested interventions.
6. Export a markdown report.

## Project Structure

- `backend/` Django project and API.
- `frontend/` React app built with Vite.
- `Prove Studenti/` sample assessment material used by the demo flow.

## Requirements

- Python 3.11+
- Node.js 20+
- `npm`

## Setup

### 1. Configure environment variables

Copy the example file and adjust values as needed:

```bash
cp .env.example backend/.env
```

### 2. Backend

```bash
cd backend
python manage.py migrate
python manage.py runserver 0.0.0.0:8000
```

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

## Environment Variables

The backend reads variables from `backend/.env`.

- `SECRET_KEY`: Django secret key used by the app.
- `DEBUG`: `1` for local development, `0` for production-like setups.
- `ALLOWED_HOSTS`: Comma-separated host list.
- `FRONTEND_DEV_URL`: Frontend URL during local development.
- `BACKEND_URL`: Backend URL used by the Vite dev proxy, if set.
- `VITE_API_BASE`: Base path used by the frontend API client at build time.
- `OPENAI_API_KEY`: Optional OpenAI API key used by the analysis pipeline.
- `DEMO_FALLBACK_TO_FIXTURE`: Set to `1` to allow fixture-backed demo behavior.

## Demo Flow

1. Upload a PDF assessment or use the sample fixture.
2. Review the extracted structure.
3. Start the analysis loop.
4. Inspect the dashboard and export the markdown report.

## Local Development Notes

- The frontend proxies `/api` and `/media` to the backend during development.
- The backend uses SQLite by default.
- `frontend/package-lock.json` is committed, so npm installs are reproducible.

## Deployment Notes

This project is currently set up for local/demo use. For production, you should:

- Replace the development secret key and host defaults.
- Serve the frontend build from a proper static host or reverse proxy.
- Use PostgreSQL or another production database.
- Disable the demo fixture fallback unless you explicitly need it.

## License

MIT. See [LICENSE](LICENSE).
