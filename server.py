"""
Big Beautiful Checklist - Backend Server
Flask + Twilio + Anthropic AI Task Manager
"""

import os
import json
import threading
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from twilio.rest import Client as TwilioClient
from twilio.twiml.messaging_response import MessagingResponse
from apscheduler.schedulers.background import BackgroundScheduler
import anthropic
from dotenv import load_dotenv
import re

load_dotenv()

app = Flask(__name__, static_folder=".")
CORS(app)

# ── Config ──────────────────────────────────────────────────────────────────
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN  = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_PHONE       = os.getenv("TWILIO_PHONE")      # your Twilio number, e.g. +12025551234
MY_PHONE           = os.getenv("MY_PHONE")           # your personal cell, e.g. +19175551234
ANTHROPIC_API_KEY  = os.getenv("ANTHROPIC_API_KEY")
DATA_FILE          = os.getenv("DATA_FILE", "tasks.json")

twilio_client = TwilioClient(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
ai_client     = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
scheduler     = BackgroundScheduler()

# ── Data helpers ─────────────────────────────────────────────────────────────

def load_data():
    if not os.path.exists(DATA_FILE):
        return {"tasks": [], "categories": ["Personal", "Work", "Health", "Errands"]}
    with open(DATA_FILE) as f:
        return json.load(f)

def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)

def next_id(tasks):
    return max((t["id"] for t in tasks), default=0) + 1

# ── SMS helpers ───────────────────────────────────────────────────────────────

def send_sms(to, body):
    """Send an outbound SMS via Twilio."""
    try:
        twilio_client.messages.create(body=body, from_=TWILIO_PHONE, to=to)
    except Exception as e:
        print(f"SMS error: {e}")

def tasks_due_today():
    data = load_data()
    today = datetime.now().date().isoformat()
    due = [t for t in data["tasks"] if not t.get("done") and t.get("due_date", "")[:10] == today]
    return due

def format_task_list(tasks):
    if not tasks:
        return "No tasks found."
    lines = []
    for t in tasks:
        done = "✅" if t.get("done") else "⬜"
        due  = f" (due {t['due_date'][:10]})" if t.get("due_date") else ""
        lines.append(f"{done} [{t['id']}] {t['title']}{due}")
    return "\n".join(lines)

# ── AI SMS handler ────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are a friendly, concise task-management assistant called "BBC" (Big Beautiful Checklist).
You help the user manage their tasks and calendar over SMS.

You have access to the user's tasks via JSON. When the user asks you to:
- ADD a task: reply with JSON action {"action":"add","title":"...","due_date":"YYYY-MM-DD","priority":"low|medium|high","category":"..."}
- COMPLETE a task: reply with JSON action {"action":"done","id":N}
- DELETE a task: reply with JSON action {"action":"delete","id":N}
- LIST tasks: reply with JSON action {"action":"list","filter":"today|all|pending"}
- For anything else: reply conversationally, briefly (SMS-friendly, under 160 chars when possible).

Always wrap JSON actions in <action>...</action> tags. You may add a short human message before or after.
Keep replies SHORT — this is SMS."""

def handle_ai_sms(user_message: str, tasks_context: str) -> str:
    """Send user's SMS to Claude and parse any task actions."""
    try:
        response = ai_client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=512,
            system=SYSTEM_PROMPT,
            messages=[
                {"role": "user", "content": f"Current tasks:\n{tasks_context}\n\nUser message: {user_message}"}
            ]
        )
        reply_text = response.content[0].text

        # Extract and execute any <action>...</action> blocks
        actions = re.findall(r"<action>(.*?)</action>", reply_text, re.DOTALL)
        human_reply = re.sub(r"<action>.*?</action>", "", reply_text, flags=re.DOTALL).strip()

        data = load_data()
        for action_json in actions:
            try:
                action = json.loads(action_json.strip())
                act = action.get("action")

                if act == "add":
                    new_task = {
                        "id": next_id(data["tasks"]),
                        "title": action.get("title", "Untitled"),
                        "due_date": action.get("due_date", ""),
                        "due_time": action.get("due_time", ""),
                        "priority": action.get("priority", "medium"),
                        "category": action.get("category", "Personal"),
                        "done": False,
                        "created": datetime.now().isoformat(),
                        "reminder_sent": False,
                    }
                    data["tasks"].append(new_task)
                    save_data(data)
                    if not human_reply:
                        human_reply = f"✅ Added: {new_task['title']}"

                elif act == "done":
                    tid = action.get("id")
                    for t in data["tasks"]:
                        if t["id"] == tid:
                            t["done"] = True
                            t["completed_at"] = datetime.now().isoformat()
                            break
                    save_data(data)
                    if not human_reply:
                        human_reply = f"✅ Task {tid} marked complete!"

                elif act == "delete":
                    tid = action.get("id")
                    data["tasks"] = [t for t in data["tasks"] if t["id"] != tid]
                    save_data(data)
                    if not human_reply:
                        human_reply = f"🗑 Task {tid} deleted."

                elif act == "list":
                    f = action.get("filter", "pending")
                    today = datetime.now().date().isoformat()
                    if f == "today":
                        shown = [t for t in data["tasks"] if t.get("due_date", "")[:10] == today]
                    elif f == "all":
                        shown = data["tasks"]
                    else:
                        shown = [t for t in data["tasks"] if not t.get("done")]
                    human_reply = format_task_list(shown)

            except json.JSONDecodeError:
                pass

        return human_reply or "Got it! 👍"

    except Exception as e:
        print(f"AI error: {e}")
        return "Sorry, I had trouble processing that. Try again!"

# ── Reminder scheduler ────────────────────────────────────────────────────────

def check_reminders():
    """Runs every minute — sends SMS reminders for tasks due in ~30 minutes."""
    data = load_data()
    now = datetime.now()
    changed = False
    for task in data["tasks"]:
        if task.get("done") or task.get("reminder_sent"):
            continue
        due_str = task.get("due_date", "")
        due_time_str = task.get("due_time", "09:00")
        if not due_str:
            continue
        try:
            due_dt = datetime.fromisoformat(f"{due_str[:10]}T{due_time_str or '09:00'}:00")
            delta = (due_dt - now).total_seconds() / 60
            if 0 <= delta <= 35:
                msg = f"⏰ Reminder: '{task['title']}' is due in ~{int(delta)} min!"
                send_sms(MY_PHONE, msg)
                task["reminder_sent"] = True
                changed = True
        except Exception:
            continue
    if changed:
        save_data(data)

def send_morning_briefing():
    """Send a morning summary of today's tasks."""
    due = tasks_due_today()
    if not due:
        msg = "☀️ Good morning! You have no tasks due today. Enjoy your day!"
    else:
        task_lines = format_task_list(due)
        msg = f"☀️ Good morning! Here's your day:\n{task_lines}"
    # Truncate if too long for SMS
    if len(msg) > 1600:
        msg = msg[:1597] + "..."
    send_sms(MY_PHONE, msg)

# ── REST API ──────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(".", "index.html")

@app.route("/api/tasks", methods=["GET"])
def get_tasks():
    data = load_data()
    return jsonify(data)

@app.route("/api/tasks", methods=["POST"])
def create_task():
    data = load_data()
    body = request.json
    task = {
        "id": next_id(data["tasks"]),
        "title": body.get("title", "Untitled"),
        "description": body.get("description", ""),
        "due_date": body.get("due_date", ""),
        "due_time": body.get("due_time", ""),
        "priority": body.get("priority", "medium"),
        "category": body.get("category", "Personal"),
        "done": False,
        "created": datetime.now().isoformat(),
        "reminder_sent": False,
    }
    data["tasks"].append(task)
    save_data(data)
    return jsonify(task), 201

@app.route("/api/tasks/<int:task_id>", methods=["PUT"])
def update_task(task_id):
    data = load_data()
    for task in data["tasks"]:
        if task["id"] == task_id:
            task.update(request.json)
            task["id"] = task_id  # ensure id isn't overwritten
            save_data(data)
            return jsonify(task)
    return jsonify({"error": "Not found"}), 404

@app.route("/api/tasks/<int:task_id>", methods=["DELETE"])
def delete_task(task_id):
    data = load_data()
    data["tasks"] = [t for t in data["tasks"] if t["id"] != task_id]
    save_data(data)
    return jsonify({"ok": True})

@app.route("/api/categories", methods=["GET"])
def get_categories():
    data = load_data()
    return jsonify(data.get("categories", []))

@app.route("/api/categories", methods=["POST"])
def add_category():
    data = load_data()
    cat = request.json.get("name", "").strip()
    if cat and cat not in data["categories"]:
        data["categories"].append(cat)
        save_data(data)
    return jsonify(data["categories"])

# ── Twilio SMS webhook ────────────────────────────────────────────────────────

@app.route("/sms", methods=["POST"])
def sms_webhook():
    incoming_msg = request.form.get("Body", "").strip()
    from_number  = request.form.get("From", "")
    resp         = MessagingResponse()

    # Only respond to your own number
    if MY_PHONE and from_number != MY_PHONE:
        resp.message("Unauthorized.")
        return str(resp)

    data = load_data()
    tasks_ctx = format_task_list(data["tasks"][:20])  # send up to 20 tasks as context
    reply = handle_ai_sms(incoming_msg, tasks_ctx)

    resp.message(reply)
    return str(resp)

# ── Main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Start reminder scheduler
    scheduler.add_job(check_reminders, "interval", minutes=1)
    scheduler.add_job(send_morning_briefing, "cron", hour=8, minute=0)
    scheduler.start()

    print("\n🚀 Big Beautiful Checklist server running!")
    print("   Web app: http://localhost:5000")
    print("   SMS webhook: POST /sms\n")

    port = int(os.environ.get('PORT', 5000))
app.run(debug=False, host='0.0.0.0', port=port)
