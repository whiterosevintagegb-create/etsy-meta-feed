import csv
import os
import sys
from typing import Any, Dict, List, Optional

import requests

ETSY_API_BASE = "https://api.etsy.com/v3/application"
ETSY_TOKEN_URL = "https://api.etsy.com/v3/public/oauth/token"

DEFAULT_SHOP_ID = "64733916"
DEFAULT_OUTPUT_CSV = "meta_catalog.csv"
PAGE_LIMIT = 100


def _clean_env(name: str, default: str = "") -> str:
    raw = os.environ.get(name, default)
    if raw is None:
        return default
    return raw.strip().strip('"').strip("'")


def parse_etsy_api_credentials() -> tuple[str, str, str]:
    """
    Parses Etsy credentials from environment variables.
    Supports ETSY_API_KEY in 'keystring:shared_secret' format, or separate
    ETSY_KEYSTRING / ETSY_SHARED_SECRET variables.
    """
    full_key = _clean_env("ETSY_API_KEY")
    keystring = _clean_env("ETSY_KEYSTRING")
    shared_secret = _clean_env("ETSY_SHARED_SECRET")

    if full_key:
        if ":" not in full_key:
            raise ValueError(
                "ETSY_API_KEY must be formatted as 'keystring:shared_secret'."
            )
        ks_part, ss_part = full_key.split(":", 1)
        keystring = keystring or ks_part.strip()
        shared_secret = shared_secret or ss_part.strip()

    if not keystring or not shared_secret or ":" in keystring:
        raise ValueError(
            "Invalid Etsy API credentials: ensure keystring and shared_secret are set "
            "without extra colons in the keystring."
        )

    formatted_api_key = f"{keystring}:{shared_secret}"
    return keystring, shared_secret, formatted_api_key


def refresh_etsy_access_token(keystring: str, refresh_token: str) -> Dict[str, Any]:
    """Exchanges a refresh_token for a new access_token (and possible rotated refresh_token)."""
    if not refresh_token:
        raise ValueError("ETSY_REFRESH_TOKEN is missing or empty.")

    resp = requests.post(
        ETSY_TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "client_id": keystring,
            "refresh_token": refresh_token,
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Etsy token refresh failed ({resp.status_code}): {resp.text[:500]}"
        )

    data = resp.json()
    if not data.get("access_token"):
        raise RuntimeError(f"Etsy token response missing access_token: {data}")

    granted_scope = data.get("scope", "")
    print(f"Granted OAuth scopes: {granted_scope!r}")

    new_refresh = data.get("refresh_token")
    if new_refresh and new_refresh != refresh_token:
        print(
            "Note: Etsy returned a rotated refresh_token; keep an eye on future runs if auth fails."
        )

    return data


def resolve_shop_id(headers: Dict[str, str], configured_shop_id: str) -> str:
    """Resolves shop_id from config or falls back to /v3/application/users/me."""
    if configured_shop_id:
        return configured_shop_id

    me_resp = requests.get(f"{ETSY_API_BASE}/users/me", headers=headers, timeout=30)
    me_resp.raise_for_status()
    me_data = me_resp.json()
    shop_id = me_data.get("shop_id")
    if not shop_id:
        raise RuntimeError(f"Could not determine shop_id from /users/me: {me_data}")
    return str(shop_id)


def fetch_all_active_listings(
    headers: Dict[str, str],
    shop_id: str,
    includes: Optional[str] = "images",
) -> List[Dict[str, Any]]:
    """
    Fetches all active listings for a shop using /shops/{shop_id}/listings?state=active
    so authenticated requests paginate cleanly past offset=100.
    """
    url = f"{ETSY_API_BASE}/shops/{shop_id}/listings"
    all_listings: List[Dict[str, Any]] = []
    offset = 0
    expected_total: Optional[int] = None

    while True:
        params: Dict[str, Any] = {
            "state": "active",
            "limit": PAGE_LIMIT,
            "offset": offset,
        }
        if includes:
            params["includes"] = includes

        resp = requests.get(url, headers=headers, params=params, timeout=30)
        if resp.status_code != 200:
            print(
                f"Etsy API error {resp.status_code} at offset={offset}: {resp.text[:500]}"
            )
            resp.raise_for_status()

        payload = resp.json()
        results = payload.get("results", [])
        reported_count = payload.get("count")
        if isinstance(reported_count, int) and expected_total is None:
            expected_total = reported_count

        print(
            f"Page offset={offset}: received {len(results)} items (reported count={reported_count})."
        )

        if not results:
            break

        all_listings.extend(results)

        if len(results) < PAGE_LIMIT:
            break

        if expected_total is not None and len(all_listings) >= expected_total:
            break

        offset += PAGE_LIMIT

    print(f"Fetched {len(all_listings)} active listings.")
    return all_listings


def extract_primary_image_url(listing: Dict[str, Any]) -> str:
    """Extracts the highest-resolution primary image URL if images were included."""
    images = listing.get("images")
    if not isinstance(images, list) or not images:
        return ""

    sorted_images = sorted(
        images,
        key=lambda img: img.get("rank", 9999) if isinstance(img, dict) else 9999,
    )
    primary = sorted_images[0] if isinstance(sorted_images[0], dict) else {}
    return (
        primary.get("url_fullxfull")
        or primary.get("url_570xN")
        or primary.get("url_170x135")
        or ""
    )


def format_price(listing: Dict[str, Any]) -> str:
    """Formats Etsy price object {amount, divisor, currency_code} into '12.34 GBP'."""
    price_obj = listing.get("price")
    if not isinstance(price_obj, dict):
        return ""

    amount = price_obj.get("amount")
    divisor = price_obj.get("divisor") or 100
    currency = price_obj.get("currency_code") or "GBP"

    if amount is None:
        return ""

    try:
        value = float(amount) / float(divisor)
        return f"{value:.2f} {currency}"
    except (TypeError, ValueError, ZeroDivisionError):
        return ""


def build_meta_row(listing: Dict[str, Any]) -> Dict[str, str]:
    """Maps an Etsy listing dict into a Meta catalog CSV row."""
    listing_id = str(listing.get("listing_id", "")).strip()
    title = " ".join(str(listing.get("title", "")).split())
    description = " ".join(str(listing.get("description", "")).split())
    url = str(listing.get("url", "")).strip()
    if not url and listing_id:
        url = f"https://www.etsy.com/listing/{listing_id}"

    quantity = listing.get("quantity", 0)
    try:
        qty_int = int(quantity)
    except (TypeError, ValueError):
        qty_int = 0

    availability = "in stock" if qty_int > 0 else "out of stock"
    image_link = extract_primary_image_url(listing)
    price_str = format_price(listing)

    return {
        "id": listing_id,
        "title": title,
        "description": description,
        "availability": availability,
        "condition": "used",
        "price": price_str,
        "link": url,
        "image_link": image_link,
    }


def write_catalog_csv(listings: List[Dict[str, Any]], output_path: str) -> None:
    """Writes normalized catalog rows to CSV."""
    fieldnames = [
        "id",
        "title",
        "description",
        "availability",
        "condition",
        "price",
        "link",
        "image_link",
    ]
    rows = [build_meta_row(item) for item in listings if item.get("listing_id")]

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} listings to {output_path}")


def fetch_etsy_listings_oauth(
    configured_shop_id: str,
    includes: Optional[str] = "images",
) -> List[Dict[str, Any]]:
    """Authenticates via OAuth refresh token and fetches all active shop listings."""
    keystring, _, formatted_api_key = parse_etsy_api_credentials()
    refresh_token = _clean_env("ETSY_REFRESH_TOKEN")

    token_data = refresh_etsy_access_token(keystring, refresh_token)
    access_token = token_data["access_token"].strip()

    headers = {
        "x-api-key": formatted_api_key,
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }

    resolved_shop_id = resolve_shop_id(headers, configured_shop_id)
    print(f"Using Etsy shop_id={resolved_shop_id}")

    return fetch_all_active_listings(headers, resolved_shop_id, includes=includes)


def main() -> int:
    configured_shop_id = _clean_env("ETSY_SHOP_ID", DEFAULT_SHOP_ID)
    output_csv = _clean_env("OUTPUT_CSV", DEFAULT_OUTPUT_CSV)
    includes = _clean_env("ETSY_INCLUDES", "images") or None

    try:
        etsy_listings = fetch_etsy_listings_oauth(
            configured_shop_id=configured_shop_id,
            includes=includes,
        )
        write_catalog_csv(etsy_listings, output_csv)
        return 0
    except Exception as exc:
        print(f"Sync failed: {exc}", file=sys.stderr)
        raise


if __name__ == "__main__":
    sys.exit(main())
