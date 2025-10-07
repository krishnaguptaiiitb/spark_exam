import json
import os
import random
from io import BytesIO
from flask import Flask, render_template, request, redirect, url_for, send_file, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.utils import secure_filename
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from dotenv import load_dotenv

load_dotenv()

# -----------------------------------
# CONFIGURATION
# -----------------------------------
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "supersecretkey")

UPLOAD_FOLDER = "static/uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

db_url = os.getenv("DATABASE_URL")
if db_url:
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)
    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
else:
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///exam.db"

app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)

# -----------------------------------
# DATABASE MODELS
# -----------------------------------
class Question(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.Text, nullable=False)  # ✅ changed here
    qtype = db.Column(db.String(20), nullable=False, default="mcq")
    option_a = db.Column(db.String(200))
    option_b = db.Column(db.String(200))
    option_c = db.Column(db.String(200))
    option_d = db.Column(db.String(200))
    correct = db.Column(db.String(200), nullable=False)
    marks = db.Column(db.Integer, nullable=False, default=1)
    image = db.Column(db.String(300), nullable=True)


class Submission(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student = db.Column(db.String(100), nullable=False)
    answers = db.Column(db.Text, nullable=False)
    score = db.Column(db.Integer, nullable=False)
    auto_submitted = db.Column(db.Boolean, default=False)

class ExamSetting(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), unique=True)
    value = db.Column(db.String(100))

# -----------------------------------
# ROUTES
# -----------------------------------
@app.route("/")
def home():
    return render_template("home.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        student_name = request.form.get("student")
        if student_name:
            return redirect(url_for("exam", student=student_name))
    return render_template("login.html")

@app.route("/exam/<student>", methods=["GET", "POST"])
def exam(student):
    existing = Submission.query.filter_by(student=student).first()
    if existing:
        return f"<h3>{student}, you have already submitted the exam.</h3>"

    questions = Question.query.order_by(Question.id).all()
    random.shuffle(questions)
    duration_setting = ExamSetting.query.filter_by(key="duration").first()
    exam_duration = int(duration_setting.value) if duration_setting else 25

    if request.method == "POST":
        answers_dict = request.form.to_dict()
        warning_submit = answers_dict.pop("warning_submit", None)
        score = 0
        total_marks = sum(q.marks for q in questions)
        breakdown = []

        for q in questions:
            chosen = answers_dict.get(f"q{q.id}")
            if q.qtype == "mcq":
                marks_awarded = q.marks if chosen == q.correct else 0
            else:
                marks_awarded = q.marks if chosen and chosen.strip().lower() == q.correct.strip().lower() else 0
            score += marks_awarded
            breakdown.append({
                "question_id": q.id,
                "chosen": chosen,
                "correct": q.correct,
                "marks_awarded": marks_awarded,
                "marks_total": q.marks
            })

        submission = Submission(
            student=student,
            answers=json.dumps(answers_dict),
            score=score,
            auto_submitted=bool(warning_submit)
        )
        db.session.add(submission)
        db.session.commit()

        return render_template("submitted.html", student=student)

    return render_template("exam.html", questions=questions, student=student, exam_duration=exam_duration)

# ---------------------- ADMIN PANEL ----------------------
@app.route("/admin", methods=["GET", "POST"])
def admin():
    duration_setting = ExamSetting.query.filter_by(key="duration").first()
    exam_duration = int(duration_setting.value) if duration_setting else 25

    if request.method == "POST" and "username" in request.form:
        username = request.form.get("username")
        password = request.form.get("password")
        if username != ADMIN_USERNAME or password != ADMIN_PASSWORD:
            return render_template("admin_login.html", error="Invalid credentials")
        questions = Question.query.order_by(Question.id).all()
        submissions = Submission.query.order_by(Submission.id).all()
        return render_template("admin.html", questions=questions, submissions=submissions, exam_duration=exam_duration)

    if request.method == "POST" and "exam_duration" in request.form:
        duration = int(request.form.get("exam_duration", 25))
        if not duration_setting:
            duration_setting = ExamSetting(key="duration", value=str(duration))
            db.session.add(duration_setting)
        else:
            duration_setting.value = str(duration)
        db.session.commit()
        return redirect(url_for("admin"))

    if request.method == "POST" and "question" in request.form:
        q_text = request.form.get("question")
        q_type = request.form.get("qtype")
        option_a = request.form.get("option_a") if q_type == "mcq" else None
        option_b = request.form.get("option_b") if q_type == "mcq" else None
        option_c = request.form.get("option_c") if q_type == "mcq" else None
        option_d = request.form.get("option_d") if q_type == "mcq" else None
        correct = request.form.get("correct")
        marks = int(request.form.get("marks", 1))
        image_file = request.files.get("image")

        image_filename = None
        if image_file and image_file.filename != "":
            filename = secure_filename(image_file.filename)
            image_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            image_file.save(image_path)
            image_filename = filename

        question = Question(
            text=q_text, qtype=q_type,
            option_a=option_a, option_b=option_b,
            option_c=option_c, option_d=option_d,
            correct=correct, marks=marks, image=image_filename
        )
        db.session.add(question)
        db.session.commit()
        return redirect(url_for("admin"))

    return render_template("admin_login.html")

# DELETE A SINGLE QUESTION
@app.route("/delete_question/<int:id>", methods=["POST"])
def delete_question(id):
    q = Question.query.get(id)
    if q:
        db.session.delete(q)
        db.session.commit()
    return redirect(url_for("admin"))

# DELETE A SINGLE SUBMISSION
@app.route("/delete_submission/<int:id>", methods=["POST"])
def delete_submission(id):
    s = Submission.query.get(id)
    if s:
        db.session.delete(s)
        db.session.commit()
    return redirect(url_for("admin"))

# RESET WHOLE EXAM (and numbering)
@app.route("/reset_exam", methods=["POST"])
def reset_exam():
    username = request.form.get("username")
    password = request.form.get("password")
    if username != ADMIN_USERNAME or password != ADMIN_PASSWORD:
        return "❌ Invalid credentials"

    Submission.query.delete()
    Question.query.delete()
    db.session.commit()

    # Reset auto-increment sequence (PostgreSQL safe)
    try:
        db.session.execute(db.text("ALTER SEQUENCE question_id_seq RESTART WITH 1"))
        db.session.execute(db.text("ALTER SEQUENCE submission_id_seq RESTART WITH 1"))
        db.session.commit()
    except Exception as e:
        print("Sequence reset skipped (not PostgreSQL)", e)

    return "✅ All questions and submissions deleted successfully."

# ---------------------- EXPORT TO PDF ----------------------
@app.route("/export_questions_pdf")
def export_questions_pdf():
    buffer = BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    y = height - 50

    questions = Question.query.order_by(Question.id).all()
    for q in questions:
        p.drawString(50, y, f"Q{q.id}: {q.text} ({q.marks} marks)")
        y -= 15
        if q.option_a: p.drawString(70, y, f"A: {q.option_a}"); y -= 12
        if q.option_b: p.drawString(70, y, f"B: {q.option_b}"); y -= 12
        if q.option_c: p.drawString(70, y, f"C: {q.option_c}"); y -= 12
        if q.option_d: p.drawString(70, y, f"D: {q.option_d}"); y -= 12
        p.drawString(70, y, f"Correct: {q.correct}")
        y -= 25
        if y < 100:
            p.showPage()
            y = height - 50

    p.save()
    buffer.seek(0)
    return send_file(buffer, as_attachment=True, download_name="questions.pdf", mimetype="application/pdf")

@app.route("/export_submissions_pdf")
def export_submissions_pdf():
    buffer = BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    y = height - 50

    submissions = Submission.query.all()
    for sub in submissions:
        p.drawString(50, y, f"Student: {sub.student}, Score: {sub.score}")
        y -= 15
        answers = json.loads(sub.answers)
        for qid, chosen in answers.items():
            q = Question.query.get(int(qid.replace("q", ""))) if qid.startswith("q") else None
            if q:
                correct = q.correct
                awarded = q.marks if (chosen and chosen.strip().lower() == correct.strip().lower()) else 0
                p.drawString(70, y, f"Q{q.id}: chosen={chosen or 'Not Answered'}, correct={correct}, marks={awarded}/{q.marks}")
                y -= 12
                if y < 100:
                    p.showPage()
                    y = height - 50
        y -= 20
        if y < 100:
            p.showPage()
            y = height - 50

    p.save()
    buffer.seek(0)
    return send_file(buffer, as_attachment=True, download_name="submissions.pdf", mimetype="application/pdf")


# ---------------------- SUBMISSION LOGIN + VIEW ----------------------

@app.route("/submission_login", methods=["GET", "POST"])
def submission_login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            # ✅ store session (like admin)
            session["submission_admin"] = True
            return redirect(url_for("submissions_page"))
        else:
            return render_template("submission_login.html", error="Invalid credentials!")
    return render_template("submission_login.html")


@app.route("/submissions", methods=["GET"])
def submissions_page():
    # ✅ Require login every time (same as admin)
    if "submission_admin" not in session:
        return redirect(url_for("submission_login"))

    submissions = Submission.query.all()
    for sub in submissions:
        answers = json.loads(sub.answers)
        breakdown = []
        for qid, chosen in answers.items():
            q = Question.query.get(int(qid.replace("q", ""))) if qid.startswith("q") else None
            if q:
                correct = q.correct
                marks_awarded = q.marks if (chosen and chosen.strip().lower() == correct.strip().lower()) else 0
                breakdown.append({
                    "question_id": q.id,
                    "chosen": chosen,
                    "correct": correct,
                    "marks_awarded": marks_awarded,
                    "marks_total": q.marks
                })
        sub.breakdown = breakdown

    # ✅ After rendering, clear login (so next visit asks again)
    response = render_template("submissions.html", submissions=submissions)
    session.pop("submission_admin", None)
    return response


@app.route("/submission_logout")
def submission_logout():
    session.pop("submission_admin", None)
    return redirect(url_for("submission_login"))

@app.route("/ping_db")
def ping_db():
    try:
        db.session.execute(db.text("SELECT 1"))
        db.session.commit()
        return "✅ DB awake", 200
    except Exception as e:
        return f"❌ DB error: {e}", 500





# -----------------------------------
# MAIN ENTRY
# -----------------------------------
if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        print("✅ Database tables created or already exist.")
    app.run(host="0.0.0.0", port=5000, debug=True)
