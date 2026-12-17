import os
import requests

ETSY_TOKEN_URL = "https://api.etsy.com/v3/public/oauth/token"
ETSY_API_BASE = "https://api.etsy.com/v3/application"


def refresh_etsy_access_token(api_key: str, refresh_token: str) -> tuple[str, str | None]:
    """Exchange ETSY_REFRESH_TOKEN for a fresh 1-hour OAuth access_token."""
    if ":" not in api_key:
        raise ValueError("ETSY_API_KEY must be in 'keystring:shared_secret' format.")
    keystring = api_key.split(":", 1)[0].strip()

    resp = requests.post(
        ETSY_TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "client_id": keystring,
            "refresh_token": refresh_token.strip(),
        },
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()

    access_token = payload.get("access_token")
    if not access_token:
        raise RuntimeError("Etsy token refresh succeeded without returning an access_token.")

    new_refresh_token = payload.get("refresh_token")
    return access_token, new_refresh_token


def resolve_shop_id(headers: dict[str, str], access_token: str, shop_id: str | None = None, shop_name: str | None = None) -> str:
    """Resolve numeric shop_id either from config/env or from the authenticated user's shop."""
    if shop_id:
        return str(shop_id).strip()

    # The numeric prefix before the first dot in Etsy's OAuth token is the user_id.
    user_id = access_token.split(".", 1)[0].strip()
    if user_id.isdigit():
        shop_resp = requests.get(
            f"{ETSY_API_BASE}/users/{user_id}/shops",
            headers=headers,
            timeout=30,
        )
        shop_resp.raise_for_status()
        shop_data = shop_resp.json()
        # Etsy returns shop details directly or under results depending on endpoint shape
        if "shop_id" in shop_data:
            return str(shop_data["shop_id"])
        results = shop_data.get("results") or []
        if results and "shop_id" in results[0]:
            return str(results[0]["shop_id"])

    if shop_name:
        search_resp = requests.get(
            f"{ETSY_API_BASE}/shops",
            headers=headers,
            params={"shop_name": shop_name},
            timeout=30,
        )
        search_resp.raise_for_status()
        results = search_resp.json().get("results") or []
        if results and "shop_id" in results[0]:
            return str(results[0]["shop_id"])

    raise RuntimeError("Could not resolve Etsy shop_id.")


def fetch_all_active_listings(headers: dict[str, str], shop_id: str, includes: str = "images") -> list[dict]:
    """Fetch every active listing for a shop by paginating 100 items at a time."""
    all_listings: list[dict] = []
    limit = 100
    offset = 0

    while True:
        params = {
            "limit": limit,
            "offset": offset,
        }
        if includes:
            params["includes"] = includes

        resp = requests.get(
            f"{ETSY_API_BASE}/shops/{shop_id}/listings/active",
            headers=headers,
            params=params,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        batch = data.get("results") or []
        if not batch:
            break

        all_listings.extend(batch)
        total_count = data.get("count")

        offset += len(batch)
        if len(batch) < limit:
            break
        if total_count is not None and offset >= int(total_count):
            break

    return all_listings


def fetch_etsy_listings_oauth(shop_id: str | None = None, shop_name: str | None = None, includes: str = "images") -> list[dict]:
    api_key = os.environ.get("ETSY_API_KEY", "").strip()
    refresh_token = os.environ.get("ETSY_REFRESH_TOKEN", "").strip()

    if not api_key or not refresh_token:
        raise RuntimeError("Missing ETSY_API_KEY or ETSY_REFRESH_TOKEN environment variable.")

    access_token, rotated_refresh = refresh_etsy_access_token(api_key, refresh_token)
    if rotated_refresh and rotated_refresh != refresh_token:
        print("Note: Etsy returned a rotated refresh_token; keep an eye on future runs if auth fails.")

    headers = {
        "x-api-key": api_key,
        "Authorization": f"Bearer {access_token}",
    }

    resolved_shop_id = resolve_shop_id(headers, access_token, shop_id=shop_id, shop_name=shop_name)
    listings = fetch_all_active_listings(headers, resolved_shop_id, includes=includes)
    print(f"Fetched {len(listings)} active listings from Etsy shop {resolved_shop_id}.")
    return listings
