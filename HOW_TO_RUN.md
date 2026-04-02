# How to Run Big Beautiful Checklist

## Step 1 — Fill in your .env file
Open `.env` and fill in:
- `TWILIO_AUTH_TOKEN` — from console.twilio.com (rotate it first if you shared it!)
- `TWILIO_PHONE` — your Twilio number (e.g. +18555284316)
- `MY_PHONE` — your personal cell (e.g. +17086968771)
- `ANTHROPIC_API_KEY` — from console.anthropic.com

## Step 2 — Install Python dependencies
```
pip install -r requirements.txt
```

## Step 3 — Start the server
```
python3 server.py
```
Open your browser to: **http://localhost:5000**

## Step 4 — Connect Twilio (for SMS)
You need to expose your local server to the internet so Twilio can reach it.

### Install ngrok (free)
Download from https://ngrok.com/download, then run:
```
ngrok http 5000
```
It will give you a URL like: `https://abc123.ngrok.io`

### Set Twilio webhook
1. Go to console.twilio.com → Phone Numbers → your number
2. Under "Messaging", set the webhook URL to:
   `https://abc123.ngrok.io/sms`
3. Method: HTTP POST
4. Save

Now text your Twilio number and it will respond!

## SMS Commands
- `What's due today?` — get today's tasks
- `Add: dentist appointment tomorrow 3pm` — add a task
- `Done: 5` — complete task #5
- `Delete: 3` — delete task #3
- `List all` — see all pending tasks
- Anything else → AI assistant responds

## Morning Briefings
Every day at 8 AM, you'll receive a text with all tasks due that day.

## Reminders
You'll get a text 30 minutes before any task with a set due time.
