const uid = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
  : "s" + Date.now() + Math.random().toString(16).slice(2);
let sid = null;
try { sid = localStorage.getItem("sid"); if (!sid) { sid = uid(); localStorage.setItem("sid", sid); } }
catch (e) { sid = uid(); }

const log = document.getElementById("log");
const chatForm = document.getElementById("chat-form");
const input = document.getElementById("msg");

function bubble(text, cls) {
  const d = document.createElement("div");
  d.className = "msg " + cls;
  d.textContent = text;            // textContent (not innerHTML) => no XSS from model/user text
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
  return d;
}
bubble("Hi! Ask me about the internship program, skills needed or how selection works.", "bot");

chatForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  bubble(text, "user");
  input.value = "";
  const wait = bubble("Thinking...", "note");
  try {
    const r = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sid, message: text }) });
    const data = await r.json();
    wait.remove();
    bubble(r.ok ? data.reply : (data.error || "Something went wrong."), "bot");
    if (r.ok && data.suggest_form) {
      bubble("Want the team to follow up? Fill in the form on the right.", "note");
      document.querySelector("#lead-form input[name=name]").focus();
    }
  } catch (err) {
    wait.remove();
    bubble("Could not reach the server. Check your connection and try again.", "bot");
  }
});

const leadForm = document.getElementById("lead-form");
const status = document.getElementById("lead-status");
leadForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = leadForm.querySelector("button");
  btn.disabled = true; status.className = ""; status.textContent = "Sending...";
  try {
    const r = await fetch("/api/lead", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(leadForm))) });
    const data = await r.json();
    if (r.ok) { status.className = "ok-text"; status.textContent = "Thanks! We saved your details and will email you shortly."; leadForm.reset(); }
    else { status.className = "err"; status.textContent = data.error || "Could not save your details."; }
  } catch (err) { status.className = "err"; status.textContent = "Network error. Please try again."; }
  btn.disabled = false;
});
