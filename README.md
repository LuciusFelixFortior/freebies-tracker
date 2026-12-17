# Daily Freebies Tracker

Keep track of freebies, free trials and deals so nothing expires unnoticed.
Zero-cost, no-card offers first — and it dedupes for you.

## Usage

```bash
# Add an offer
python3 main.py add "Epic free game" 2026-12-25 "https://store.epicgames.com"

# List everything, sorted by expiry
python3 main.py list

# Show only offers expiring in the next 3 days
python3 main.py soon --days 3
```

Data is stored in a plain `freebies.csv` next to the script.
