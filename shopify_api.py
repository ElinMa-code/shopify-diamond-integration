# shopify_api.py

import requests
import time
from datetime import date
from typing import Dict, Any, List, Optional, Set

from config import (
    SUPPLIER_PRODUCT_ENDPOINT,
    SUPPLIER_COLLECTION_ENDPOINT,
    SUPPLIER_API_KEY,
    SHOPIFY_ACCESS_TOKEN,
    SHOPIFY_STORE_DOMAIN,
    SHOPIFY_API_VERSION,
)

# ===== הגדרות כלליות =====

# style_number לבדיקה (אפשר להחליף ל-50604-W-A כמו בדוגמה מהתמונה)
TEST_STYLE_NUMBER = "50604-W-A"

DEBUG_PAYLOAD = False           # אם True – מדפיס payload מלא
DEBUG_RESPONSE_ON_ERROR = True  # אם True – מדפיס תגובת שגיאה של Shopify
LOG_EVERY_N = 50          # הדפסת התקדמות כל 50 מוצרים
PRINT_PER_PRODUCT = False # לא להדפיס כל מוצר

# URL בסיסי ל-Shopify REST Admin API
SHOPIFY_BASE_URL = f"https://{SHOPIFY_STORE_DOMAIN}/admin/api/{SHOPIFY_API_VERSION}"


def _normalize_names(value: Any) -> List[str]:
    """Supplier 'collections' might be list[str] or str; normalize to clean list[str]."""
    if isinstance(value, list):
        return [x.strip() for x in value if isinstance(x, str) and x.strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


# SAFE Men's markers (לא משתמשים ב-"Diamond" כדי לא לזהות נשים בטעות)
MENS_BANDS_MARKERS: Set[str] = {
    "Basics",
    "Artisan Carved",
    "Hammered Finish",
    "Religious & Nationality",
    "Gents Rings",
    "Die-Struck wedding Bands",
}

# Base tag signals (מהספק -> תגית בחנות)
ENGAGEMENT_KEYS: Set[str] = {
    "Engagement Rings",
    "New Bridal",
    "Solitaires",
    "Solitaires Plus",
    "Hidden Halo",
    "Hidden Halo Heads",
    "Double Halo",
    "Halo Collection",
    "Peg Head Mounts (any shape center)",
    "Promise Collection",
    "Two-Stone Rings",
}

EARRINGS_KEYS: Set[str] = {
    "Earrings",
    "All Studs and Stud Mounts",
    "Studs",
    "Lab Grown Studs",
    "Hoop Earrings",
    "Standard Hoops",
    "Inside Out Hoops",
    "Huggies",
    "J-Hoops",
    "Jackets",
}

BRACELETS_KEYS: Set[str] = {
    "Bracelets",
    "Bangles",
    "Flex",
    "S Link",
    "Paper Clip",
    "In Line",
    "Journey",
}

NP_KEYS: Set[str] = {
    "Necklaces",
    "Pendants",
    "Chains",
    "Nameplates",
    "Neck Centers and Slides",
    "Graduating Necklaces",
    "Riviera Necklaces",
    "Diamond and Chain",
    "Diamonds on the Chain",
    "Crosses",
    "Monogram Collection",
    "Monograms",
    "Monograms and Disk",
    "Personalized Jewelry",
    "Petite Initials (7mm tall)",
    "Circle",
    "Heart",
    "Stars",
    "Religious",
    "Bar",
}

RING_KEYS: Set[str] = {
    # Bands / rings
    "Wedding Bands",
    "Curved Bands",
    "Gold Bands",
    "Stackable",
    "Stackable Bands",
    "Channel Bands",
    "Channel Set",
    "Eternity",
    "Pavé",
    "Prong Set",
    "Shared Prong",
    "Split Prong",
    "4 Prong",
    "U Prong",
    "French Cut",
    "Prong in Channel",
    "3 Stone",
    "5 Stone",
    "7 Stone",
    "9 to 11 Stone",
    "12+ Stone",
    "Color Rings",
    "Fashion Rings",
    "Diamond Scatter Rings",
    "Bypass",
    "Signet",
    "S Bands",
    "Wraps and Inserts",
    "Twisted Shank",
    "Nature Inspired",
    "Fancy Shape",
    "Chevron",
    "Mothers Rings",
    # components that are still “ring-family” for your store structure
    "Heads",
    "Remounts",
    "Peg Head Mounts (any shape center)",
    "Die-Struck",
    "Die-Struck wedding Bands",
}

# ===== Skip importing non-finished items (parts/components) =====

# Always skip (components / programs / findings)
HARD_SKIP_PARTS_COLLECTIONS = {
    "Heads",
    "Peg Head Mount",
    "Peg Head Mounts (any shape center)",
    "Hidden Halo Heads",
    "Remounts",
    "Findings",
    "Sample Programs",
    "Neck Centers and Slides",
}

# Soft skip (stone/loose categories) - skip ONLY if no finished jewelry signal exists
SOFT_SKIP_COLLECTIONS = {
    "Diamonds",
    "Lab Grown Diamonds",
    "Fancy Shape Melee",
}

FINISHED_JEWELRY_SIGNALS = (
    ENGAGEMENT_KEYS
    | EARRINGS_KEYS
    | BRACELETS_KEYS
    | NP_KEYS
    | {
        # finished rings/bands (NOT parts)
        "Wedding Bands",
        "Curved Bands",
        "Gold Bands",
        "Stackable",
        "Stackable Bands",
        "Channel Bands",
        "Channel Set",
        "Eternity",
        "Pavé",
        "3 Stone",
        "5 Stone",
        "7 Stone",
        "9 to 11 Stone",
        "12+ Stone",
        "Fashion Rings",
        "Color Rings",
        "Diamond Scatter Rings",
        "Bypass",
        "Signet",
        "S Bands",
        "Wraps and Inserts",
        "Mothers Rings",
        "Gents Rings",
        "Die-Struck wedding Bands",
    }
)

EXCLUDED_DESC_VALUES = {
    "cubic zirconium",
    "cubic zirconia",
    "cz",
}

def should_skip_supplier_product(supplier_product: Dict[str, Any]) -> bool:
    collections = supplier_product.get("collections") or supplier_product.get("categories") or []
    names = set(_normalize_names(collections))

    # 1) HARD skip: always skip if any hard-part category exists
    if names & HARD_SKIP_PARTS_COLLECTIONS:
        return True

    # 2) If it has any finished jewelry signal, DO NOT skip
    if names & FINISHED_JEWELRY_SIGNALS:
        return False

    # 3) Soft skip: only skip stones/loose categories when there is no finished signal
    if names & SOFT_SKIP_COLLECTIONS:
        return True

    return False


def filter_excluded_for_description(values):
    """
    values יכול להיות list[str] או str או None.
    מחזיר list[str] אחרי סינון של Cubic Zirconium וכדומה.
    """
    if values is None:
        return []

    if isinstance(values, str):
        values = [values]

    cleaned = []
    for v in values:
        if not isinstance(v, str):
            continue
        s = v.strip()
        if not s:
            continue
        s_low = s.lower()

        # סינון חכם: גם התאמה מלאה וגם אם המחרוזת מכילה cubic+zircon
        if s_low in EXCLUDED_DESC_VALUES:
            continue
        if ("cubic" in s_low) and ("zircon" in s_low):
            continue

        cleaned.append(s)

    # dedupe בלי לשבור סדר
    return list(dict.fromkeys(cleaned))

def supplier_collections_to_shopify_tags(supplier_product: dict) -> List[str]:
    """
    Returns tags to add based on supplier 'collections'/'categories'.
    Ensures every product gets at least one base tag (ring/earrings/bracelets/np/marryme).
    Adds Men's Bands tag only if safe markers appear.
    """
    raw = supplier_product.get("collections") or supplier_product.get("categories") or []
    names = _normalize_names(raw)

    tags: List[str] = []

    # 1) Men's Bands (extra tag)
    if any(n in MENS_BANDS_MARKERS for n in names):
        tags.append("Men's Bands")

    # 2) Base tag with priority
    base: Optional[str] = None

    if any(n in ENGAGEMENT_KEYS for n in names):
        base = "marryme"
    elif any(n in EARRINGS_KEYS for n in names):
        base = "earrings"
    elif any(n in BRACELETS_KEYS for n in names):
        base = "bracelets"
    elif any(n in NP_KEYS for n in names):
        base = "np"
    elif any(n in RING_KEYS for n in names):
        base = "ring"
    else:
        # fallback כדי שלא יישאר מוצר בלי קולקציה בכלל:
        base = "ring"
        # אופציונלי: תוכל להדליק הדפסה כדי לראות אם יש מוצרים שנפלו לפה
        # print(f"[WARN] No mapping for supplier collections={names}. Fallback -> ring. Style={supplier_product.get('style_number')}")

    tags.append(base)

    # remove duplicates while keeping order
    deduped: List[str] = []
    seen = set()
    for t in tags:
        if t not in seen:
            seen.add(t)
            deduped.append(t)
    return deduped


# ===== קריאות ל-API של Overnight =====
def fetch_supplier_product(style_number: str) -> Dict[str, Any]:
    """
    מושך נתוני מוצר בודד מ-Product API של Overnight.
    """
    params = {"style_number": style_number}
    headers = {"Authorization": SUPPLIER_API_KEY}
    resp = requests.get(SUPPLIER_PRODUCT_ENDPOINT, params=params, headers=headers, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    return data


def fetch_collection_page(collection_name: str = "All", page: int = 1) -> List[Dict[str, Any]]:
    """
    מביא דף אחד מה-Collection API של Overnight.
    collection_name יכול להיות למשל "All" או "engagement-rings" וכו'.
    מחזיר רשימה של אובייקטים (מוצרים) מהספק.
    """
    url = f"{SUPPLIER_COLLECTION_ENDPOINT}{collection_name}"
    headers = {
        "Authorization": SUPPLIER_API_KEY,  # לפי ה-PDF
    }
    params = {
        "page": page,
        # אם תרצה בעתיד לשלוט על גודל דף, אפשר להוסיף פה page_size וכו'.
    }

    resp = requests.get(url, headers=headers, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    # ה-API יכול להיות או רשימה ישירה של מוצרים, או עטוף באובייקט.
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        # ננסה למצוא רשימת מוצרים תחת מפתחות נפוצים
        for key in ("results", "items", "products"):
            v = data.get(key)
            if isinstance(v, list):
                items = v
                break
        else:
            # אם לא מצאנו – נניח שמדובר באובייקט יחיד
            items = [data]
    else:
        items = []

    return items


def fetch_all_style_numbers_from_supplier(
    collection_name: str = "All",
    max_pages: int | None = None,
) -> List[str]:
    """
    עוברת על כל העמודים של הקולקציה (ברירת מחדל All),
    ומחזירה רשימת style_number ייחודיים.
    אם max_pages לא None – עוצרת אחרי מספר עמודים זה (לבדיקות).
    """
    all_styles: List[str] = []
    seen: set[str] = set()

    page = 1
    while True:
        if max_pages is not None and page > max_pages:
            break

        # print(f"Fetching collection page {page} for '{collection_name}'...")
        items = fetch_collection_page(collection_name=collection_name, page=page)

        if not items:
            print(f"No more items on page {page}, stopping.")
            break

        count_in_page = 0
        for item in items:
            style_number = item.get("style_number")
            if not style_number:
                continue
            if style_number in seen:
                continue
            seen.add(style_number)
            all_styles.append(style_number)
            count_in_page += 1

        # print(f"Page {page}: found {count_in_page} new style numbers (total so far: {len(all_styles)}).")

        page += 1
        # שמירה על ה-Rate Limit - אפשר להגדיל/להקטין
        time.sleep(0.2)

    print(f"Total style numbers collected from supplier: {len(all_styles)}")
    return all_styles


def import_all_products_from_supplier(
    collection_name: str = "All",
    max_pages: int | None = None,
    max_products: int | None = None,
):
    style_numbers = fetch_all_style_numbers_from_supplier(
        collection_name=collection_name,
        max_pages=max_pages,
    )

    total = len(style_numbers)
    print(f"Starting import of {total} products into Shopify (ACTIVE)...")

    success = 0
    skipped = 0
    failed = 0

    for idx, style_number in enumerate(style_numbers, start=1):
        if max_products is not None and idx > max_products:
            print(f"\nReached max_products={max_products}. Stopping import loop.")
            break

        # Progress update (בלי רעש)
        if LOG_EVERY_N and idx % LOG_EVERY_N == 0:
            print(f"Progress: {idx}/{total} | success={success} skipped={skipped} failed={failed}")

        try:
            result = import_single_product(style_number)  # נחזיר סטטוס מהפונקציה
            if result == "skipped":
                skipped += 1
            elif result == "created":
                success += 1
            else:
                # אם לא החזרת כלום/משהו אחר, נחשב כהצלחה כדי לא לעצור
                success += 1

        except Exception as e:
            failed += 1
            print(f"[ERROR] {style_number}: {e}")

        time.sleep(0.25)

    print("\n=== Import finished ===")
    print(f"Successfully imported: {success}")
    print(f"Skipped: {skipped}")
    print(f"Failed: {failed}")


def collect_supplier_category_names(
    collection_name: str = "All",
    max_pages: int | None = 10,
    max_products: int | None = 500,
):
    """
    עובר על מוצרים מהספק (דרך Collection API + Product API)
    ואוסף את כל שמות הקטגוריות / קולקציות שמופיעים במוצרים.
    לא מעלה שום דבר לשופיפיי – רק מדפיס רשימת שמות.

    max_pages  - כמה עמודים מה-Collection API לסרוק (None = הכול)
    max_products - כמה מוצרים מקסימלי להביא (כדי לא לקרוע את ה-API)
    """
    style_numbers: list[str] = []
    seen_styles: set[str] = set()

    page = 1
    while True:
        if max_pages is not None and page > max_pages:
            break

        print(f"Fetching collection page {page} for '{collection_name}'...")
        items = fetch_collection_page(collection_name=collection_name, page=page)
        if not items:
            print(f"No more items on page {page}, stopping.")
            break

        for item in items:
            style = item.get("style_number")
            if not style or style in seen_styles:
                continue
            seen_styles.add(style)
            style_numbers.append(style)

            if max_products is not None and len(style_numbers) >= max_products:
                break

        print(f"Page {page}: total style numbers collected so far: {len(style_numbers)}")

        if max_products is not None and len(style_numbers) >= max_products:
            break

        page += 1

    print(f"\nCollected {len(style_numbers)} style numbers. Now fetching full product data...")

    primary_names: set[str] = set()
    collection_names: set[str] = set()
    category_names: set[str] = set()

    for idx, style in enumerate(style_numbers, start=1):
        print(f"[{idx}/{len(style_numbers)}] Fetching product {style} from supplier...")
        try:
            # חשוב: כאן תשתמש בשם הפונקציה שכבר קיימת אצלך
            # אם אצלך היא נקראת get_supplier_product או fetch_product וכדומה – תחליף בהתאם
            supplier_product = fetch_supplier_product(style)
        except Exception as e:
            print(f"  ERROR fetching {style}: {e}")
            continue

        # primary_collection – שם קולקציה ראשית אם קיים
        primary = supplier_product.get("primary_collection")
        if isinstance(primary, str) and primary.strip():
            primary_names.add(primary.strip())

        # collections – רשימת קולקציות/קטגוריות
        cols = supplier_product.get("collections") or supplier_product.get("categories") or []
        if isinstance(cols, list):
            for c in cols:
                if isinstance(c, str) and c.strip():
                    collection_names.add(c.strip())
        elif isinstance(cols, str) and cols.strip():
            collection_names.add(cols.strip())

        # לפעמים יש שדה יחיד בשם category
        cat = supplier_product.get("category")
        if isinstance(cat, str) and cat.strip():
            category_names.add(cat.strip())

        time.sleep(0.1)  # להיות נחמדים ל-API

    print("\n=== PRIMARY COLLECTION NAMES (primary_collection) ===")
    for name in sorted(primary_names):
        print("-", name)

    print("\n=== COLLECTION NAMES (collections / categories list) ===")
    for name in sorted(collection_names):
        print("-", name)

    print("\n=== CATEGORY NAMES (single 'category' field, if any) ===")
    for name in sorted(category_names):
        print("-", name)

    print("\n=== DONE ===")


# ===== בניית תיאור (description) =====
def build_product_description(supplier_product, base_price=None):
    """
    Builds a clean, English Shopify product description.
    Adapts the text depending on whether finger_size exists.
    No supplier references, no Overnight links.
    """
    finger_size = supplier_product.get("finger_size")
    metals = supplier_product.get("metals", [])
    colors = supplier_product.get("colors", [])
    levels = supplier_product.get("levels", [])
    qualities = supplier_product.get("qualities", [])
    qualities = filter_excluded_for_description(qualities)
    stone_breakdown = supplier_product.get("stone_breakdown", [])

    note_html = """
       <p><strong>
       ⚠️ Please Note:<br>
       This piece is available exclusively through our Just Brilliant concierge service.<br>
       The metal, color, diamond quality and other details shown on this page represent
       different ways this design can be customized for you.<br>
       To receive a personalized quote or place an order, 
       please click “Start Your Custom Order” button on this page below.<br>
       This item is not available for direct online checkout.
       </strong></p>
       """

    # --- Product Details ---
    details_html = "<h3>Product Details</h3><ul>"

    if metals:
        details_html += f"<li>Available Metals: {', '.join(metals)}</li>"
    if colors:
        details_html += f"<li>Available Colors: {', '.join(colors)}</li>"
    if levels:
        details_html += f"<li>Finish Levels: {', '.join(levels)}</li>"
    if qualities:
        details_html += f"<li>Diamond Qualities: {', '.join(qualities)}</li>"

    details_html += "<li>Price: available upon request.</li>"
    details_html += "</ul>"

    # --- Diamond / Stone Breakdown ---
    stones_html = ""
    if stone_breakdown:
        stones_html = "<h3>Diamond Breakdown</h3><ul>"
        for stone in stone_breakdown:
            cut = stone.get("cut", "")
            qty = stone.get("quantity", "")
            carat = stone.get("carat", "")
            size = stone.get("size", "")
            stones_html += f"<li>{cut} – Qty: {qty}, Carat: {carat}, Size: {size}</li>"
        stones_html += "</ul>"

    return f"{note_html}{details_html}{stones_html}"


# ===== בניית Payload לשופיפיי =====
def build_shopify_product_payload(supplier_product: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build a Shopify product payload for a contact-only product:
    - No real variants/options for purchase
    - Single technical variant
    - Tagged as contact_only + imported_from_supplier
    """

    style_number = supplier_product.get("style_number")
    title = supplier_product.get("title") or style_number

    default_level = supplier_product.get("default_level")
    default_metal = supplier_product.get("default_metal")
    default_color = supplier_product.get("default_color")
    default_quality = supplier_product.get("default_quality")

    # We don't use numeric price anymore (price is "upon request")
    base_price = None

    # Description (NOTE + details + stone breakdown)
    body_html = build_product_description(supplier_product, base_price)

    # Tags – include contact_only + imported_from_supplier
    tags: List[str] = ["contact_only", "imported_from_supplier"]
    if style_number:
        tags.append(f"Style:{style_number}")
    if default_level:
        tags.append(f"Level:{default_level}")
    if default_metal:
        tags.append(f"Metal:{default_metal}")
    if default_color:
        tags.append(f"Color:{default_color}")
    if default_quality:
        tags.append(f"Quality:{default_quality}")

    # תג batch לפי תאריך הריצה – למשל import_batch_2025-12-11
    today_tag = f"import_batch_{date.today().isoformat()}"
    tags.append(today_tag)

    # ✅ map supplier collections -> Shopify collection tags (call once)
    mapped_tags = supplier_collections_to_shopify_tags(supplier_product)
    tags.extend(mapped_tags)

    if "marryme" in mapped_tags:
        product_type = "Engagement Rings"
    elif "earrings" in mapped_tags:
        product_type = "Earrings"
    elif "bracelets" in mapped_tags:
        product_type = "Bracelets"
    elif "np" in mapped_tags:
        product_type = "Necklaces and Pendants"
    elif "Men's Bands" in mapped_tags:
        product_type = "Men's Bands"
    else:
        product_type = "Rings"

    # Single technical variant – no purchase, no options
    default_variant = {
        "sku": style_number,
        "price": "0.00",               # לא רלוונטי – אין Add to Cart
        "inventory_management": "shopify",
        "inventory_policy": "deny",
        "inventory_quantity": 0,       # תמיד Out of stock
    }

    # Images
    images = []
    raw_images = supplier_product.get("images") or []
    for img in raw_images:
        src = None
        if isinstance(img, dict):
            src = img.get("url") or img.get("src")
        elif isinstance(img, str):
            src = img
        if not src:
            continue
        images.append({"src": src})

    product_payload = {
        "product": {
            "title": title,
            "body_html": body_html,
            "vendor": "Just Brilliant",
            "product_type": product_type,
            "tags": ", ".join(dict.fromkeys(tags)),
            # אין options – Shopify תיצור Default Title לבד
            "variants": [default_variant],
            "images": images,
            "status": "active",
        }
    }

    return product_payload


# ===== קריאות ל-Shopify =====
def create_shopify_product(product_payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    יוצר מוצר חדש בשופיפיי.
    אם יש שגיאה (422 וכו') – מדפיס את הודעת השגיאה המלאה של Shopify.
    """
    import json

    url = f"{SHOPIFY_BASE_URL}/products.json"
    headers = {
        "Content-Type": "application/json",
        "X-Shopify-Access-Token": SHOPIFY_ACCESS_TOKEN,
    }

    # לא חובה, אבל עוזר לדיבאג – לראות מה אנחנו שולחים:
    if DEBUG_PAYLOAD:
        print("=== Sending payload to Shopify ===")
        print(json.dumps(product_payload, indent=2, ensure_ascii=False))

    resp = requests.post(url, json=product_payload, headers=headers, timeout=30)

    if resp.status_code >= 400:
        if DEBUG_RESPONSE_ON_ERROR:
            print("=== Shopify error response ===")
            print("Status code:", resp.status_code)
            print("Response text:", resp.text)

            # עוזר להבין למה נכשל מוצר ספציפי
            if not DEBUG_PAYLOAD:
                print("=== Payload (printed because of error) ===")
                print(json.dumps(product_payload, indent=2, ensure_ascii=False))

        resp.raise_for_status()

    return resp.json()


# ===== תהליך מלא למוצר אחד =====
def import_single_product(style_number: str) -> str:
    supplier_product = fetch_supplier_product(style_number)

    if should_skip_supplier_product(supplier_product):
        cols = _normalize_names(supplier_product.get("collections") or supplier_product.get("categories") or [])
        print(f"[SKIP] {style_number} | collections={cols}")
        return "skipped"

    product_payload = build_shopify_product_payload(supplier_product)
    shopify_response = create_shopify_product(product_payload)
    product_id = shopify_response.get("product", {}).get("id")

    if PRINT_PER_PRODUCT:
        print(f"[OK] {style_number} -> product_id={product_id}")
    return "created"


if __name__ == "__main__":
    # בדיקה על מוצר אחד (להשאיר לך כאופציה)
    # import_single_product(TEST_STYLE_NUMBER)

    # שלב ראשון – בדיקת ייבוא על כמה עמודים בלבד (למשל 1–2 דפים, לטסט):
    # import_all_products_from_supplier(collection_name="All", max_pages=1)

    # אחרי שאתה מרוצה מהתוצאה – מבטל את max_pages:
    # import_all_products_from_supplier(collection_name="All", max_pages=None)

    # כרגע רק סריקת קטגוריות מהספק – בלי ייבוא לשופיפיי
    # collect_supplier_category_names(
    #     collection_name="All",
    #     max_pages=40,  # מספיק כמעט תמיד כדי לגלות את כל סוגי הקטגוריות
    #     max_products=2000  # נסרוק עד 500 מוצרים – בדרך כלל מספיק כדי לראות את כל השמות
    # )
    import_all_products_from_supplier(
        collection_name="All",
        max_pages=None,  # כל העמודים
        max_products=None  # כל המוצרים
    )


