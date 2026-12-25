# Student Attendance Management System

## Run
    python -m venv .venv
    # Windows: .venv\Scripts\activate    Mac/Linux: source .venv/bin/activate
    pip install -r requirements.txt
    python app.py          # open http://127.0.0.1:5000
    pytest                 # tests

Demo logins: admin / admin123, teacher / teacher123. Demo data only: change these before real use.

## Settings (environment variables)
FLASK_SECRET_KEY, DATABASE_PATH, SESSION_COOKIE_SECURE=true (HTTPS only),
LATE_COUNTS=true|false, LEAVE_POLICY=excluded|attended|absent

## Files
app.py (routes), services.py (rules and calculations), db.py (schema and sample data), templates/, static/, tests/

## Not included
Parent/student view, PDF export, email, password change screen, student edit/deactivate screen, backups.
