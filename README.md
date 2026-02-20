# Learning Insight Loop

Demo-grade web app for teacher assessment review and post-assessment decision support.

## Backend

```bash
cd backend
../.venv/bin/python manage.py migrate
../.venv/bin/python manage.py runserver 0.0.0.0:8000
```

## Frontend

```bash
cd frontend
npm install
npm run dev
```

## Demo flow

1. Upload a PDF assessment or use the sample PDF.
2. Review the extracted structure.
3. Start the analysis loop.
4. Inspect the dashboard and export the markdown report.

