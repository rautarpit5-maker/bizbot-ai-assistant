import os, sys, tempfile, time
os.environ.update(DB_PATH=os.path.join(tempfile.mkdtemp(), "t.db"), ADMIN_PASSWORD="pw",
                  GEMINI_API_KEY="", SMTP_USER="", SMTP_PASSWORD="")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as m
c = m.app.test_client()


def test_chat_fallback_uses_knowledge_base():
    r = c.post("/api/chat", json={"session_id": "s1", "message": "What skills are needed for the internship?"})
    assert r.status_code == 200 and "Python" in r.json["reply"]


def test_chat_empty_rejected():
    assert c.post("/api/chat", json={"message": " "}).status_code == 400


def test_lead_validation():
    assert c.post("/api/lead", json={"name": "A", "email": "bad"}).status_code == 400


def test_lead_workflow_and_admin_view():
    assert c.post("/api/lead", json={"name": "Asha", "email": "a@b.com", "interest": "AI"}).status_code == 201
    time.sleep(1)
    steps = [r["step"] for r in m.query("SELECT step FROM automation_logs")]
    assert {"lead_saved", "email_generated", "email_to_lead", "admin_notified"} <= set(steps)
    assert c.get("/admin").status_code == 302                      # protected
    c.post("/admin/login", data={"password": "pw"})
    page = c.get("/admin")
    assert page.status_code == 200 and b"Asha" in page.data
    assert b"a@b.com" in c.get("/admin/export.csv").data
