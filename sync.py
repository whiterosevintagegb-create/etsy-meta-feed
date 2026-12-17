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
