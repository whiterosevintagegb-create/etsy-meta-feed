import requests

# 1. Fill these three values in (no extra spaces)
KEYSTRING = "PASTE_YOUR_KEYSTRING_HERE"              # Part BEFORE ':' in ETSY_API_KEY
SHARED_SECRET = "PASTE_YOUR_SHARED_SECRET_HERE"      # Part AFTER ':' in ETSY_API_KEY
REFRESH_TOKEN = "PASTE_YOUR_REFRESH_TOKEN_HERE"      # The one starting with <user_id>.
SHOP_ID = "64733916"

# 2. Refresh the token and inspect the returned scopes
print("1) Refreshing OAuth token...")
token_resp = requests.post(
    "https://api.etsy.com/v3/public/oauth/token",
    data={
        "grant_type": "refresh_token",
        "client_id": KEYSTRING,
        "refresh_token": REFRESH_TOKEN,
    },
    timeout=30,
)
print(f"Token HTTP status: {token_resp.status_code}")
if token_resp.status_code != 200:
    print("Token error response:", token_resp.text)
    raise SystemExit(1)

token_data = token_resp.json()
access_token = token_data.get("access_token", "")
granted_scopes = token_data.get("scope", "")
new_refresh_token = token_data.get("refresh_token", "")

user_id_prefix = access_token.split(".", 1)[0] if "." in access_token else "unknown"
print(f"Token user_id prefix: {user_id_prefix}")
print(f"Granted scopes:       {granted_scopes!r}")

if new_refresh_token and new_refresh_token != REFRESH_TOKEN:
    print("\nNOTE: Etsy rotated your refresh_token! Save this new one into GitHub Secret ETSY_REFRESH_TOKEN:")
    print(new_refresh_token)

# 3. Build headers (Etsy v3 requires keystring:shared_secret + Bearer access_token)
headers = {
    "x-api-key": f"{KEYSTRING}:{SHARED_SECRET}",
    "Authorization": f"Bearer {access_token}",
}

# 4. Test /users/me (proves the Bearer token is accepted at all)
print("\n2) Checking /users/me...")
me_resp = requests.get("https://api.etsy.com/v3/application/users/me", headers=headers, timeout=30)
print(f"/users/me status: {me_resp.status_code} | {me_resp.text[:200]}")

# 5. Test draft listings (strictly requires listings_r scope for this shop)
print("\n3) Checking draft listings (strictly requires listings_r)...")
draft_resp = requests.get(
    f"https://api.etsy.com/v3/application/shops/{SHOP_ID}/listings?state=draft&limit=1",
    headers=headers,
    timeout=30,
)
print(f"Draft check status: {draft_resp.status_code} | {draft_resp.text[:200]}")

# 6. Test active listings at offset=100 (the exact call failing in GitHub Actions)
print("\n4) Checking active listings at offset=100...")
page2_resp = requests.get(
    f"https://api.etsy.com/v3/application/shops/{SHOP_ID}/listings/active?limit=100&offset=100&includes=images",
    headers=headers,
    timeout=30,
)
print(f"offset=100 status: {page2_resp.status_code} | {page2_resp.text[:200]}")
