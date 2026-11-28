"""
Database layer for the Aaswas sample project.

All SQL lives here. The functions are named after the tools the voice agent will
call in the final project (find_or_register_patient, book_appointment, ...).
Uses SQLite: one file, aaswas.db, created automatically.
"""

import hashlib
import os
import sqlite3
from datetime import date, datetime

DB_FILE = "aaswas.db"
SLOT_MINUTES = 15

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# (name, department, start_time, end_time, opd_days)
SAMPLE_DOCTORS = [
    ("Dr. Meera Nair", "General Medicine", "09:00", "13:00", "Mon,Tue,Wed,Thu,Fri,Sat"),
    ("Dr. Anil Kumar", "Cardiology", "10:00", "14:00", "Mon,Wed,Fri"),
    ("Dr. Fathima Rahman", "Paediatrics", "09:00", "12:00", "Mon,Tue,Wed,Thu,Fri,Sat"),
    ("Dr. Joseph Thomas", "Orthopaedics", "14:00", "17:00", "Tue,Thu,Sat"),
]

# Symptom words -> department. Used only to suggest a department, never to diagnose.
SAMPLE_SYMPTOMS = [
    ("fever", "General Medicine"), ("cold", "General Medicine"), ("cough", "General Medicine"),
    ("headache", "General Medicine"), ("vomiting", "General Medicine"),
    ("പനി", "General Medicine"), ("ചുമ", "General Medicine"), ("തലവേദന", "General Medicine"),
    ("palpitation", "Cardiology"), ("heart", "Cardiology"), ("blood pressure", "Cardiology"),
    ("bp", "Cardiology"), ("ഹൃദയം", "Cardiology"),
    ("child", "Paediatrics"), ("baby", "Paediatrics"), ("kid", "Paediatrics"), ("കുട്ടി", "Paediatrics"),
    ("bone", "Orthopaedics"), ("fracture", "Orthopaedics"), ("joint", "Orthopaedics"),
    ("back pain", "Orthopaedics"), ("knee", "Orthopaedics"), ("ഒടിവ്", "Orthopaedics"),
    ("മുട്ടുവേദന", "Orthopaedics"),
]

# Sample answers to common reception questions. The agent may answer only from this list.
HOSPITAL_INFO = {
    "OPD timings": "Monday to Saturday, 9:00 AM to 5:00 PM. Each doctor's days and hours are in the table below.",
    "Sundays and public holidays": "OPD closed. Casualty and pharmacy stay open.",
    "Casualty / emergency": "Open 24 hours, all days. Ambulance: 108",
    "Pharmacy": "Open 24 hours, all days",
    "Laboratory (blood tests)": "7:00 AM to 7:00 PM, Monday to Saturday. Fasting samples before 10:00 AM",
    "X-ray and scans": "8:00 AM to 8:00 PM, Monday to Saturday",
    "Visiting hours (in-patients)": "11:00 AM to 1:00 PM and 4:00 PM to 7:00 PM, one visitor at a time",
    "Billing and insurance desk": "8:00 AM to 8:00 PM, all days",
    "Consultation fee": "₹300 (General Medicine, Paediatrics), ₹500 (Cardiology, Orthopaedics)",
    "Address": "Aaswas Multi-Specialty Hospital, MG Road, Thiruvananthapuram",
    "Reception phone": "0471 123 4567 (sample number)",
}

APPOINTMENTS_TABLE = """
    CREATE TABLE IF NOT EXISTS appointments (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_name  TEXT NOT NULL,
        patient_phone TEXT NOT NULL,
        doctor_id     INTEGER NOT NULL REFERENCES doctors(id),
        appt_date     TEXT NOT NULL,
        appt_time     TEXT NOT NULL,
        token_no      INTEGER NOT NULL,
        created_by    TEXT NOT NULL,
        status        TEXT NOT NULL DEFAULT 'booked'   -- 'booked' or 'cancelled'
    )
"""

# No double booking: only one *booked* appointment per doctor, date and time.
ONE_BOOKING_PER_SLOT = """
    CREATE UNIQUE INDEX IF NOT EXISTS one_booking_per_slot
    ON appointments (doctor_id, appt_date, appt_time)
    WHERE status = 'booked'
"""


def _row_as_dict(cursor, row):
    return {column[0]: value for column, value in zip(cursor.description, row)}


def get_connection():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = _row_as_dict  # each row is a plain dict: row["name"]
    return conn


def init_db():
    """Create tables if missing, upgrade older versions, and add sample data once."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS staff_users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                salt          TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS doctors (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                department TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time   TEXT NOT NULL,
                opd_days   TEXT NOT NULL DEFAULT 'Mon,Tue,Wed,Thu,Fri,Sat'
            );
            CREATE TABLE IF NOT EXISTS patients (
                id     INTEGER PRIMARY KEY AUTOINCREMENT,
                name   TEXT NOT NULL,
                phone  TEXT UNIQUE NOT NULL,
                age    INTEGER,
                gender TEXT
            );
            CREATE TABLE IF NOT EXISTS symptom_map (
                keyword    TEXT NOT NULL,
                department TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS queue_status (
                doctor_id     INTEGER NOT NULL REFERENCES doctors(id),
                queue_date    TEXT NOT NULL,
                current_token INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (doctor_id, queue_date)
            );
            """
        )
        _create_or_upgrade_appointments(conn)

        doctor_columns = [row["name"] for row in conn.execute("PRAGMA table_info(doctors)")]
        if "opd_days" not in doctor_columns:
            # Database made by an older version: add OPD days and fill them for the sample doctors.
            conn.execute("ALTER TABLE doctors ADD COLUMN opd_days TEXT NOT NULL DEFAULT 'Mon,Tue,Wed,Thu,Fri,Sat'")
            conn.executemany(
                "UPDATE doctors SET opd_days = ? WHERE name = ?",
                [(days, name) for name, _, _, _, days in SAMPLE_DOCTORS],
            )

        if conn.execute("SELECT COUNT(*) AS n FROM doctors").fetchone()["n"] == 0:
            conn.executemany(
                "INSERT INTO doctors (name, department, start_time, end_time, opd_days) VALUES (?, ?, ?, ?, ?)",
                SAMPLE_DOCTORS,
            )
        if conn.execute("SELECT COUNT(*) AS n FROM symptom_map").fetchone()["n"] == 0:
            conn.executemany("INSERT INTO symptom_map VALUES (?, ?)", SAMPLE_SYMPTOMS)
        # Patients booked by an older version become registered patients.
        conn.execute(
            """INSERT INTO patients (name, phone)
               SELECT patient_name, patient_phone FROM appointments
               WHERE patient_phone NOT IN (SELECT phone FROM patients)
               GROUP BY patient_phone"""
        )


def _create_or_upgrade_appointments(conn):
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(appointments)")]
    if columns and "status" not in columns:
        # Database made by the first version (no status column): copy rows into the new table.
        conn.execute("ALTER TABLE appointments RENAME TO appointments_old")
        conn.execute(APPOINTMENTS_TABLE)
        conn.execute(
            """INSERT INTO appointments
               (id, patient_name, patient_phone, doctor_id, appt_date, appt_time, token_no, created_by)
               SELECT id, patient_name, patient_phone, doctor_id, appt_date, appt_time, token_no, created_by
               FROM appointments_old"""
        )
        conn.execute("DROP TABLE appointments_old")
    else:
        conn.execute(APPOINTMENTS_TABLE)
    conn.execute(ONE_BOOKING_PER_SLOT)


# ---------- Staff login ----------

def _hash_password(password, salt):
    # PBKDF2 with a random salt: the plain password is never stored.
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 100_000).hex()


def create_staff(username, password):
    """Returns (True, message) on success, (False, reason) on failure."""
    username = username.strip()
    if len(username) < 3:
        return False, "Username must be at least 3 characters."
    if len(password) < 6:
        return False, "Password must be at least 6 characters."
    salt = os.urandom(16).hex()
    try:
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO staff_users (username, password_hash, salt) VALUES (?, ?, ?)",
                (username, _hash_password(password, salt), salt),
            )
        return True, "Account created. You can log in now."
    except sqlite3.IntegrityError:
        return False, "That username is already taken."


def check_login(username, password):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT password_hash, salt FROM staff_users WHERE username = ?",
            (username.strip(),),
        ).fetchone()
    if row is None:
        return False
    return _hash_password(password, row["salt"]) == row["password_hash"]


# ---------- Agent tool: find_or_register_patient ----------

def _valid_phone(phone):
    return phone.isdigit() and len(phone) == 10


def find_patient(phone):
    with get_connection() as conn:
        return conn.execute("SELECT * FROM patients WHERE phone = ?", (phone.strip(),)).fetchone()


def register_patient(name, phone, age=None, gender=None):
    """Returns (True, patient_row) or (False, reason)."""
    name, phone = name.strip(), phone.strip()
    if not name:
        return False, "Patient name is required."
    if not _valid_phone(phone):
        return False, "Phone number must be 10 digits."
    try:
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO patients (name, phone, age, gender) VALUES (?, ?, ?, ?)",
                (name, phone, age, gender),
            )
    except sqlite3.IntegrityError:
        return False, "A patient with this phone number is already registered."
    return True, find_patient(phone)


def find_or_register_patient(name, phone):
    """Used when booking: returns the existing patient, or registers a new one."""
    patient = find_patient(phone)
    if patient is not None:
        return True, patient
    return register_patient(name, phone)


# ---------- Agent tool: suggest_department ----------

def suggest_department(symptom_text):
    """Counts matching symptom words per department and returns the best one (or None)."""
    text = symptom_text.lower()
    with get_connection() as conn:
        rows = conn.execute("SELECT keyword, department FROM symptom_map").fetchall()
    scores = {}
    for row in rows:
        if row["keyword"] in text:
            scores[row["department"]] = scores.get(row["department"], 0) + 1
    if not scores:
        return None
    return max(scores, key=scores.get)


# ---------- Agent tools: list_doctors, get_free_slots ----------

def get_departments():
    with get_connection() as conn:
        return [r["department"] for r in conn.execute("SELECT DISTINCT department FROM doctors ORDER BY department")]


def list_doctors(department=None):
    with get_connection() as conn:
        if department:
            return conn.execute("SELECT * FROM doctors WHERE department = ? ORDER BY name", (department,)).fetchall()
        return conn.execute("SELECT * FROM doctors ORDER BY department, name").fetchall()


def get_doctor(doctor_id):
    with get_connection() as conn:
        return conn.execute("SELECT * FROM doctors WHERE id = ?", (doctor_id,)).fetchone()


def time_slots(start_time, end_time, minutes=SLOT_MINUTES):
    """'09:00','10:00' -> ['09:00', '09:15', '09:30', '09:45']"""
    start_h, start_m = map(int, start_time.split(":"))
    end_h, end_m = map(int, end_time.split(":"))
    current, end = start_h * 60 + start_m, end_h * 60 + end_m
    slots = []
    while current < end:
        slots.append(f"{current // 60:02d}:{current % 60:02d}")
        current += minutes
    return slots


def sits_on(doctor, appt_date):
    """True if the doctor has OPD on that weekday."""
    return WEEKDAYS[appt_date.weekday()] in doctor["opd_days"].split(",")


def get_free_slots(doctor_id, appt_date):
    """Doctor's slots that day, minus booked slots, minus times already past (if today).
    Empty if the doctor has no OPD on that weekday."""
    doctor = get_doctor(doctor_id)
    if not sits_on(doctor, appt_date):
        return []
    with get_connection() as conn:
        booked = {
            r["appt_time"]
            for r in conn.execute(
                "SELECT appt_time FROM appointments WHERE doctor_id = ? AND appt_date = ? AND status = 'booked'",
                (doctor_id, appt_date.isoformat()),
            )
        }
    now = datetime.now().strftime("%H:%M")
    return [
        slot for slot in time_slots(doctor["start_time"], doctor["end_time"])
        if slot not in booked and not (appt_date == date.today() and slot <= now)
    ]


# ---------- Agent tools: book, cancel, reschedule ----------

def _next_token(conn, doctor_id, date_str):
    last = conn.execute(
        "SELECT MAX(token_no) AS last FROM appointments WHERE doctor_id = ? AND appt_date = ?",
        (doctor_id, date_str),
    ).fetchone()["last"]
    return (last or 0) + 1


def book_appointment(patient_name, patient_phone, doctor_id, appt_date, appt_time, created_by):
    """Returns (True, token_no) or (False, reason)."""
    if appt_date < date.today():
        return False, "Date cannot be in the past."
    ok, patient = find_or_register_patient(patient_name, patient_phone)
    if not ok:
        return False, patient  # patient holds the reason here
    date_str = appt_date.isoformat()
    with get_connection() as conn:
        token_no = _next_token(conn, doctor_id, date_str)
        try:
            conn.execute(
                """INSERT INTO appointments
                   (patient_name, patient_phone, doctor_id, appt_date, appt_time, token_no, created_by)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (patient["name"], patient["phone"], doctor_id, date_str, appt_time, token_no, created_by),
            )
        except sqlite3.IntegrityError:
            return False, "This slot is already booked for this doctor. Please pick another time."
    return True, token_no


def cancel_appointment(appt_id):
    """Marks a booked appointment as cancelled. Returns True if it was cancelled."""
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE appointments SET status = 'cancelled' WHERE id = ? AND status = 'booked'",
            (appt_id,),
        )
    return cursor.rowcount == 1


def reschedule_appointment(appt_id, new_date, new_time):
    """Moves a booked appointment to a new date/time with the same doctor.
    Returns (True, new_token_no) or (False, reason)."""
    if new_date < date.today():
        return False, "Date cannot be in the past."
    new_date_str = new_date.isoformat()
    with get_connection() as conn:
        appt = conn.execute(
            "SELECT * FROM appointments WHERE id = ? AND status = 'booked'", (appt_id,)
        ).fetchone()
        if appt is None:
            return False, "Appointment not found or already cancelled."
        if appt["appt_date"] == new_date_str and appt["appt_time"] == new_time:
            return False, "That is the same date and time."
        # Same day keeps its token; a new day gets the next token for that day.
        token_no = appt["token_no"] if appt["appt_date"] == new_date_str else _next_token(conn, appt["doctor_id"], new_date_str)
        try:
            conn.execute(
                "UPDATE appointments SET appt_date = ?, appt_time = ?, token_no = ? WHERE id = ?",
                (new_date_str, new_time, token_no, appt_id),
            )
        except sqlite3.IntegrityError:
            return False, "That slot is already booked. Please pick another time."
    return True, token_no


def get_appointments(appt_date=None, phone=None, only_upcoming_booked=False):
    """Appointments with doctor details, filtered by date, phone, or upcoming bookings."""
    query = """
        SELECT a.id, a.token_no, a.appt_date, a.appt_time, a.patient_name, a.patient_phone,
               a.doctor_id, d.name AS doctor, d.department, a.status, a.created_by
        FROM appointments a JOIN doctors d ON d.id = a.doctor_id
        WHERE 1 = 1
    """
    params = []
    if appt_date is not None:
        query += " AND a.appt_date = ?"
        params.append(appt_date.isoformat())
    if phone:
        query += " AND a.patient_phone = ?"
        params.append(phone.strip())
    if only_upcoming_booked:
        query += " AND a.status = 'booked' AND a.appt_date >= ?"
        params.append(date.today().isoformat())
    query += " ORDER BY a.appt_date, d.name, a.appt_time"
    with get_connection() as conn:
        return conn.execute(query, params).fetchall()


# ---------- Agent tool: get_token_status ----------

def get_current_token(doctor_id, queue_date):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT current_token FROM queue_status WHERE doctor_id = ? AND queue_date = ?",
            (doctor_id, queue_date.isoformat()),
        ).fetchone()
    return row["current_token"] if row else 0


def call_next_token(doctor_id, queue_date):
    """Staff action: the doctor is ready for the next patient. Returns the new current token."""
    new_token = get_current_token(doctor_id, queue_date) + 1
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO queue_status (doctor_id, queue_date, current_token) VALUES (?, ?, ?)
               ON CONFLICT (doctor_id, queue_date) DO UPDATE SET current_token = excluded.current_token""",
            (doctor_id, queue_date.isoformat(), new_token),
        )
    return new_token


def get_token_status(phone):
    """For each upcoming booking of this phone: token, current token, tokens ahead, wait in minutes."""
    result = []
    for appt in get_appointments(phone=phone, only_upcoming_booked=True):
        appt_date = date.fromisoformat(appt["appt_date"])
        current = get_current_token(appt["doctor_id"], appt_date)
        ahead = max(appt["token_no"] - current - 1, 0)
        result.append({
            "Date": appt["appt_date"], "Time": appt["appt_time"], "Doctor": appt["doctor"],
            "Your token": appt["token_no"], "Now serving": current or "Not started",
            "Tokens ahead": ahead, "Approx. wait (min)": ahead * SLOT_MINUTES,
        })
    return result