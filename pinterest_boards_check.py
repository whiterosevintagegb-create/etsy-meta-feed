import os
import sys
import urllib.error
import urllib.request
import json

token = os.environ.get("PINTEREST_ACCESS_TOKEN", "").strip()
if not token:
    print("Missing PINTEREST_ACCESS_TOKEN", file=sys.stderr)
    sys.exit(1)

url = "https://api-sandbox.pinterest.com/v5/boards?page_size=50"
req = urllib.request.Request(
    url,
    headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    },
)

try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        for board in data.get("items", []):
            print(f"{board.get('name')} -> {board.get('id')}")
except urllib.error.HTTPError as e:
    print(f"HTTP {e.code}: {e.read().decode('utf-8', errors='replace')}", file=sys.stderr)
    sys.exit(1)
