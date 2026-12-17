import csv
import os
import requests

API_KEY = os.environ["ETSY_API_KEY"].strip()
SHOP_ID = os.environ["ETSY_SHOP_ID"].strip()
HEADERS = {"x-api-key": API_KEY}


def fetch_active_listings():
    listings = []
    offset = 0
    limit = 100
    while True:
        url = (
            f"https://openapi.etsy.com/v3/application/shops/{SHOP_ID}"
            f"/listings/active?limit={limit}&offset={offset}"
        )
        res = requests.get(url, headers=HEADERS, timeout=30)
        if not res.ok:
            if (
                res.status_code == 400
                and "Offset exceeds the maximum allowed for anonymous requests" in res.text
                and listings
            ):
                print("Reached anonymous offset cap; proceeding with fetched listings:", len(listings))
                break
            print("Etsy API error response:", res.status_code, res.text)
            res.raise_for_status()

        data = res.json()
        batch = data.get("results", [])
        total_count = data.get("count", len(batch))

        if not batch:
            break

        listings.extend(batch)

        if len(batch) < limit or len(listings) >= total_count:
            break

        offset += limit

    return listings


def fetch_images_batch(listing_ids):
    images_map = {}
    for i in range(0, len(listing_ids), 100):
        chunk = ",".join(str(lid) for lid in listing_ids[i : i + 100])
        url = (
            "https://openapi.etsy.com/v3/application/listings/batch"
            f"?includes=Images&listing_ids={chunk}"
        )
        res = requests.get(url, headers=HEADERS, timeout=30)
        res.raise_for_status()
        for item in res.json().get("results", []):
            imgs = item.get("images", [])
            if imgs:
                images_map[item["listing_id"]] = imgs[0].get("url_fullxfull", "")
    return images_map


def main():
    listings = fetch_active_listings()
    ids = [item["listing_id"] for item in listings]
    images_map = fetch_images_batch(ids)

    with open("meta_catalog.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "id",
            "title",
            "description",
            "availability",
            "condition",
            "price",
            "link",
            "image_link",
            "brand",
        ])
        for item in listings:
            lid = item["listing_id"]
            price_obj = item.get("price", {})
            amount = price_obj.get("amount", 0) / price_obj.get("divisor", 100)
            currency = price_obj.get("currency_code", "GBP")
            qty = item.get("quantity", 0)

            writer.writerow([
                lid,
                item.get("title", "")[:200],
                item.get("description", "")[:9999].replace("\n", " "),
                "in stock" if qty > 0 else "out of stock",
                "used",
                f"{amount:.2f} {currency}",
                item.get("url", f"https://www.etsy.com/listing/{lid}"),
                images_map.get(lid, ""),
                "White Rose Vintage GB",
            ])


if __name__ == "__main__":
    main()
