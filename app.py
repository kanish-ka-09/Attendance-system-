import csv, io, os, secrets
from datetime import date, timedelta
from flask import Flask, g, session, request, redirect, render_template, flash, abort, jsonify, Response
from werkzeug.security import check_password_hash, generate_password_hash
import db, services as sv

app = Flask(__name__)
app.config.update(SECRET_KEY=os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE") == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30), DB=db.PATH)

@app.before_request
def guard():
    if request.endpoint == "static": return
    g.c = db.connect(app.config["DB"])
    g.user = g.c.execute("SELECT * FROM users WHERE user_id=? AND active=1", (session.get("uid"),)).fetchone()
    api = request.path.startswith("/api/")
    if request.method == "POST" and not (api and request.is_json):
        if not session.get("csrf") or request.form.get("csrf") != session["csrf"]: abort(400)
    session.setdefault("csrf", secrets.token_hex(16))
    if not g.user and request.endpoint != "login":
        return (jsonify(error="UNAUTHENTICATED"), 401) if api else redirect("/login")

@app.teardown_request
def close(_):
    if "c" in g: g.c.close()

@app.errorhandler(sv.Fail)
def fail(e):
    if request.path.startswith("/api/"):
        name = {400: "INVALID_INPUT", 403: "FORBIDDEN", 404: "NOT_FOUND", 409: "DUPLICATE"}[e.code]
        return jsonify(error=name, message=str(e)), e.code
    flash(str(e)); return redirect(request.referrer or "/")

def admin_only():
    if g.user["role"] != "admin": abort(403)

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = g.c.execute("SELECT * FROM users WHERE username=? AND active=1", (request.form["username"],)).fetchone()
        if u and check_password_hash(u["password_hash"], request.form["password"]):
            session.clear(); session["uid"] = u["user_id"]; session.permanent = True
            return redirect("/")
        flash("Wrong username or password")
    return render_template("login.html")

@app.post("/logout")
def logout():
    session.clear(); return redirect("/login")

@app.get("/")
def home():
    q = "SELECT * FROM classes" + ("" if g.user["role"] == "admin" else " WHERE teacher_id=%d" % g.user["user_id"])
    return render_template("dashboard.html", classes=g.c.execute(q).fetchall(), today=date.today().isoformat())

@app.get("/attendance")
def attendance():
    cid = request.args.get("class_id", type=int)
    s = sv.open_session(g.c, g.user, cid, request.args.get("date"))
    marks = {r["student_id"]: r["status"] for r in g.c.execute("SELECT * FROM attendance WHERE session_id=?", (s["session_id"],))}
    students = sv.roster(g.c, cid)
    if s["state"] in ("SUBMITTED", "LOCKED"):
        students = g.c.execute("SELECT s.* FROM students s JOIN attendance a USING(student_id) WHERE a.session_id=? ORDER BY roll_no", (s["session_id"],)).fetchall()
    return render_template("attendance.html", s=s, k=sv.get_class(g.c, g.user, cid), students=students, marks=marks, statuses=sv.ALLOWED)

@app.post("/attendance/<int:sid>")
def attendance_save(sid):
    entries = [{"student_id": int(k[2:]), "status": v} for k, v in request.form.items() if k.startswith("s_")]
    submit = request.form.get("action") != "draft"
    r = sv.save(g.c, g.user, sid, entries, request.form.get("reason"), submit)
    n = r["counts"]
    flash(f"Saved. Present {n['present']}, absent {n['absent']}, late {n['late']}, leave {n['on_leave']}, unmarked {n['unmarked']}.")
    return redirect(request.referrer or "/")

@app.post("/session/<int:sid>/<any(LOCKED,CANCELLED):state>")
def set_state(sid, state):
    admin_only()
    with g.c:
        g.c.execute("UPDATE sessions SET state=? WHERE session_id=?", (state, sid))
        g.c.execute("INSERT INTO audit_logs(actor_id,action,record_id,reason,created_at) VALUES(?,?,?,?,?)",
                    (g.user["user_id"], state, sid, "Admin action", db.now()))
    flash(f"Session {state.lower()}"); return redirect(request.referrer or "/")

@app.post("/api/v1/attendance/submit")
def api_submit():
    b = request.get_json(silent=True)
    if not isinstance(b, dict) or type(b.get("class_id")) is not int: raise sv.Fail("class_id is required")
    s = sv.open_session(g.c, g.user, b["class_id"], b.get("session_date"))
    if s["state"] in ("SUBMITTED", "LOCKED"): raise sv.Fail("Session already submitted", 409)
    r = sv.save(g.c, g.user, s["session_id"], b.get("entries"))
    return jsonify({**r, "status": "SUBMITTED", "present_count": r["counts"]["present"],
                    "absent_count": r["counts"]["absent"], "message": "Attendance saved successfully"})

def safe(v):  # block spreadsheet formula injection
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v

@app.get("/reports")
def reports():
    a = request.args
    classes = g.c.execute("SELECT * FROM classes WHERE ? OR teacher_id=?", (g.user["role"] == "admin", g.user["user_id"])).fetchall()
    cid = a.get("class_id", type=int) or (classes[0]["class_id"] if classes else 0)
    sv.get_class(g.c, g.user, cid)
    kind = a.get("kind", "summary")
    end = a.get("end") or date.today().isoformat()
    start = a.get("start") or end[:8] + "01"
    limit = a.get("threshold", 75, type=float)
    if kind == "daily":
        head = ["Date", "Roll", "Name", "Status", "State"]
        rows = [list(r) for r in g.c.execute("""SELECT x.session_date,s.roll_no,s.name,a.status,x.state FROM attendance a
          JOIN sessions x USING(session_id) JOIN students s USING(student_id)
          WHERE x.class_id=? AND x.session_date BETWEEN ? AND ? ORDER BY 1,2""", (cid, start, end))]
    elif kind == "corrections":
        head = ["When", "By", "Name", "Old", "New", "Reason"]
        rows = [list(r) for r in g.c.execute("""SELECT l.created_at,u.username,s.name,l.old_value,l.new_value,l.reason
          FROM audit_logs l JOIN users u ON u.user_id=l.actor_id JOIN attendance a ON a.attendance_id=l.record_id
          JOIN students s USING(student_id) WHERE l.action='CORRECTION' AND s.class_id=?
          AND date(l.created_at) BETWEEN ? AND ?""", (cid, start, end))]
    else:
        head = ["Roll", "Name", "Present", "Absent", "Late", "Leave", "Counted", "Percent"]
        data = sv.summary(g.c, cid, start, end)
        if kind == "defaulters": data = [d for d in data if d["percent"] is not None and d["percent"] < limit]
        rows = [[d["roll_no"], d["name"], d["PRESENT"], d["ABSENT"], d["LATE"], d["ON_LEAVE"], d["total"],
                 "No sessions" if d["percent"] is None else d["percent"]] for d in data]
    if a.get("export"):
        f = io.StringIO(); w = csv.writer(f)
        w.writerows([["Range", start, end], ["Policy", sv.POLICY], ["Generated", db.now()], head])
        w.writerows([[safe(v) for v in r] for r in rows])
        return Response(f.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={kind}.csv"})
    return render_template("reports.html", classes=classes, cid=cid, kind=kind, start=start, end=end,
                           limit=limit, head=head, rows=rows, policy=sv.POLICY, generated=db.now())

@app.route("/manage", methods=["GET", "POST"])
def manage():
    admin_only()
    if request.method == "POST":
        f = {k: v.strip() for k, v in request.form.items()}
        try:
            with g.c:
                if f["what"] == "student" and f["roll_no"] and f["name"]:
                    g.c.execute("INSERT INTO students(roll_no,name,class_id) VALUES(?,?,?)", (f["roll_no"], f["name"], int(f["class_id"])))
                elif f["what"] == "class" and f["class_name"]:
                    g.c.execute("INSERT INTO classes(class_name,section,academic_year,teacher_id) VALUES(?,?,?,?)",
                                (f["class_name"], f["section"], f["year"], int(f["teacher_id"])))
                elif f["what"] == "teacher" and f["username"] and len(f["password"]) >= 8:
                    g.c.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,'teacher')",
                                (f["username"], generate_password_hash(f["password"])))
                else: raise sv.Fail("Fill every field (password: 8+ characters)")
            flash("Added")
        except db.sqlite3.IntegrityError:
            flash("That roll number or username already exists")
        return redirect("/manage")
    return render_template("manage.html", classes=g.c.execute("SELECT * FROM classes").fetchall(),
                           teachers=g.c.execute("SELECT * FROM users WHERE role='teacher'").fetchall())

db.init()
if __name__ == "__main__":
    app.run(debug=False)
