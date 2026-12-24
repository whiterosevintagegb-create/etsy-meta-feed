import csv
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional

import requests

ETSY_API_BASE = "https://api.etsy.com/v3/application"
ETSY_TOKEN_URL = "https://api.etsy.com/v3/public/oauth/token"
GITHUB_GISTS_API = "https://api.github.com/gists"

DEFAULT_SHOP_ID = "64733916"
DEFAULT_OUTPUT_CSV = "meta_catalog.csv"
DEFAULT_PINTEREST_CSV = "pinterest_catalog.csv"
DEFAULT_TOKEN_STATE_FILE = ".etsy_token_state.json"
DEFAULT_GIST_FILENAME = "etsy_token_state.json"
PAGE_LIMIT = 100

PINTEREST_MAX_TITLE_LEN = 150
PINTEREST_MAX_DESC_LEN = 5000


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


def _load_token_from_gist(
    gist_id: str,
    gist_token: str,
    filename: str = DEFAULT_GIST_FILENAME,
) -> str:
    """Loads refresh_token from a GitHub Gist if configured."""
    if not gist_id or not gist_token:
        return ""

    resp = requests.get(
        f"{GITHUB_GISTS_API}/{gist_id}",
        headers={
            "Authorization": f"Bearer {gist_token}",
            "Accept": "application/vnd.github+json",
        },
        timeout=30,
    )
    if resp.status_code != 200:
        print(
            f"Warning: could not read Gist {gist_id} ({resp.status_code}); falling back."
        )
        return ""

    files = resp.json().get("files", {})
    file_obj = files.get(filename) or next(iter(files.values()), None)
    if not isinstance(file_obj, dict):
        return ""

    content = file_obj.get("content", "")
    if not content:
        return ""

    try:
        parsed = json.loads(content)
        if isinstance(parsed, dict):
            return str(parsed.get("refresh_token", "")).strip()
    except json.JSONDecodeError:
        return str(content).strip()

    return ""


def _save_token_to_gist(
    gist_id: str,
    gist_token: str,
    refresh_token: str,
    filename: str = DEFAULT_GIST_FILENAME,
) -> None:
    """Saves rotated refresh_token to a GitHub Gist if configured."""
    if not gist_id or not gist_token or not refresh_token:
        return

    payload = {
        "files": {
            filename: {
                "content": json.dumps({"refresh_token": refresh_token.strip()}, indent=2)
            }
        }
    }
    resp = requests.patch(
        f"{GITHUB_GISTS_API}/{gist_id}",
        headers={
            "Authorization": f"Bearer {gist_token}",
            "Accept": "application/vnd.github+json",
        },
        json=payload,
        timeout=30,
    )
    if resp.status_code == 200:
        print(f"Updated rotated refresh_token in Gist {gist_id}.")
    else:
        print(
            f"Warning: failed to update Gist {gist_id} ({resp.status_code}): {resp.text[:300]}"
        )


def load_refresh_token(state_file: str) -> str:
    """
    Loads the latest refresh_token from GitHub Gist (if configured), then
    state_file if present, falling back to ETSY_REFRESH_TOKEN.
    """
    gist_id = _clean_env("GITHUB_GIST_ID")
    gist_token = _clean_env("GITHUB_GIST_TOKEN")
    gist_filename = _clean_env("GITHUB_GIST_FILENAME", DEFAULT_GIST_FILENAME)

    gist_token_val = _load_token_from_gist(gist_id, gist_token, gist_filename)
    if gist_token_val:
        return gist_token_val

    env_token = _clean_env("ETSY_REFRESH_TOKEN")
    if state_file and os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                state = json.load(f)
            saved_token = str(state.get("refresh_token", "")).strip()
            if saved_token:
                return saved_token
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Warning: could not read {state_file} ({exc}); falling back to env.")
    return env_token


def save_refresh_token(state_file: str, refresh_token: str) -> None:
    """Persists the latest rotated refresh_token to state_file and Gist (if set)."""
    if not refresh_token:
        return
    clean_token = refresh_token.strip()

    if state_file:
        payload = {"refresh_token": clean_token}
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        print(f"Saved rotated refresh_token to {state_file}")

    gist_id = _clean_env("GITHUB_GIST_ID")
    gist_token = _clean_env("GITHUB_GIST_TOKEN")
    gist_filename = _clean_env("GITHUB_GIST_FILENAME", DEFAULT_GIST_FILENAME)
    _save_token_to_gist(gist_id, gist_token, clean_token, gist_filename)


def refresh_etsy_access_token(
    keystring: str,
    refresh_token: str,
    state_file: str = "",
) -> Dict[str, Any]:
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

    new_refresh = str(data.get("refresh_token", "")).strip()
    if new_refresh and new_refresh != refresh_token:
        print("Note: Etsy returned a rotated refresh_token.")
        save_refresh_token(state_file, new_refresh)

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


def _clean_text(text: str, max_len: Optional[int] = None) -> str:
    """Strips basic HTML tags, collapses whitespace, and optionally truncates."""
    if not text:
        return ""
    no_html = re.sub(r"<[^>]+>", " ", text)
    collapsed = " ".join(no_html.split())
    if max_len is not None:
        return collapsed[:max_len].strip()
    return collapsed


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
    """Writes normalized catalog rows to CSV for Meta."""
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


def build_pinterest_row(listing: Dict[str, Any], brand: str) -> Optional[Dict[str, str]]:
    """Maps an Etsy listing dict into a Pinterest Catalog CSV row."""
    meta_row = build_meta_row(listing)
    listing_id = meta_row["id"]
    link = meta_row["link"]
    image_link = meta_row["image_link"]

    if not listing_id or not link or not image_link:
        return None

    availability = meta_row["availability"].lower()
    if availability not in {"in stock", "out of stock", "preorder"}:
        availability = "in stock"

    condition = meta_row["condition"].lower()
    if condition not in {"new", "used", "refurbished"}:
        condition = "used"

    return {
        "id": listing_id,
        "title": _clean_text(meta_row["title"], PINTEREST_MAX_TITLE_LEN),
        "description": _clean_text(meta_row["description"], PINTEREST_MAX_DESC_LEN),
        "link": link,
        "image_link": image_link,
        "price": meta_row["price"],
        "availability": availability,
        "condition": condition,
        "brand": brand,
    }


def write_pinterest_csv(
    listings: List[Dict[str, Any]],
    output_path: str,
    brand: str,
) -> None:
    """Writes normalized catalog rows formatted for Pinterest Catalogs."""
    fieldnames = [
        "id",
        "title",
        "description",
        "link",
        "image_link",
        "price",
        "availability",
        "condition",
        "brand",
    ]
    rows: List[Dict[str, str]] = []
    seen_ids = set()

    for item in listings:
        row = build_pinterest_row(item, brand=brand)
        if not row or row["id"] in seen_ids:
            continue
        seen_ids.add(row["id"])
        rows.append(row)

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} listings to {output_path}")


def fetch_etsy_listings_oauth(
    configured_shop_id: str,
    includes: Optional[str] = "images",
    state_file: str = DEFAULT_TOKEN_STATE_FILE,
) -> List[Dict[str, Any]]:
    """Authenticates via OAuth refresh token and fetches all active shop listings."""
    keystring, _, formatted_api_key = parse_etsy_api_credentials()
    refresh_token = load_refresh_token(state_file)

    token_data = refresh_etsy_access_token(
        keystring=keystring,
        refresh_token=refresh_token,
        state_file=state_file,
    )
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
    pinterest_csv = _clean_env("PINTEREST_CSV", DEFAULT_PINTEREST_CSV)
    pinterest_brand = _clean_env("PINTEREST_BRAND", "Etsy Shop")
    includes = _clean_env("ETSY_INCLUDES", "images") or None
    state_file = _clean_env("ETSY_TOKEN_STATE_FILE", DEFAULT_TOKEN_STATE_FILE)

    try:
        etsy_listings = fetch_etsy_listings_oauth(
            configured_shop_id=configured_shop_id,
            includes=includes,
            state_file=state_file,
        )
        write_catalog_csv(etsy_listings, output_csv)
        write_pinterest_csv(etsy_listings, pinterest_csv, brand=pinterest_brand)
        return 0
    except Exception as exc:
        print(f"Sync failed: {exc}", file=sys.stderr)
        raise


if __name__ == "__main__":
    sys.exit(main())
