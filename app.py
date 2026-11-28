"""
Aaswas sample project: staff do by hand every action the voice agent will do.
Each screen shows the agent tool it stands for.

Run:  python -m streamlit run app.py
"""

from datetime import date

import pandas as pd
import streamlit as st

import db
from safety import is_emergency

st.set_page_config(page_title="Aaswas Staff Portal", page_icon="🏥")
db.init_db()

if "username" not in st.session_state:
    st.session_state.username = None


def tool_caption(text):
    st.caption(f"🤖 In the final project the voice agent does this with: {text}")


def show_flash():
    # Message saved before a page reload (st.rerun), shown once.
    if "flash" in st.session_state:
        st.success(st.session_state.pop("flash"))


def show_table(rows, drop=("id", "doctor_id")):
    table = pd.DataFrame([dict(r) for r in rows]).drop(columns=list(drop), errors="ignore")
    table = table.rename(columns={
        "token_no": "Token", "appt_date": "Date", "appt_time": "Time", "patient_name": "Patient",
        "patient_phone": "Phone", "doctor": "Doctor", "department": "Department",
        "status": "Status", "created_by": "Booked by",
    })
    st.dataframe(table, hide_index=True, width="stretch")


def appointment_label(r):
    return f"Token {r['token_no']} · {r['patient_name']} · {r['doctor']} · {r['appt_date']} {r['appt_time']}"


# ---------- Login ----------

def login_page():
    st.title("🏥 Aaswas Staff Portal")
    st.caption("Sample project for the Aaswas AI voice receptionist")
    login_tab, register_tab = st.tabs(["Login", "Create staff account"])

    with login_tab:
        with st.form("login_form"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Login")
        if submitted:
            if db.check_login(username, password):
                st.session_state.username = username.strip()
                st.rerun()
            else:
                st.error("Wrong username or password.")

    with register_tab:
        with st.form("register_form"):
            new_username = st.text_input("New username")
            new_password = st.text_input("New password", type="password")
            confirm = st.text_input("Confirm password", type="password")
            created = st.form_submit_button("Create account")
        if created:
            if new_password != confirm:
                st.error("Passwords do not match.")
            else:
                ok, message = db.create_staff(new_username, new_password)
                (st.success if ok else st.error)(message)


# ---------- Screens (one per agent tool) ----------

def patient_page():
    st.header("Find / register patient")
    tool_caption("`find_or_register_patient`")
    phone = st.text_input("Patient phone number (10 digits)")
    if not phone:
        return
    patient = db.find_patient(phone)
    if patient:
        st.success(f"Found: {patient['name']} · age {patient['age'] or '-'} · {patient['gender'] or '-'}")
        rows = db.get_appointments(phone=phone)
        if rows:
            st.write("Appointments of this patient:")
            show_table(rows)
        return
    st.info("No patient with this number. Register below.")
    with st.form("register_patient", clear_on_submit=True):
        name = st.text_input("Name")
        age = st.number_input("Age", min_value=0, max_value=120, value=30)
        gender = st.selectbox("Gender", ["Female", "Male", "Other"])
        submitted = st.form_submit_button("Register patient")
    if submitted:
        ok, result = db.register_patient(name, phone, int(age), gender)
        if ok:
            st.session_state.flash = f"Registered {result['name']}."
            st.rerun()
        st.error(result)


def suggest_page():
    st.header("Suggest department")
    tool_caption("`suggest_department` (emergency words are checked first)")
    symptoms = st.text_input("Patient's problem, in English or Malayalam", placeholder="e.g. fever and cough for 3 days")
    if not symptoms:
        return
    if is_emergency(symptoms):
        st.error("🚨 EMERGENCY. Tell the caller: call 108 or come to Casualty now. Alert the duty staff.")
        return
    department = db.suggest_department(symptoms)
    if department is None:
        st.warning("No matching department. Suggest General Medicine, or ask for more details.")
        return
    st.success(f"Suggested department: {department} (a suggestion only, not a diagnosis)")
    doctors = db.list_doctors(department)
    if doctors:
        st.write("Doctors in this department: " + ", ".join(d["name"] for d in doctors))
    else:
        st.warning("No doctor is listed in this department yet.")


def doctors_page():
    st.header("Doctors and free slots")
    tool_caption("`list_doctors` and `get_free_slots`")
    department = st.selectbox("Department", ["All"] + db.get_departments())
    doctors = db.list_doctors(None if department == "All" else department)
    show_doctor_timings(doctors)
    st.subheader("Free slots")
    doctor = st.selectbox("Doctor", doctors, format_func=lambda d: d["name"])
    day = st.date_input("Date", min_value=date.today())
    slots = db.get_free_slots(doctor["id"], day)
    if not db.sits_on(doctor, day):
        st.warning(f"{doctor['name']} has no OPD on {day:%A}. OPD days: {doctor['opd_days']}")
    elif slots:
        st.write(f"{len(slots)} free slot(s): " + ", ".join(slots))
    else:
        st.warning("No free slots on this date.")


def book_page():
    st.header("Book appointment")
    tool_caption("`book_appointment`")
    show_flash()
    doctor = st.selectbox("Doctor", db.list_doctors(), format_func=lambda d: f"{d['name']} ({d['department']})")
    day = st.date_input("Date", min_value=date.today())
    slots = db.get_free_slots(doctor["id"], day)
    if not slots:
        if not db.sits_on(doctor, day):
            st.warning(f"{doctor['name']} has no OPD on {day:%A}. OPD days: {doctor['opd_days']}")
        else:
            st.warning("No free slots for this doctor on this date. Pick another date.")
        return
    with st.form("book_form", clear_on_submit=True):
        phone = st.text_input("Phone number (10 digits)")
        name = st.text_input("Patient name (needed only for a new patient)")
        slot = st.selectbox("Free time slot", slots)
        submitted = st.form_submit_button("Book appointment")
    if submitted:
        existing = db.find_patient(phone)
        ok, result = db.book_appointment(existing["name"] if existing else name, phone, doctor["id"], day, slot,
                                         st.session_state.username)
        if ok:
            st.session_state.flash = f"Booked with {doctor['name']} on {day} at {slot}. Token number: {result}"
            st.rerun()
        st.error(result)


def view_cancel_page():
    st.header("View and cancel appointments")
    tool_caption("`cancel_appointment`")
    show_flash()
    show_all = st.checkbox("Show all dates")
    chosen_date = None if show_all else st.date_input("Date", value=date.today())
    rows = db.get_appointments(chosen_date)
    if not rows:
        st.info("No appointments found.")
        return
    show_table(rows)
    st.caption(f"{len(rows)} appointment(s)")

    booked = [r for r in rows if r["status"] == "booked"]
    if not booked:
        return
    st.subheader("Cancel an appointment")
    choice = st.selectbox("Appointment to cancel", booked, format_func=appointment_label)
    if st.button("Cancel appointment"):
        if db.cancel_appointment(choice["id"]):
            st.session_state.flash = f"Cancelled: {appointment_label(choice)}"
        st.rerun()


def reschedule_page():
    st.header("Reschedule appointment")
    tool_caption("`reschedule_appointment`")
    show_flash()
    phone = st.text_input("Filter by patient phone (optional)")
    upcoming = db.get_appointments(phone=phone or None, only_upcoming_booked=True)
    if not upcoming:
        st.info("No upcoming booked appointments.")
        return
    appt = st.selectbox("Appointment to move", upcoming, format_func=appointment_label)
    new_day = st.date_input("New date", min_value=date.today())
    slots = db.get_free_slots(appt["doctor_id"], new_day)
    if not slots:
        st.warning(f"{appt['doctor']} has no free slots on this date (or no OPD that day).")
        return
    new_slot = st.selectbox("New time (free slots only)", slots)
    if st.button("Reschedule"):
        ok, result = db.reschedule_appointment(appt["id"], new_day, new_slot)
        if ok:
            st.session_state.flash = f"Moved to {new_day} at {new_slot}. Token number: {result}"
            st.rerun()
        st.error(result)


def token_page():
    st.header("Token status")
    tool_caption("`get_token_status`")
    phone = st.text_input("Patient phone number")
    if phone:
        status = db.get_token_status(phone)
        if status:
            st.dataframe(pd.DataFrame(status), hide_index=True, width="stretch")
        else:
            st.info("No upcoming appointments for this number.")

    st.subheader("Staff: call next token")
    st.caption("The doctor is ready for the next patient. This updates 'Now serving' for callers.")
    doctor = st.selectbox("Doctor", db.list_doctors(), format_func=lambda d: d["name"], key="queue_doctor")
    st.write(f"Now serving today: **{db.get_current_token(doctor['id'], date.today()) or 'not started'}**")
    if st.button("Call next token"):
        db.call_next_token(doctor["id"], date.today())
        st.rerun()


def show_doctor_timings(doctors):
    table = pd.DataFrame([dict(d) for d in doctors])[["name", "department", "opd_days", "start_time", "end_time"]]
    st.dataframe(table.rename(columns={
        "name": "Doctor", "department": "Department", "opd_days": "OPD days",
        "start_time": "From", "end_time": "To"}), hide_index=True, width="stretch")


def info_page():
    st.header("Hospital information")
    tool_caption("written into the agent's instructions (no tool needed)")
    st.caption("The agent answers only from this list. Anything not here: it says it doesn't know and offers a staff member.")
    for topic, answer in db.HOSPITAL_INFO.items():
        st.write(f"**{topic}:** {answer}")
    st.subheader("Doctor OPD timings")
    show_doctor_timings(db.list_doctors())


PAGES = {
    "Find / register patient": patient_page,
    "Suggest department": suggest_page,
    "Doctors and free slots": doctors_page,
    "Book appointment": book_page,
    "View and cancel": view_cancel_page,
    "Reschedule": reschedule_page,
    "Token status": token_page,
    "Hospital info": info_page,
}

if st.session_state.username is None:
    login_page()
else:
    st.sidebar.write(f"Logged in as **{st.session_state.username}**")
    page = st.sidebar.radio("Menu", list(PAGES))
    if st.sidebar.button("Logout"):
        st.session_state.username = None
        st.rerun()
    PAGES[page]()