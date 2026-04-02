#!/bin/bash
echo ""
echo "✨ Starting Big Beautiful Checklist..."
echo ""

# Check for .env
if [ ! -f .env ]; then
  echo "❌ .env file not found. Please create it from the template."
  exit 1
fi

# Install deps if needed
pip install -r requirements.txt -q --break-system-packages 2>/dev/null || pip install -r requirements.txt -q

# Start server
python3 server.py
