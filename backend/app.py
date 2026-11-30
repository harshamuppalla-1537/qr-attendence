import sqlite3, csv, io, os
from datetime import datetime
from functools import wraps
from flask import Flask, g, request, jsonify, session, Response
from werkzeug.security import generate_password_hash, check_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "..", "database", "attendance.db")
app = Flask(__name__, static_folder=os.path.join(BASE, "..", "frontend"), static_url_path="")
app.secret_key = "change-this-secret"

SCHEMA = """
CREATE TABLE IF NOT EXISTS admins(
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS students(
  id INTEGER PRIMARY KEY AUTOINCREMENT, roll_no TEXT UNIQUE NOT NULL, name TEXT NOT NULL, department TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, created_at TEXT NOT NULL, is_open INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS attendance(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES sessions(id),
  student_id INTEGER NOT NULL REFERENCES students(id),
  marked_at TEXT NOT NULL,
  UNIQUE(session_id, student_id));
"""

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d: d.close()

def init_db():
    c = sqlite3.connect(DB)
    c.executescript(SCHEMA)
    c.commit(); c.close()

def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get("admin"):
            return jsonify(error="Login required"), 401
        return f(*a, **k)
    return w

now = lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S")

@app.route("/")
def index():
    return app.send_static_file("index.html")

@app.post("/api/login")
def login():
    d = request.json or {}
    r = db().execute("SELECT * FROM admins WHERE username=?", (d.get("username"),)).fetchone()
    if r and check_password_hash(r["password_hash"], d.get("password", "")):
        session["admin"] = r["username"]
        return jsonify(ok=True)
    return jsonify(error="Invalid credentials"), 401

@app.post("/api/register")
def register():
    d = request.json or {}
    u, p = (d.get("username") or "").strip(), d.get("password") or ""
    if len(u) < 3 or len(p) < 4:
        return jsonify(error="Username min 3 chars, password min 4 chars"), 400
    try:
        db().execute("INSERT INTO admins(username,password_hash) VALUES(?,?)",
                     (u, generate_password_hash(p)))
        db().commit()
    except sqlite3.IntegrityError:
        return jsonify(error="Username already taken"), 409
    session["admin"] = u
    return jsonify(ok=True), 201

@app.post("/api/logout")
def logout():
    session.clear(); return jsonify(ok=True)

@app.get("/api/me")
def me():
    return jsonify(admin=session.get("admin"))

@app.get("/api/students")
@login_required
def students():
    rows = db().execute("""SELECT st.*, (SELECT COUNT(*) FROM attendance a WHERE a.student_id=st.id) AS attended,
        (SELECT COUNT(*) FROM sessions) AS total FROM students st ORDER BY st.roll_no""").fetchall()
    return jsonify([dict(r) for r in rows])

@app.post("/api/students")
@login_required
def add_student():
    d = request.json or {}
    roll, name = (d.get("roll_no") or "").strip(), (d.get("name") or "").strip()
    if not roll or not name:
        return jsonify(error="Roll no and name are required"), 400
    try:
        db().execute("INSERT INTO students(roll_no,name,department) VALUES(?,?,?)",
                     (roll, name, (d.get("department") or "").strip()))
        db().commit()
    except sqlite3.IntegrityError:
        return jsonify(error="Roll number already exists"), 409
    return jsonify(ok=True), 201

@app.delete("/api/students/<int:sid>")
@login_required
def del_student(sid):
    db().execute("DELETE FROM attendance WHERE student_id=?", (sid,))
    db().execute("DELETE FROM students WHERE id=?", (sid,))
    db().commit(); return jsonify(ok=True)

@app.get("/api/sessions")
@login_required
def sessions():
    rows = db().execute("""SELECT s.*, (SELECT COUNT(*) FROM attendance a WHERE a.session_id=s.id) AS present
                           FROM sessions s ORDER BY s.id DESC""").fetchall()
    return jsonify([dict(r) for r in rows])

@app.post("/api/sessions")
@login_required
def new_session():
    title = ((request.json or {}).get("title") or "").strip()
    if not title:
        return jsonify(error="Title required"), 400
    cur = db().execute("INSERT INTO sessions(title,created_at) VALUES(?,?)", (title, now()))
    db().commit(); return jsonify(id=cur.lastrowid), 201

@app.post("/api/sessions/<int:sid>/close")
@login_required
def close_session(sid):
    db().execute("UPDATE sessions SET is_open=0 WHERE id=?", (sid,)); db().commit()
    return jsonify(ok=True)

@app.post("/api/attendance")
@login_required
def mark():
    d = request.json or {}
    s = db().execute("SELECT * FROM sessions WHERE id=?", (d.get("session_id"),)).fetchone()
    if not s or not s["is_open"]:
        return jsonify(error="Session is not open"), 400
    st = db().execute("SELECT * FROM students WHERE roll_no=?", ((d.get("roll_no") or "").strip(),)).fetchone()
    if not st:
        return jsonify(error="Unknown student QR"), 404
    try:
        db().execute("INSERT INTO attendance(session_id,student_id,marked_at) VALUES(?,?,?)",
                     (s["id"], st["id"], now()))
        db().commit()
    except sqlite3.IntegrityError:
        return jsonify(status="duplicate", name=st["name"], roll_no=st["roll_no"]), 200
    return jsonify(status="marked", name=st["name"], roll_no=st["roll_no"]), 201

def report_rows(sid):
    return db().execute("""SELECT st.id, st.roll_no, st.name, st.department,
        CASE WHEN a.id IS NULL THEN 'Absent' ELSE 'Present' END AS status, a.marked_at
        FROM students st LEFT JOIN attendance a ON a.student_id=st.id AND a.session_id=?
        ORDER BY st.roll_no""", (sid,)).fetchall()

@app.get("/api/sessions/<int:sid>/report")
@login_required
def report(sid):
    return jsonify([dict(r) for r in report_rows(sid)])

@app.get("/api/sessions/<int:sid>/export")
@login_required
def export(sid):
    out = io.StringIO(); w = csv.writer(out)
    w.writerow(["Roll No", "Name", "Department", "Status", "Marked At"])
    for r in report_rows(sid): w.writerow([r["roll_no"], r["name"], r["department"], r["status"], r["marked_at"]])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=session_{sid}.csv"})

@app.put("/api/students/<int:sid>")
@login_required
def edit_student(sid):
    d = request.json or {}
    name = (d.get("name") or "").strip()
    if not name:
        return jsonify(error="Name required"), 400
    db().execute("UPDATE students SET name=?, department=? WHERE id=?", (name, (d.get("department") or "").strip(), sid))
    db().commit(); return jsonify(ok=True)

@app.delete("/api/sessions/<int:sid>")
@login_required
def del_session(sid):
    db().execute("DELETE FROM attendance WHERE session_id=?", (sid,))
    db().execute("DELETE FROM sessions WHERE id=?", (sid,))
    db().commit(); return jsonify(ok=True)

@app.post("/api/attendance/manual")
@login_required
def manual():
    d = request.json or {}
    if d.get("present"):
        db().execute("INSERT OR IGNORE INTO attendance(session_id,student_id,marked_at) VALUES(?,?,?)",
                     (d.get("session_id"), d.get("student_id"), now()))
    else:
        db().execute("DELETE FROM attendance WHERE session_id=? AND student_id=?", (d.get("session_id"), d.get("student_id")))
    db().commit(); return jsonify(ok=True)

@app.get("/api/stats")
@login_required
def stats():
    q = lambda sql: db().execute(sql).fetchone()[0]
    return jsonify(students=q("SELECT COUNT(*) FROM students"), sessions=q("SELECT COUNT(*) FROM sessions"),
                   today=q("SELECT COUNT(*) FROM attendance WHERE date(marked_at)=date('now','localtime')"))

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
