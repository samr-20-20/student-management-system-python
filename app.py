from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle
)
from openpyxl import Workbook
from flask import send_file
from flask import Flask, render_template, request, redirect, url_for, session, flash
from pathlib import Path
import hashlib

from config import Config
from database import get_db_connection

BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__, template_folder=str(BASE_DIR / "templates"))
app.secret_key = Config.SECRET_KEY

# Available user roles and their database tables
USER_TABLES = {
    "admin": ("admin", "admin_id"),
    "faculty": ("faculty", "faculty_id"),
    "student": ("students", "student_id")
}


@app.route("/", methods=["GET", "POST"])
def home():

    if request.method == "POST":

        role = request.form.get("role")
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if role not in USER_TABLES:
            flash("Please select a valid role.")
            return redirect(url_for("home"))

        if not username or not password:
            flash("Please enter username and password.")
            return redirect(url_for("home"))

        table, id_column = USER_TABLES[role]

        connection = get_db_connection()

        if connection is None:
            flash("Database connection failed. Check MySQL settings.")
            return redirect(url_for("home"))

        try:
            cursor = connection.cursor(dictionary=True)

            query = f"""
                SELECT * FROM {table}
                WHERE username = %s
            """

            cursor.execute(query, (username,))
            user = cursor.fetchone()

            hashed_password = hashlib.sha256(
                password.encode()
            ).hexdigest()

            if user and user["password_hash"] == hashed_password:

                session["user_id"] = user[id_column]
                session["username"] = username
                session["role"] = role

                return redirect(url_for("dashboard"))

            else:
                flash("Invalid username or password.")

        except Exception as error:
            print("LOGIN ERROR:", error)
            flash("Something went wrong during login.")

        finally:
            cursor.close()
            connection.close()

        return redirect(url_for("home"))

    return render_template("login.html")






@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("home"))

    role = session.get("role")

    if role == "admin":
        connection = get_db_connection()

        if connection is None:
            flash("Database connection failed!")
            return redirect(url_for("home"))

        cursor = connection.cursor(dictionary=True)

        try:
            # Existing dashboard counts
            cursor.execute("SELECT COUNT(*) AS total FROM students")
            student_count = cursor.fetchone()["total"]

            cursor.execute("SELECT COUNT(*) AS total FROM faculty")
            faculty_count = cursor.fetchone()["total"]

            cursor.execute("SELECT COUNT(*) AS total FROM subjects")
            subject_count = cursor.fetchone()["total"]

            # Total, present and absent attendance
            cursor.execute("""
                SELECT
                    COUNT(*) AS total_attendance,
                    COALESCE(SUM(
                        CASE WHEN status = 'Present' THEN 1 ELSE 0 END
                    ), 0) AS present_count,
                    COALESCE(SUM(
                        CASE WHEN status = 'Absent' THEN 1 ELSE 0 END
                    ), 0) AS absent_count
                FROM attendance
            """)

            attendance_stats = cursor.fetchone()

            total_attendance = attendance_stats["total_attendance"]
            present_count = attendance_stats["present_count"]
            absent_count = attendance_stats["absent_count"]

            # Calculate overall attendance percentage
            if total_attendance > 0:
                overall_percentage = round(
                    (present_count / total_attendance) * 100, 2
                )
            else:
                overall_percentage = 0

            # Count students having less than 75%
            # attendance in at least one subject
            cursor.execute("""
                SELECT COUNT(DISTINCT student_id) AS low_attendance_count
                FROM (
                    SELECT
                        student_id,
                        subject_id,
                        SUM(
                            CASE WHEN status = 'Present' THEN 1 ELSE 0 END
                        ) * 100.0 / COUNT(*) AS percentage
                    FROM attendance
                    GROUP BY student_id, subject_id
                    HAVING percentage < 75
                ) AS low_attendance
            """)

            low_attendance_count = cursor.fetchone()["low_attendance_count"]

            return render_template(
                "dashboard.html",
                student_count=student_count,
                faculty_count=faculty_count,
                subject_count=subject_count,
                total_attendance=total_attendance,
                present_count=present_count,
                absent_count=absent_count,
                overall_percentage=overall_percentage,
                low_attendance_count=low_attendance_count
            )

        except Exception as error:
            print("DASHBOARD ERROR:", error)
            flash("Unable to load dashboard statistics.")
            return redirect(url_for("home"))

        finally:
            cursor.close()
            connection.close()

    elif role == "faculty":
        return render_template("faculty_dashboard.html")

    elif role == "student":
        return render_template("student_dashboard.html")

    return redirect(url_for("home"))





@app.route("/logout")
def logout():

    session.clear()
    return redirect(url_for("home"))


# ----------------------------------
# MANAGE STUDENTS
# ----------------------------------



@app.route("/students")
def students():

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    search = request.args.get("search", "").strip()

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT student_id, roll_no, name, father_name,
               email, mobile_no, dob, course, semester, username
        FROM students
        WHERE roll_no LIKE %s OR name LIKE %s
        ORDER BY student_id DESC
    """, (f"%{search}%", f"%{search}%"))

    student_list = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template(
        "students.html",
        student_list=student_list,
        search=search
    )



@app.route("/add_student", methods=["POST"])
def add_student():

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    roll_no = request.form.get("roll_no", "").strip()
    name = request.form.get("name", "").strip()
    father_name = request.form.get("father_name", "").strip()
    email = request.form.get("email", "").strip()
    mobile_no = request.form.get("mobile_no", "").strip()
    dob = request.form.get("dob") or None
    course = request.form.get("course", "").strip()
    semester = request.form.get("semester")
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    if not all([roll_no, name, course, semester, username, password]):
        flash("Please fill in all required fields.")
        return redirect(url_for("students"))

    password_hash = hashlib.sha256(
        password.encode()
    ).hexdigest()

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("students"))

    cursor = connection.cursor()

    try:
        query = """
            INSERT INTO students
            (roll_no, name, father_name, email, mobile_no,
             dob, course, semester, username, password_hash)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """

        values = (
            roll_no, name, father_name, email, mobile_no,
            dob, course, semester, username, password_hash
        )

        cursor.execute(query, values)
        connection.commit()

        flash("Student added successfully!")

    except Exception as error:
        connection.rollback()
        print("STUDENT INSERT ERROR:", error)
        flash("Could not add student. Check for duplicate roll number or username.")

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("students"))

# ----------------------------------
# MANAGE FACULTY
# ----------------------------------

@app.route("/faculty")
def faculty():

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT faculty_id, name, email, mobile_no, username
        FROM faculty
        ORDER BY faculty_id DESC
    """)

    faculty_list = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template(
        "faculty.html",
        faculty_list=faculty_list
    )


@app.route("/add_faculty", methods=["POST"])
def add_faculty():

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip()
    mobile_no = request.form.get("mobile_no", "").strip()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    if not all([name, email, username, password]):
        flash("Please fill in all required fields.")
        return redirect(url_for("faculty"))

    password_hash = hashlib.sha256(
        password.encode()
    ).hexdigest()

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("faculty"))

    cursor = connection.cursor()

    try:
        query = """
            INSERT INTO faculty
            (name, email, mobile_no, username, password_hash)
            VALUES (%s, %s, %s, %s, %s)
        """

        values = (
            name,
            email,
            mobile_no,
            username,
            password_hash
        )

        cursor.execute(query, values)
        connection.commit()

        flash("Faculty added successfully!")

    except Exception as error:
        connection.rollback()
        print("FACULTY INSERT ERROR:", error)
        flash("Could not add faculty. Check for duplicate username or email.")

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("faculty"))

# ----------------------------------
# MANAGE SUBJECTS
# ----------------------------------


@app.route("/subjects")
def subjects():

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    search = request.args.get("search", "").strip()

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT faculty_id, name
            FROM faculty
            ORDER BY name
        """)

        faculty_list = cursor.fetchall()

        query = """
            SELECT s.subject_id, s.subject_code,
                   s.subject_name, s.course,
                   s.semester, s.faculty_id,
                   f.name AS faculty_name
            FROM subjects s
            LEFT JOIN faculty f
            ON s.faculty_id = f.faculty_id
            WHERE s.subject_code LIKE %s
               OR s.subject_name LIKE %s
               OR s.course LIKE %s
               OR CAST(s.semester AS CHAR) LIKE %s
            ORDER BY s.subject_id DESC
        """

        search_value = "%" + search + "%"

        cursor.execute(query, (
            search_value,
            search_value,
            search_value,
            search_value
        ))

        subject_list = cursor.fetchall()

        return render_template(
            "subjects.html",
            faculty_list=faculty_list,
            subject_list=subject_list,
            search=search
        )

    except Exception as error:
        print("SUBJECT PAGE ERROR:", error)
        flash("Could not load subjects.")

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("dashboard"))

@app.route("/edit_subject/<int:subject_id>", methods=["GET", "POST"])
def edit_subject(subject_id):

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("subjects"))

    cursor = connection.cursor(dictionary=True)

    try:
        if request.method == "POST":

            subject_code = request.form.get("subject_code", "").strip()
            subject_name = request.form.get("subject_name", "").strip()
            course = request.form.get("course", "").strip()
            semester = request.form.get("semester")
            faculty_id = request.form.get("faculty_id")

            if not all([subject_code, subject_name, course,
                        semester, faculty_id]):
                flash("Please fill in all subject details.")
                return redirect(url_for(
                    "edit_subject", subject_id=subject_id
                ))

            cursor.execute("""
                UPDATE subjects
                SET subject_code=%s,
                    subject_name=%s,
                    course=%s,
                    semester=%s,
                    faculty_id=%s
                WHERE subject_id=%s
            """, (
                subject_code, subject_name, course,
                semester, faculty_id, subject_id
            ))

            connection.commit()
            flash("Subject updated successfully!")

            return redirect(url_for("subjects"))

        cursor.execute("""
            SELECT * FROM subjects
            WHERE subject_id=%s
        """, (subject_id,))

        subject = cursor.fetchone()

        if subject is None:
            flash("Subject not found.")
            return redirect(url_for("subjects"))

        cursor.execute("""
            SELECT faculty_id, name
            FROM faculty
            ORDER BY name
        """)

        faculty_list = cursor.fetchall()

        return render_template(
            "edit_subject.html",
            subject=subject,
            faculty_list=faculty_list
        )

    except Exception as error:
        connection.rollback()
        print("EDIT SUBJECT ERROR:", error)
        flash("Could not update subject.")
        return redirect(url_for("subjects"))

    finally:
        cursor.close()
        connection.close()


@app.route("/add_subject", methods=["POST"])
def add_subject():

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    subject_code = request.form.get("subject_code", "").strip()
    subject_name = request.form.get("subject_name", "").strip()
    course = request.form.get("course", "").strip()
    semester = request.form.get("semester")
    faculty_id = request.form.get("faculty_id")

    if not all([
        subject_code, subject_name, course,
        semester, faculty_id
    ]):
        flash("Please fill in all subject details.")
        return redirect(url_for("subjects"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("subjects"))

    cursor = connection.cursor()

    try:
        query = """
            INSERT INTO subjects
            (subject_code, subject_name, course, semester, faculty_id)
            VALUES (%s, %s, %s, %s, %s)
        """

        values = (
            subject_code,
            subject_name,
            course,
            semester,
            faculty_id
        )

        cursor.execute(query, values)
        connection.commit()

        flash("Subject added successfully!")

    except Exception as error:
        connection.rollback()
        print("SUBJECT INSERT ERROR:", error)
        flash("Could not add subject. Check the subject code and faculty.")

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("subjects"))
@app.route("/delete_subject/<int:subject_id>", methods=["POST"])
def delete_subject(subject_id):

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("subjects"))

    cursor = connection.cursor()

    try:
        cursor.execute("""
            DELETE FROM subjects
            WHERE subject_id=%s
        """, (subject_id,))

        connection.commit()

        flash("Subject deleted successfully!")

    except Exception as error:
        connection.rollback()
        print("DELETE SUBJECT ERROR:", error)
        flash("Could not delete subject.")

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("subjects"))


@app.route("/mark_attendance", methods=["GET", "POST"])
def mark_attendance():

    if "user_id" not in session or session.get("role") != "faculty":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed!")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    cursor.execute(
        """
        SELECT subject_id, subject_name
        FROM subjects
        WHERE faculty_id = %s
        """,
        (session["user_id"],)
    )
    subject_list = cursor.fetchall()

    student_list = []
    selected_subject = ""
    attendance_date = ""

    if request.method == "POST":
        selected_subject = request.form.get("subject_id")
        attendance_date = request.form.get("attendance_date")
        action = request.form.get("action")

        # Check that this subject belongs to the logged-in faculty
        cursor.execute(
            """
            SELECT course, semester
            FROM subjects
            WHERE subject_id = %s AND faculty_id = %s
            """,
            (selected_subject, session["user_id"])
        )
        subject = cursor.fetchone()

        if not subject:
            flash("Invalid subject selected!")

        elif not attendance_date:
            flash("Please select an attendance date!")

        elif action == "load":
            cursor.execute(
                """
                SELECT student_id, roll_no, name
                FROM students
                WHERE course = %s AND semester = %s
                ORDER BY roll_no
                """,
                (subject["course"], subject["semester"])
            )
            student_list = cursor.fetchall()

            if not student_list:
                flash("No students found for this subject.")

        elif action == "save":
            cursor.execute(
                """
                SELECT student_id
                FROM students
                WHERE course = %s AND semester = %s
                """,
                (subject["course"], subject["semester"])
            )
            students = cursor.fetchall()

            for student in students:
                student_id = student["student_id"]
                status = request.form.get(f"status_{student_id}")

                if status not in ["Present", "Absent"]:
                    continue

                cursor.execute(
                    """
                    INSERT INTO attendance
                    (student_id, subject_id, attendance_date, status)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE status = VALUES(status)
                    """,
                    (student_id, selected_subject, attendance_date, status)
                )

            connection.commit()
            flash("Attendance saved successfully!")

    cursor.close()
    connection.close()

    return render_template(
        "mark_attendance.html",
        subject_list=subject_list,
        student_list=student_list,
        selected_subject=selected_subject,
        attendance_date=attendance_date
    )


@app.route("/student_attendance")
def student_attendance():

    if "user_id" not in session or session.get("role") != "student":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed!")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    cursor.execute(
        """
        SELECT
            s.subject_name,
            SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present,
            SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent,
            COUNT(a.attendance_id) AS total,
            ROUND(
                SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END)
                * 100.0 / NULLIF(COUNT(a.attendance_id), 0), 2
            ) AS percentage
        FROM attendance a
        JOIN subjects s ON a.subject_id = s.subject_id
        WHERE a.student_id = %s
        GROUP BY s.subject_id, s.subject_name
        ORDER BY s.subject_name
        """,
        (session["user_id"],)
    )

    attendance_list = cursor.fetchall()
    total_present = sum(item["present"] for item in attendance_list)
    total_classes = sum(item["total"] for item in attendance_list)

    overall_percentage = 0

    if total_classes > 0:
        overall_percentage = round(
            (total_present / total_classes) * 100, 2
        )

    cursor.close()
    connection.close()

    return render_template(
        "student_attendance.html",
        attendance_list=attendance_list,
        overall_percentage=overall_percentage,
        total_present=total_present,
        total_classes=total_classes
    )




@app.route("/admin_attendance")
def admin_attendance():

    if "user_id" not in session or session.get("role") != "admin":
        return redirect(url_for("home"))

    search = request.args.get("search", "").strip()
    attendance_date = request.args.get("date", "").strip()

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:

        query = """
            SELECT
                st.roll_no,
                st.name,
                sub.subject_name,
                a.attendance_date,
                a.status

            FROM attendance a

            JOIN students st
                ON a.student_id = st.student_id

            JOIN subjects sub
                ON a.subject_id = sub.subject_id

            WHERE 1=1
        """

        values = []

        # Search by student name or roll number
        if search:
            query += """
                AND (st.name LIKE %s OR st.roll_no LIKE %s)
            """

            values.extend([
                "%" + search + "%",
                "%" + search + "%"
            ])

        # Filter by attendance date
        if attendance_date:
            query += " AND a.attendance_date = %s"
            values.append(attendance_date)

        query += " ORDER BY a.attendance_date DESC"

        cursor.execute(query, tuple(values))

        attendance_records = cursor.fetchall()

        return render_template(
            "admin_attendance.html",
            attendance_records=attendance_records,
            search=search,
            attendance_date=attendance_date
        )

    except Exception as error:

        print("ADMIN ATTENDANCE ERROR:", error)

        flash("Could not load attendance records.")

        return redirect(url_for("dashboard"))

    finally:
        cursor.close()
        connection.close()




@app.route("/faculty_attendance")
def faculty_attendance():

    if "user_id" not in session or session.get("role") != "faculty":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed!")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    cursor.execute(
        """
        SELECT
            a.attendance_id,
            st.roll_no,
            st.name,
            sub.subject_name,
            a.attendance_date,
            a.status
        FROM attendance a
        JOIN students st ON a.student_id = st.student_id
        JOIN subjects sub ON a.subject_id = sub.subject_id
        WHERE sub.faculty_id = %s
        ORDER BY a.attendance_date DESC
        """,
        (session["user_id"],)
    )

    attendance_records = cursor.fetchall()

    cursor.close()
    connection.close()

    return render_template(
        "faculty_attendance.html",
        attendance_records=attendance_records
    )


@app.route("/edit_student/<int:student_id>", methods=["GET", "POST"])
def edit_student(student_id):

    if "user_id" not in session or session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed!")
        return redirect(url_for("students"))

    cursor = connection.cursor(dictionary=True)

    if request.method == "POST":
        cursor.execute(
            """
            UPDATE students
            SET roll_no=%s, name=%s, father_name=%s,
                email=%s, mobile_no=%s, dob=%s,
                course=%s, semester=%s
            WHERE student_id=%s
            """,
            (
                request.form["roll_no"],
                request.form["name"],
                request.form["father_name"],
                request.form["email"],
                request.form["mobile_no"],
                request.form["dob"] or None,
                request.form["course"],
                request.form["semester"],
                student_id
            )
        )

        connection.commit()
        cursor.close()
        connection.close()

        flash("Student updated successfully!")
        return redirect(url_for("students"))

    cursor.execute(
        "SELECT * FROM students WHERE student_id=%s",
        (student_id,)
    )
    student = cursor.fetchone()

    cursor.close()
    connection.close()

    if student is None:
        flash("Student not found!")
        return redirect(url_for("students"))

    return render_template("edit_student.html", student=student)


@app.route("/delete_student/<int:student_id>", methods=["POST"])
def delete_student(student_id):

    if "user_id" not in session or session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()
    if connection is None:
        flash("Database connection failed!")
        return redirect(url_for("students"))

    cursor = connection.cursor()

    cursor.execute(
        "DELETE FROM attendance WHERE student_id=%s",
        (student_id,)
    )

    cursor.execute(
        "DELETE FROM students WHERE student_id=%s",
        (student_id,)
    )

    connection.commit()
    cursor.close()
    connection.close()

    flash("Student deleted successfully!")
    return redirect(url_for("students"))

@app.route("/edit_faculty/<int:faculty_id>", methods=["GET", "POST"])
def edit_faculty(faculty_id):

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("faculty"))

    cursor = connection.cursor(dictionary=True)

    if request.method == "POST":

        cursor.execute("""
            UPDATE faculty
            SET name=%s, email=%s, mobile_no=%s
            WHERE faculty_id=%s
        """, (
            request.form["name"],
            request.form["email"],
            request.form["mobile_no"],
            faculty_id
        ))

        connection.commit()

        cursor.close()
        connection.close()

        flash("Faculty updated successfully!")
        return redirect(url_for("faculty"))

    cursor.execute(
        "SELECT * FROM faculty WHERE faculty_id=%s",
        (faculty_id,)
    )

    faculty_member = cursor.fetchone()

    cursor.close()
    connection.close()

    if faculty_member is None:
        flash("Faculty not found!")
        return redirect(url_for("faculty"))

    return render_template(
        "edit_faculty.html",
        faculty=faculty_member
    )


@app.route("/delete_faculty/<int:faculty_id>", methods=["POST"])
def delete_faculty(faculty_id):

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("faculty"))

    cursor = connection.cursor()

    # Check whether this faculty member has assigned subjects
    cursor.execute(
        "SELECT COUNT(*) FROM subjects WHERE faculty_id=%s",
        (faculty_id,)
    )

    subject_count = cursor.fetchone()[0]

    if subject_count > 0:
        cursor.close()
        connection.close()

        flash("Cannot delete faculty. Reassign their subjects first!")
        return redirect(url_for("faculty"))

    cursor.execute(
        "DELETE FROM faculty WHERE faculty_id=%s",
        (faculty_id,)
    )

    connection.commit()

    cursor.close()
    connection.close()

    flash("Faculty deleted successfully!")
    return redirect(url_for("faculty"))

@app.route("/edit_attendance/<int:attendance_id>", methods=["GET", "POST"])
def edit_attendance(attendance_id):

    if "user_id" not in session or session.get("role") != "faculty":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed!")
        return redirect(url_for("faculty_attendance"))

    cursor = connection.cursor(dictionary=True)

    if request.method == "POST":

        status = request.form.get("status")

        if status not in ["Present", "Absent"]:
            cursor.close()
            connection.close()
            flash("Invalid attendance status!")
            return redirect(url_for(
                "edit_attendance",
                attendance_id=attendance_id
            ))

        cursor.execute(
            """
            UPDATE attendance a
            JOIN subjects sub ON a.subject_id = sub.subject_id
            SET a.status = %s
            WHERE a.attendance_id = %s
            AND sub.faculty_id = %s
            """,
            (status, attendance_id, session["user_id"])
        )

        connection.commit()

        cursor.close()
        connection.close()

        flash("Attendance updated successfully!")
        return redirect(url_for("faculty_attendance"))

    cursor.execute(
        """
        SELECT a.attendance_id, a.status, a.attendance_date,
               st.name, st.roll_no, sub.subject_name
        FROM attendance a
        JOIN students st ON a.student_id = st.student_id
        JOIN subjects sub ON a.subject_id = sub.subject_id
        WHERE a.attendance_id = %s
        AND sub.faculty_id = %s
        """,
        (attendance_id, session["user_id"])
    )

    record = cursor.fetchone()

    cursor.close()
    connection.close()

    if record is None:
        flash("Attendance record not found!")
        return redirect(url_for("faculty_attendance"))

    return render_template(
        "edit_attendance.html",
        record=record
    )

@app.route("/export_faculty_attendance")
def export_faculty_attendance():

    if "user_id" not in session or session.get("role") != "faculty":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed!")
        return redirect(url_for("faculty_attendance"))

    cursor = connection.cursor()

    cursor.execute(
        """
        SELECT
            st.roll_no,
            st.name,
            sub.subject_name,
            a.attendance_date,
            a.status
        FROM attendance a
        JOIN students st ON a.student_id = st.student_id
        JOIN subjects sub ON a.subject_id = sub.subject_id
        WHERE sub.faculty_id = %s
        ORDER BY a.attendance_date DESC
        """,
        (session["user_id"],)
    )

    records = cursor.fetchall()

    cursor.close()
    connection.close()

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Attendance Report"

    sheet.append([
        "Roll Number",
        "Student Name",
        "Subject",
        "Attendance Date",
        "Status"
    ])

    for record in records:
        sheet.append(list(record))

    output = BytesIO()
    workbook.save(output)
    output.seek(0)

    return send_file(
        output,
        as_attachment=True,
        download_name="faculty_attendance.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

@app.route("/attendance_percentage")
def attendance_percentage():

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:

        cursor.execute("""
            SELECT
                s.student_id,
                s.roll_no,
                s.name AS student_name,

                sub.subject_code,
                sub.subject_name,

                COUNT(a.attendance_id) AS total_classes,

                SUM(
                    CASE
                        WHEN a.status = 'Present' THEN 1
                        ELSE 0
                    END
                ) AS attended_classes,

                SUM(
                    CASE
                        WHEN a.status = 'Absent' THEN 1
                        ELSE 0
                    END
                ) AS absent_classes,

                ROUND(
                    SUM(
                        CASE
                            WHEN a.status = 'Present' THEN 1
                            ELSE 0
                        END
                    ) * 100.0 / COUNT(a.attendance_id),
                    2
                ) AS attendance_percentage

            FROM attendance a

            JOIN students s
                ON a.student_id = s.student_id

            JOIN subjects sub
                ON a.subject_id = sub.subject_id

            GROUP BY
                s.student_id,
                s.roll_no,
                s.name,
                sub.subject_code,
                sub.subject_name

            ORDER BY s.name, sub.subject_name
        """)

        attendance_list = cursor.fetchall()

        return render_template(
            "attendance_percentage.html",
            attendance_list=attendance_list
        )

    except Exception as error:

        print("ATTENDANCE PERCENTAGE ERROR:", error)

        flash("Could not calculate attendance percentage.")

        return redirect(url_for("dashboard"))

    finally:
        cursor.close()
        connection.close()

@app.route("/download_attendance_excel")
def download_attendance_excel():

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:

        cursor.execute("""
            SELECT
                s.roll_no,
                s.name AS student_name,
                sub.subject_code,
                sub.subject_name,
                a.attendance_date,
                a.status

            FROM attendance a

            JOIN students s
                ON a.student_id = s.student_id

            JOIN subjects sub
                ON a.subject_id = sub.subject_id

            ORDER BY s.name, sub.subject_name,
                     a.attendance_date
        """)

        attendance_records = cursor.fetchall()

        # Calculate attendance for each student and subject
        attendance_counts = {}

        for record in attendance_records:

            key = (
                record["roll_no"],
                record["subject_code"]
            )

            if key not in attendance_counts:
                attendance_counts[key] = {
                    "total": 0,
                    "present": 0
                }

            attendance_counts[key]["total"] += 1

            if record["status"] == "Present":
                attendance_counts[key]["present"] += 1

        # Create Excel workbook
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Attendance Report"

        # Excel headings
        headers = [
            "Roll Number",
            "Student Name",
            "Subject Code",
            "Subject Name",
            "Attendance Date",
            "Status",
            "Attendance Percentage"
        ]

        sheet.append(headers)

        # Add attendance records
        for record in attendance_records:

            key = (
                record["roll_no"],
                record["subject_code"]
            )

            total = attendance_counts[key]["total"]
            present = attendance_counts[key]["present"]

            percentage = (present / total) * 100 if total else 0

            sheet.append([
                record["roll_no"],
                record["student_name"],
                record["subject_code"],
                record["subject_name"],
                record["attendance_date"],
                record["status"],
                round(percentage, 2)
            ])

        # Format headings
        from openpyxl.styles import Font, PatternFill, Alignment

        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(
                start_color="29263F",
                end_color="29263F",
                fill_type="solid"
            )
            cell.alignment = Alignment(horizontal="center")

        # Adjust column widths
        column_widths = {
            "A": 16,
            "B": 25,
            "C": 18,
            "D": 25,
            "E": 20,
            "F": 15,
            "G": 25
        }

        for column, width in column_widths.items():
            sheet.column_dimensions[column].width = width

        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions

        # Save workbook in memory
        output = BytesIO()
        workbook.save(output)
        output.seek(0)

        return send_file(
            output,
            as_attachment=True,
            download_name="attendance_report.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    except Exception as error:

        print("EXCEL DOWNLOAD ERROR:", error)

        flash("Could not download attendance report.")

        return redirect(url_for("dashboard"))

    finally:
        cursor.close()
        connection.close()

@app.route("/download_attendance_pdf")
def download_attendance_pdf():

    if session.get("role") != "admin":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:

        cursor.execute("""
            SELECT
                st.roll_no,
                st.name AS student_name,
                sub.subject_code,
                sub.subject_name,
                a.attendance_date,
                a.status

            FROM attendance a

            JOIN students st
                ON a.student_id = st.student_id

            JOIN subjects sub
                ON a.subject_id = sub.subject_id

            ORDER BY st.name, sub.subject_name,
                     a.attendance_date
        """)

        records = cursor.fetchall()

        # Calculate attendance percentage
        counts = {}

        for record in records:

            key = (record["roll_no"], record["subject_code"])

            if key not in counts:
                counts[key] = {
                    "total": 0,
                    "present": 0
                }

            counts[key]["total"] += 1

            if record["status"] == "Present":
                counts[key]["present"] += 1

        # Create PDF in memory
        output = BytesIO()

        pdf = SimpleDocTemplate(
            output,
            pagesize=landscape(A4),
            rightMargin=25,
            leftMargin=25,
            topMargin=30,
            bottomMargin=30
        )

        elements = []

        styles = getSampleStyleSheet()

        elements.append(
            Paragraph(
                "STUDENT ATTENDANCE REPORT",
                styles["Title"]
            )
        )

        elements.append(Spacer(1, 15))

        # PDF table headings
        data = [[
            "Roll No.",
            "Student Name",
            "Subject Code",
            "Subject Name",
            "Date",
            "Status",
            "Attendance %"
        ]]

        for record in records:

            key = (record["roll_no"], record["subject_code"])

            total = counts[key]["total"]
            present = counts[key]["present"]

            percentage = (present / total) * 100 if total else 0

            attendance_date = record["attendance_date"]

            if hasattr(attendance_date, "strftime"):
                attendance_date = attendance_date.strftime("%d-%m-%Y")

            data.append([
                str(record["roll_no"]),
                str(record["student_name"]),
                str(record["subject_code"]),
                str(record["subject_name"]),
                str(attendance_date),
                str(record["status"]),
                str(round(percentage, 2)) + "%"
            ])

        # Create PDF table
        table = Table(
            data,
            repeatRows=1,
            colWidths=[65, 110, 75, 110, 75, 65, 90]
        )

        table.setStyle(TableStyle([

            ("BACKGROUND", (0, 0), (-1, 0),
             colors.HexColor("#29263F")),

            ("TEXTCOLOR", (0, 0), (-1, 0),
             colors.white),

            ("FONTNAME", (0, 0), (-1, 0),
             "Helvetica-Bold"),

            ("FONTSIZE", (0, 0), (-1, -1), 8),

            ("ALIGN", (0, 0), (-1, -1), "CENTER"),

            ("GRID", (0, 0), (-1, -1), 0.5,
             colors.grey),

            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.white, colors.HexColor("#F1EFFB")]),

            ("TOPPADDING", (0, 0), (-1, -1), 8),

            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),

        ]))

        elements.append(table)

        pdf.build(elements)

        output.seek(0)

        return send_file(
            output,
            as_attachment=True,
            download_name="attendance_report.pdf",
            mimetype="application/pdf"
        )

    except Exception as error:

        print("PDF DOWNLOAD ERROR:", error)

        flash("Could not download PDF report.")

        return redirect(url_for("dashboard"))

    finally:
        cursor.close()
        connection.close()


@app.route("/student_attendance_report")
def student_attendance_report():

    if "user_id" not in session or session.get("role") != "student":
        return redirect(url_for("home"))

    connection = get_db_connection()

    if connection is None:
        flash("Database connection failed!")
        return redirect(url_for("home"))

    cursor = connection.cursor(dictionary=True)

    try:
        # Get logged-in student's username
        username = session.get("username")

        cursor.execute("""
            SELECT student_id, name
            FROM students
            WHERE username = %s
        """, (username,))

        student = cursor.fetchone()

        if student is None:
            flash("Student record not found!")
            return redirect(url_for("home"))

        student_id = student["student_id"]

        # Calculate subject-wise attendance
        cursor.execute("""
            SELECT
                sub.subject_code,
                sub.subject_name,
                COUNT(a.attendance_id) AS total_classes,
                SUM(
                    CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END
                ) AS attended_classes,
                SUM(
                    CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END
                ) AS absent_classes,
                ROUND(
                    SUM(
                        CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END
                    ) * 100.0 / COUNT(a.attendance_id), 2
                ) AS attendance_percentage
            FROM attendance a
            JOIN subjects sub
                ON a.subject_id = sub.subject_id
            WHERE a.student_id = %s
            GROUP BY sub.subject_id, sub.subject_code, sub.subject_name
            ORDER BY sub.subject_name
        """, (student_id,))

        attendance_list = cursor.fetchall()

        return render_template(
            "student_attendance_report.html",
            attendance_list=attendance_list,
            student_name=student["name"]
        )

    except Exception as error:
        print("STUDENT ATTENDANCE ERROR:", error)
        flash("Unable to load attendance report.")
        return redirect(url_for("home"))

    finally:
        cursor.close()
        connection.close()

if __name__ == "__main__":
    app.run(debug=True)
