import sys, pathlib, pytest
from datetime import date
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
import db, services as sv
from app import app

@pytest.fixture
def client(tmp_path):
    app.config["DB"] = str(tmp_path / "t.db"); db.init(app.config["DB"])
    return app.test_client()

def login(c, uid):
    with c.session_transaction() as s: s["uid"] = uid

def body(n=5, status="PRESENT"):
    return {"class_id": 1, "session_date": date.today().isoformat(),
            "entries": [{"student_id": i, "status": status} for i in range(1, n + 1)]}

URL = "/api/v1/attendance/submit"

def test_validation_and_duplicates(client):
    assert client.post(URL, json=body()).status_code == 401
    login(client, 2)
    assert client.post(URL, json={}).status_code == 400
    assert client.post(URL, json=body(4)).status_code == 400
    assert client.post(URL, json=body(5, "X")).status_code == 400
    assert client.post(URL, json=body()).status_code == 200
    assert client.post(URL, json=body()).status_code == 409

def test_unassigned_teacher(client):
    c = db.connect(app.config["DB"])
    with c: c.execute("UPDATE classes SET teacher_id=1")
    login(client, 2)
    assert client.post(URL, json=body()).status_code == 403

def test_correction_audit_and_percent(client):
    login(client, 2); client.post(URL, json=body())
    c = db.connect(app.config["DB"])
    admin = c.execute("SELECT * FROM users WHERE user_id=1").fetchone()
    e = body()["entries"]; e[0]["status"] = "ABSENT"
    with pytest.raises(sv.Fail): sv.save(c, admin, 1, e)
    sv.save(c, admin, 1, e, "Marked wrongly")
    assert c.execute("SELECT old_value,new_value FROM audit_logs").fetchone()[:] == ("PRESENT", "ABSENT")
    today = date.today().isoformat()
    assert sv.summary(c, 1, today, today)[0]["percent"] == 0
    assert sv.summary(c, 1, "2000-01-01", "2000-01-02") == []

def test_pages_render(client):
    login(client, 1)
    for u in ["/", "/manage", f"/attendance?class_id=1&date={date.today()}", "/reports", "/reports?kind=daily&export=1", "/reports?kind=corrections"]:
        assert client.get(u).status_code == 200, u
