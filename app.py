"""BizBot - AI-powered business automation assistant (Flask + SQLite + Gemini)."""
import csv, hmac, io, json, logging, os, re, smtplib, sqlite3, threading
from contextlib import closing
from datetime import datetime, timezone
from email.message import EmailMessage
from functools import wraps

import requests
from dotenv import load_dotenv
from flask import (Flask, Response, jsonify, redirect, render_template,
                   request, session, url_for)

load_dotenv()
BASE = os.path.dirname(os.path.abspath(__file__))

# ---------- configuration (all secrets come from environment variables) ----------
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE, "data", "bizbot.db"))
COMPANY = os.environ.get("COMPANY_NAME", "Codenixia")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", SMTP_USER)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bizbot")
if ADMIN_PASSWORD == "admin123":
    log.warning("Using default ADMIN_PASSWORD - set one in the environment!")

# ---------- database layer (SQLite; one short-lived connection per call = thread safe) ----------
SCHEMA = """
CREATE TABLE IF NOT EXISTS leads(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL,
  phone TEXT, interest TEXT, message TEXT, status TEXT DEFAULT 'new', created_at TEXT);
CREATE TABLE IF NOT EXISTS chats(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS automation_logs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER, step TEXT, status TEXT,
  detail TEXT, created_at TEXT);
"""


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def query(sql, args=(), one=False):
    with closing(connect()) as c:
        rows = c.execute(sql, args).fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    with closing(connect()) as c:
        cur = c.execute(sql, args)  # "?" placeholders => no SQL injection
        c.commit()
        return cur.lastrowid


def init_db():
    with closing(connect()) as c:
        c.executescript(SCHEMA)
        c.commit()


init_db()

# ---------- knowledge base + retrieval (the "R" in RAG) ----------
with open(os.path.join(BASE, "knowledge_base.json"), encoding="utf-8") as f:
    KB = json.load(f)
STOP = set("a an the is are of to in for and or on do does i you me my can what how about tell it be with".split())
TOKEN = re.compile(r"[a-z0-9]+")


def retrieve(text, k=3):
    """Keyword-overlap scoring: pick the k KB entries sharing most words with the query."""
    words = set(TOKEN.findall(text.lower())) - STOP
    scored = []
    for item in KB:
        blob = f"{item['title']} {item['content']} {' '.join(item.get('keywords', []))}"
        score = len(words & set(TOKEN.findall(blob.lower())))
        if score:
            scored.append((score, item))
    scored.sort(key=lambda s: -s[0])
    return [item for _, item in scored[:k]]


# ---------- LLM integration (Gemini REST API) ----------
def call_gemini(system, history, user_msg, max_tokens=400):
    """Returns text, or None on any failure (caller falls back gracefully)."""
    if not GEMINI_API_KEY:
        return None
    contents = [{"role": "user" if h["role"] == "user" else "model",
                 "parts": [{"text": h["content"]}]} for h in history]
    contents.append({"role": "user", "parts": [{"text": user_msg}]})
    body = {"system_instruction": {"parts": [{"text": system}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": max_tokens}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    try:
        r = requests.post(url, json=body, timeout=30,
                          headers={"x-goog-api-key": GEMINI_API_KEY})
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception as exc:  # network, quota, bad key, empty/blocked answer ...
        log.error("Gemini call failed: %s", exc)
        return None


def system_prompt(docs):
    context = "\n\n".join(f"[{d['title']}]\n{d['content']}" for d in docs) or "(no matching information)"
    return (f"You are BizBot, the friendly assistant of {COMPANY}. Answer ONLY from the CONTEXT below. "
            "If the answer is not in the context, say you don't have that information and invite the "
            "user to fill the contact form. Never invent fees, dates or promises. "
            f"Keep answers under 80 words.\n\nCONTEXT:\n{context}")


def fallback_reply(docs):
    if docs:
        return "Here is what I found: " + docs[0]["content"]
    return "I don't have that information yet. Please leave your details in the form and our team will reply."


INTENT = re.compile(r"\b(enrol|enroll|apply|join|fee|fees|price|cost|register|admission|interested|demo|contact)\b", re.I)


# ---------- API: chatbot ----------
@app.post("/api/chat")
def chat():
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or "").strip()[:500]
    sid = str(data.get("session_id") or "anon")[:64]
    if not msg:
        return jsonify(error="Message is empty"), 400
    rows = query("SELECT role, content FROM chats WHERE session_id=? ORDER BY id DESC LIMIT 6", (sid,))
    history = [dict(r) for r in reversed(rows)]  # short-term memory: last 6 turns
    last_user = next((h["content"] for h in reversed(history) if h["role"] == "user"), "")
    docs = retrieve(f"{msg} {last_user}")  # include previous question so "and the fees?" still works
    reply = call_gemini(system_prompt(docs), history, msg) or fallback_reply(docs)
    for role, text in (("user", msg), ("assistant", reply)):
        execute("INSERT INTO chats(session_id, role, content, created_at) VALUES(?,?,?,?)",
                (sid, role, text, now()))
    return jsonify(reply=reply, suggest_form=bool(INTENT.search(msg)))


# ---------- API: lead capture ----------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[0-9+\-\s]{7,15}$")


@app.post("/api/lead")
def lead():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()[:100]
    email = (d.get("email") or "").strip()[:150]
    phone = (d.get("phone") or "").strip()[:20]
    interest = (d.get("interest") or "General enquiry").strip()[:100]
    message = (d.get("message") or "").strip()[:1000]
    if not name:
        return jsonify(error="Name is required"), 400
    if not EMAIL_RE.match(email):
        return jsonify(error="Enter a valid email address"), 400
    if phone and not PHONE_RE.match(phone):
        return jsonify(error="Enter a valid phone number or leave it empty"), 400
    lead_id = execute("INSERT INTO leads(name,email,phone,interest,message,created_at) VALUES(?,?,?,?,?,?)",
                      (name, email, phone, interest, message, now()))
    # Automation runs in the background so the visitor gets an instant response.
    threading.Thread(target=run_lead_workflow, args=(lead_id,), daemon=True).start()
    return jsonify(ok=True, id=lead_id), 201


# ---------- automation workflow: lead -> AI email -> send -> notify admin -> log ----------
def log_step(lead_id, step, status, detail=""):
    execute("INSERT INTO automation_logs(lead_id, step, status, detail, created_at) VALUES(?,?,?,?,?)",
            (lead_id, step, status, detail, now()))


def send_email(to, subject, body):
    if not (SMTP_USER and SMTP_PASSWORD and to):
        return False, "SMTP not configured - email not sent"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = SMTP_USER, to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as s:
            s.starttls()
            s.login(SMTP_USER, SMTP_PASSWORD)
            s.send_message(msg)
        return True, f"Sent to {to}"
    except Exception as exc:
        return False, f"SMTP error: {exc}"


def generate_welcome_email(lead):
    docs = retrieve(f"{lead['interest']} {lead['message'] or ''}")
    context = "\n".join(d["content"] for d in docs)
    prompt = (f"Write a short, warm email (max 90 words, no subject line) to {lead['name']} who "
              f"enquired about '{lead['interest']}' at {COMPANY}. Their message: '{lead['message'] or 'none'}'. "
              f"Use only this information:\n{context}\nSign off as 'Team {COMPANY}'.")
    text = call_gemini("You write concise, professional business emails.", [], prompt, 300)
    source = "gemini" if text else "template"
    if not text:
        text = (f"Hi {lead['name']},\n\nThanks for your interest in {lead['interest']} at {COMPANY}. "
                f"We have received your details and our team will contact you shortly.\n\nTeam {COMPANY}")
    return f"Thanks for contacting {COMPANY}", text, source


def run_lead_workflow(lead_id):
    try:
        lead = query("SELECT * FROM leads WHERE id=?", (lead_id,), one=True)
        log_step(lead_id, "lead_saved", "ok", "Lead stored in SQLite")
        subject, body, source = generate_welcome_email(lead)
        log_step(lead_id, "email_generated", "ok", f"[{source}] {subject}\n\n{body}")
        ok, detail = send_email(lead["email"], subject, body)
        log_step(lead_id, "email_to_lead", "ok" if ok else "failed", detail)
        note = (f"New lead #{lead_id}\nName: {lead['name']}\nEmail: {lead['email']}\n"
                f"Phone: {lead['phone']}\nInterest: {lead['interest']}\nMessage: {lead['message']}")
        ok2, detail2 = send_email(ADMIN_EMAIL, f"New lead: {lead['name']}", note)
        log_step(lead_id, "admin_notified", "ok" if ok2 else "failed", detail2)
        execute("UPDATE leads SET status=? WHERE id=?", ("contacted" if ok else "new", lead_id))
    except Exception as exc:  # a failing workflow must never crash the server
        log.exception("workflow failed")
        log_step(lead_id, "workflow_error", "failed", str(exc))


# ---------- pages + admin dashboard ----------
def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **k):
        if not session.get("admin"):
            return redirect(url_for("login"))
        return fn(*a, **k)
    return wrapper


@app.get("/")
def index():
    return render_template("index.html", company=COMPANY)


@app.get("/health")
def health():
    return jsonify(status="ok", llm_configured=bool(GEMINI_API_KEY), smtp_configured=bool(SMTP_USER))


@app.route("/admin/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        given = request.form.get("password", "").encode()
        if hmac.compare_digest(given, ADMIN_PASSWORD.encode()):  # constant-time compare
            session["admin"] = True
            return redirect(url_for("admin"))
        error = "Wrong password"
    return render_template("login.html", error=error, company=COMPANY)


@app.get("/admin/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/admin")
@login_required
def admin():
    one = lambda sql: query(sql, one=True)[0]
    stats = {
        "Leads": one("SELECT COUNT(*) FROM leads"),
        "Leads today": one("SELECT COUNT(*) FROM leads WHERE date(created_at)=date('now')"),
        "Chat sessions": one("SELECT COUNT(DISTINCT session_id) FROM chats"),
        "Emails sent": one("SELECT COUNT(*) FROM automation_logs WHERE step='email_to_lead' AND status='ok'"),
    }
    return render_template(
        "admin.html", company=COMPANY, stats=stats,
        leads=query("SELECT * FROM leads ORDER BY id DESC LIMIT 100"),
        logs=query("SELECT * FROM automation_logs ORDER BY id DESC LIMIT 60"),
        chats=query("SELECT * FROM chats ORDER BY id DESC LIMIT 40"))


def csv_safe(v):
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in "=+-@" else v  # blocks spreadsheet formula injection


@app.get("/admin/export.csv")
@login_required
def export_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "name", "email", "phone", "interest", "message", "status", "created_at (UTC)"])
    for r in query("SELECT * FROM leads ORDER BY id"):
        w.writerow([csv_safe(x) for x in r])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=leads.csv"})


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
