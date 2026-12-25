import os, sqlite3
from datetime import datetime
from werkzeug.security import generate_password_hash as H

PATH = os.getenv("DATABASE_PATH", "data/attendance.db")
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
 password_hash TEXT NOT NULL, role TEXT NOT NULL, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS classes(class_id INTEGER PRIMARY KEY, class_name TEXT, section TEXT,
 academic_year TEXT, teacher_id INTEGER REFERENCES users);
CREATE TABLE IF NOT EXISTS students(student_id INTEGER PRIMARY KEY, roll_no TEXT NOT NULL, name TEXT NOT NULL,
 class_id INTEGER NOT NULL REFERENCES classes, active INTEGER DEFAULT 1, UNIQUE(class_id, roll_no));
CREATE TABLE IF NOT EXISTS sessions(session_id INTEGER PRIMARY KEY, class_id INTEGER NOT NULL REFERENCES classes,
 session_date TEXT NOT NULL, state TEXT DEFAULT 'DRAFT', created_by INTEGER, UNIQUE(class_id, session_date));
CREATE TABLE IF NOT EXISTS attendance(attendance_id INTEGER PRIMARY KEY,
 session_id INTEGER NOT NULL REFERENCES sessions, student_id INTEGER NOT NULL REFERENCES students,
 status TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(session_id, student_id));
CREATE TABLE IF NOT EXISTS audit_logs(log_id INTEGER PRIMARY KEY, actor_id INTEGER, action TEXT,
 record_id INTEGER, old_value TEXT, new_value TEXT, reason TEXT, created_at TEXT);
"""

def now():
    return datetime.now().isoformat(timespec="seconds")

def connect(path=None):
    c = sqlite3.connect(path or PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

def init(path=None):
    os.makedirs(os.path.dirname(path or PATH) or ".", exist_ok=True)
    c = connect(path)
    c.executescript(SCHEMA)
    if not c.execute("SELECT 1 FROM users").fetchone():
        with c:
            c.execute("INSERT INTO users VALUES(1,'admin',?,'admin',1)", (H("admin123"),))
            c.execute("INSERT INTO users VALUES(2,'teacher',?,'teacher',1)", (H("teacher123"),))
            c.execute("INSERT INTO classes VALUES(1,'Class 10','A','2026-27',2)")
            for i, n in enumerate(["Arun", "Bhavya", "Charan", "Divya", "Farhan"], 1):
                c.execute("INSERT INTO students(roll_no,name,class_id) VALUES(?,?,1)", (f"{i:02}", n))
    c.close()
