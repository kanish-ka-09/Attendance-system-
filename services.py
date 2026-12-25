import os
from datetime import date
from db import now

ALLOWED = ("PRESENT", "ABSENT", "LATE", "ON_LEAVE")
LATE_COUNTS = os.getenv("LATE_COUNTS", "true").lower() == "true"
LEAVE_POLICY = os.getenv("LEAVE_POLICY", "excluded")  # excluded | attended | absent
POLICY = f"Late counts as {'attended' if LATE_COUNTS else 'absent'}; leave is {LEAVE_POLICY}; only submitted or locked sessions count."

class Fail(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg); self.code = code

def get_class(c, user, class_id):
    k = c.execute("SELECT * FROM classes WHERE class_id=?", (class_id,)).fetchone()
    if not k: raise Fail("Class not found", 404)
    if user["role"] != "admin" and k["teacher_id"] != user["user_id"]:
        raise Fail("You are not assigned to this class", 403)
    return k

def roster(c, class_id):
    return c.execute("SELECT * FROM students WHERE class_id=? AND active=1 ORDER BY roll_no", (class_id,)).fetchall()

def open_session(c, user, class_id, day):
    get_class(c, user, class_id)
    try: d = date.fromisoformat(day)
    except (TypeError, ValueError): raise Fail("Enter a valid date")
    if d > date.today(): raise Fail("Attendance cannot be marked for a future date")
    with c:
        c.execute("INSERT OR IGNORE INTO sessions(class_id,session_date,created_by) VALUES(?,?,?)",
                  (class_id, d.isoformat(), user["user_id"]))
    return c.execute("SELECT * FROM sessions WHERE class_id=? AND session_date=?", (class_id, d.isoformat())).fetchone()

def save(c, user, session_id, entries, reason="", submit=True):
    s = c.execute("SELECT * FROM sessions WHERE session_id=?", (session_id,)).fetchone()
    if not s: raise Fail("Session not found", 404)
    get_class(c, user, s["class_id"])
    final = s["state"] in ("SUBMITTED", "LOCKED")
    if s["state"] == "CANCELLED": raise Fail("This session is cancelled", 409)
    if final and user["role"] != "admin": raise Fail("Register already submitted. Ask an admin to correct it.", 403)
    reason = (reason or "").strip()
    if final and not reason: raise Fail("Give a reason for the correction")
    ids = {r["student_id"] for r in roster(c, s["class_id"])}
    # On corrections, keep students who were on the saved register.
    old = {r["student_id"]: r for r in c.execute("SELECT * FROM attendance WHERE session_id=?", (session_id,))}
    if final: ids = set(old)
    if not ids: raise Fail("This class has no active students")
    if not isinstance(entries, list): raise Fail("Entries must be a list")
    seen = {}
    for e in entries:
        if not isinstance(e, dict) or type(e.get("student_id")) is not int or e["student_id"] not in ids:
            raise Fail("Student is not in this class")
        if e["student_id"] in seen: raise Fail("Duplicate student entry")
        if e.get("status") not in ALLOWED: raise Fail("Invalid attendance status")
        seen[e["student_id"]] = e["status"]
    if (submit or final) and set(seen) != ids:
        names = [r["name"] for r in roster(c, s["class_id"]) if r["student_id"] in ids - set(seen)]
        raise Fail("Not marked: " + ", ".join(names))
    with c:  # one transaction
        for sid, st in seen.items():
            prev = old.get(sid)
            c.execute("""INSERT INTO attendance(session_id,student_id,status,updated_at) VALUES(?,?,?,?)
              ON CONFLICT(session_id,student_id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at""",
              (session_id, sid, st, now()))
            if final and prev["status"] != st:
                c.execute("INSERT INTO audit_logs(actor_id,action,record_id,old_value,new_value,reason,created_at) VALUES(?,?,?,?,?,?,?)",
                          (user["user_id"], "CORRECTION", prev["attendance_id"], prev["status"], st, reason, now()))
        if not final:
            c.execute("UPDATE sessions SET state=? WHERE session_id=?", ("SUBMITTED" if submit else "IN_PROGRESS", session_id))
    v = list(seen.values())
    return {"session_id": session_id, "saved": True,
            "counts": {**{a.lower(): v.count(a) for a in ALLOWED}, "unmarked": len(ids) - len(v)}, "warnings": []}

def summary(c, class_id, start, end):
    rows = c.execute("""SELECT s.student_id,s.roll_no,s.name,a.status FROM students s
      JOIN attendance a USING(student_id) JOIN sessions x USING(session_id)
      WHERE x.class_id=? AND x.state IN('SUBMITTED','LOCKED') AND x.session_date BETWEEN ? AND ?
      ORDER BY s.roll_no""", (class_id, start, end)).fetchall()
    out = {}
    for r in rows:
        o = out.setdefault(r["student_id"], {"roll_no": r["roll_no"], "name": r["name"], **{a: 0 for a in ALLOWED}})
        o[r["status"]] += 1
    for o in out.values():
        got = o["PRESENT"] + (o["LATE"] if LATE_COUNTS else 0) + (o["ON_LEAVE"] if LEAVE_POLICY == "attended" else 0)
        total = sum(o[a] for a in ALLOWED) - (o["ON_LEAVE"] if LEAVE_POLICY == "excluded" else 0)
        o["total"] = total
        o["percent"] = round(got / total * 100, 2) if total else None
    return list(out.values())
