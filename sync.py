import csv
import os
import requests

ETSY_TOKEN_URL = "https://api.etsy.com/v3/public/oauth/token"
ETSY_API_BASE = "https://api.etsy.com/v3/application"
CSV_PATH = "meta_catalog.csv"


def extract_keystring(api_key: str) -> str:
    """Return the keystring portion before ':'."""
    cleaned = api_key.strip()
    if ":" not in cleaned:
        raise ValueError("ETSY_API_KEY must be in 'keystring:shared_secret' format.")
    keystring = cleaned.split(":", 1)[0].strip()
    if not keystring:
        raise ValueError("ETSY_API_KEY is missing the keystring portion.")
    return keystring


def refresh_etsy_access_token(api_key: str, refresh_token: str) -> tuple[str, str | None]:
    """Exchange ETSY_REFRESH_TOKEN for a fresh 1-hour OAuth access_token."""
    keystring = extract_keystring(api_key)

    resp = requests.post(
        ETSY_TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "client_id": keystring,
            "refresh_token": refresh_token.strip(),
        },
        timeout=30,
    )
    if not resp.ok:
        print(f"Etsy token refresh error {resp.status_code}: {resp.text}")
    resp.raise_for_status()
    payload = resp.json()

    access_token = payload.get("access_token")
    if not access_token:
        raise RuntimeError("Etsy token refresh succeeded without returning an access_token.")

    new_refresh_token = payload.get("refresh_token")
    return access_token, new_refresh_token


def resolve_shop_id(
    headers: dict[str, str],
    access_token: str,
    shop_id: str | None = None,
    shop_name: str | None = None,
) -> str:
    """Resolve numeric shop_id from config/env, authenticated user, or shop_name."""
    if shop_id:
        return str(shop_id).strip()

    user_id = access_token.split(".", 1)[0].strip()
    if user_id.isdigit():
        shop_resp = requests.get(
            f"{ETSY_API_BASE}/users/{user_id}/shops",
            headers=headers,
            timeout=30,
        )
        if not shop_resp.ok:
            print(f"Etsy user shops lookup error {shop_resp.status_code}: {shop_resp.text}")
        shop_resp.raise_for_status()
        shop_data = shop_resp.json()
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
        if not search_resp.ok:
            print(f"Etsy shop search error {search_resp.status_code}: {search_resp.text}")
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
        if not resp.ok:
            print(f"Etsy API error {resp.status_code} at offset={offset}: {resp.text}")
        resp.raise_for_status()
        data = resp.json()

        batch = data.get("results") or []
        total_count = data.get("count")
        print(f"Page offset={offset}: received {len(batch)} items (reported count={total_count}).")

        if not batch:
            break

        all_listings.extend(batch)
        offset += len(batch)

        if len(batch) < limit:
            break
        if total_count is not None and offset >= int(total_count):
            break

    return all_listings


def fetch_etsy_listings_oauth(
    shop_id: str | None = None,
    shop_name: str | None = None,
    includes: str = "images",
) -> list[dict]:
    api_key = os.environ.get("ETSY_API_KEY", "").strip()
    refresh_token = os.environ.get("ETSY_REFRESH_TOKEN", "").strip()

    if not api_key or not refresh_token:
        raise RuntimeError("Missing ETSY_API_KEY or ETSY_REFRESH_TOKEN environment variable.")

    access_token, rotated_refresh = refresh_etsy_access_token(api_key, refresh_token)
    if not access_token:
        raise RuntimeError("Missing OAuth access_token after refresh.")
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


def format_price(price_obj: dict | None) -> str:
    if not isinstance(price_obj, dict):
        return ""
    amount = price_obj.get("amount")
    divisor = price_obj.get("divisor", 100)
    currency = price_obj.get("currency_code", "GBP")
    if amount is None or not divisor:
        return ""
    return f"{int(amount) / int(divisor):.2f} {currency}"


def write_meta_catalog_csv(listings: list[dict], output_path: str = CSV_PATH) -> None:
    fieldnames = ["id", "title", "description", "availability", "condition", "price", "link", "image_link"]
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for item in listings:
            images = item.get("images") or []
            first_image = images[0] if images and isinstance(images[0], dict) else {}
            image_url = first_image.get("url_fullxfull") or first_image.get("url_570xN") or ""
            quantity = int(item.get("quantity") or 0)
            writer.writerow({
                "id": item.get("listing_id", ""),
                "title": item.get("title", ""),
                "description": item.get("description", ""),
                "availability": "in stock" if quantity > 0 else "out of stock",
                "condition": "used",
                "price": format_price(item.get("price")),
                "link": item.get("url", ""),
                "image_link": image_url,
            })
    print(f"Wrote {len(listings)} listings to {output_path}.")


if __name__ == "__main__":
    configured_shop_id = os.environ.get("ETSY_SHOP_ID", "").strip() or None
    configured_shop_name = os.environ.get("ETSY_SHOP_NAME", "").strip() or "WhiteRoseVintageGB"
    etsy_listings = fetch_etsy_listings_oauth(
        shop_id=configured_shop_id,
        shop_name=configured_shop_name,
        includes="images",
    )
    write_meta_catalog_csv(etsy_listings, CSV_PATH)
