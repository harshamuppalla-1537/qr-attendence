 # QR Attendance Management System
Backend: Flask (Python) | Frontend: HTML/CSS/JS | Database: SQLite

## Structure
    backend/   app.py, requirements.txt   (REST API)
    frontend/  index.html                 (UI, served by Flask)
    database/  schema.sql, attendance.db  (SQLite)

## Run
    cd backend
    pip install -r requirements.txt
    python app.py
Open http://127.0.0.1:5000  (first time: click "New user? Register" to create your account)

## Flow
1. Students tab: add students; each gets a QR (roll no). Print them.
2. Take Attendance: start a session, click Start camera, show QRs to webcam.
3. Reports: present/absent per session, export CSV.

Camera works on localhost/HTTPS only. Change app.secret_key before deploying.
