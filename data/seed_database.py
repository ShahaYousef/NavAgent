"""
seed_database.py — Builds ChromaDB vector store and SQLite database from riyadh_attractions.json.

Step 1: Resolves google_place_id and coordinates (lat/lng) for each place via Google Places
        Text Search API. These are the only values fetched from Google at seeding time.
        Dynamic data (opening_hours, rating, price_level) is intentionally NOT stored here —
        it is always fetched live from the Google Places API at runtime.

Step 2: Seeds ChromaDB (semantic search) and SQLite (structured lookup) with static place data.

Usage:
    python data/seed_database.py

Requirements:
    OPENAI_API_KEY and GOOGLE_MAPS_API_KEY must be set in .env

Search strategy for reliable google_place_id resolution:
    Query format: "{name_en}, {address}" — combining both name and address makes the search
    specific enough to avoid false positives from duplicate place names. For example,
    "Zuma, Riyadh" returns the correct Zuma restaurant, not a different venue named Zuma.
    A name-similarity check is also applied to flag low-confidence matches.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import httpx

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


PLACES_TEXT_SEARCH = "https://places.googleapis.com/v1/places:searchText"

# Minimal field mask — only what we need at seeding time
SEARCH_FIELD_MASK = "places.id,places.displayName,places.location,places.formattedAddress"


def load_env():
    """Load .env file."""
    env_file = project_root / ".env"
    if env_file.exists():
        from dotenv import load_dotenv
        load_dotenv(env_file)
        print(f"✅ Loaded .env from {env_file}")
    else:
        print("⚠️  No .env file found. Make sure API keys are set in environment.")


# ─────────────────── Google Place ID Resolution ───────────────────────────────

def _name_similarity(a: str, b: str) -> float:
    """
    Simple token-overlap similarity between two strings (case-insensitive).
    Returns a value between 0.0 and 1.0.
    """
    a_tokens = set(a.lower().split())
    b_tokens = set(b.lower().split())
    if not a_tokens or not b_tokens:
        return 0.0
    return len(a_tokens & b_tokens) / max(len(a_tokens), len(b_tokens))


def resolve_place_ids(places: list[dict], api_key: str) -> list[dict]:
    """
    For each place, call Google Places Text Search using "{name_en}, {address}"
    to resolve its google_place_id and coordinates (lat/lng).

    Only google_place_id and lat/lng are stored — all other data (opening_hours,
    rating, price_level) is dynamic and must be fetched at runtime.

    Uses 0.25s delay between calls to stay within rate limits.
    """
    resolved = []
    total = len(places)

    print(f"\n🔍 Resolving Google Place IDs for {total} places...")
    print("   Query format: \"{name_en}, {address}\"")
    print("   (0.25s delay between calls to respect rate limits)\n")

    for idx, place in enumerate(places):
        name_en = place.get("name_en", "")
        address = place.get("address", "")
        query = f"{name_en}, {address}"

        print(f"   [{idx + 1:2d}/{total}] Searching: {name_en[:50]}")

        # Skip API call if google_place_id already set in JSON
        if place.get("google_place_id"):
            print(f"          ⏭️  Already has place_id={place['google_place_id'][:20]}")
            resolved.append(dict(place))
            continue

        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": SEARCH_FIELD_MASK,
        }
        body = {
            "textQuery": query,
            "languageCode": "en",
            "pageSize": 1,
            "locationBias": {
                "circle": {
                    "center": {"latitude": 24.7136, "longitude": 46.6753},
                    "radius": 50000.0,
                }
            },
        }

        updated = dict(place)

        try:
            with httpx.Client(timeout=20.0) as client:
                r = client.post(PLACES_TEXT_SEARCH, headers=headers, json=body)

            if r.status_code != 200:
                print(f"          ⚠️  HTTP {r.status_code} — skipping")
                resolved.append(updated)
                time.sleep(0.25)
                continue

            data = r.json()
            api_places = data.get("places") or []

            if not api_places:
                print(f"          ⚠️  No results found")
                resolved.append(updated)
                time.sleep(0.25)
                continue

            p = api_places[0]
            place_id = p.get("id", "")
            loc = p.get("location") or {}
            lat = loc.get("latitude")
            lng = loc.get("longitude")
            returned_name = (p.get("displayName") or {}).get("text", "")

            # Validate: check returned name similarity to avoid false matches
            similarity = _name_similarity(name_en, returned_name)
            if similarity < 0.2:
                print(
                    f"          ⚠️  Low confidence (sim={similarity:.2f}): "
                    f"expected '{name_en}', got '{returned_name}' — manual review recommended"
                )

            if place_id:
                updated["google_place_id"] = place_id
            if lat is not None and lng is not None:
                updated["coordinates"] = {"lat": float(lat), "lng": float(lng)}

            status_parts = []
            if place_id:
                status_parts.append(f"id={place_id[:20]}")
            if lat is not None:
                status_parts.append(f"📍{lat:.4f},{lng:.4f}")
            if similarity < 0.2:
                status_parts.append("⚠️LOW_CONF")

            print(f"          ✅ {' | '.join(status_parts)}")

        except Exception as e:
            print(f"          ❌ Error: {type(e).__name__}: {e}")

        resolved.append(updated)
        time.sleep(0.25)

    resolved_count = sum(1 for p in resolved if p.get("google_place_id"))
    print(f"\n   Resolution complete: {resolved_count}/{total} places have google_place_id")
    return resolved


# ─────────────────────────── ChromaDB Seeding ────────────────────────────────

def seed_chromadb(places: list[dict], chroma_dir: Path, openai_api_key: str) -> int:
    """Build ChromaDB collection from places list. Stores only static metadata."""
    print(f"\n📚 Seeding ChromaDB...")
    print(f"   Chroma dir: {chroma_dir}")

    try:
        import chromadb
        from openai import OpenAI
    except ImportError as e:
        print(f"❌ Missing dependency: {e}")
        print("   Run: pip install chromadb openai")
        return 0

    chroma_dir.mkdir(parents=True, exist_ok=True)

    client = chromadb.PersistentClient(
        path=str(chroma_dir),
    )

    try:
        client.delete_collection("riyadh_attractions")
        print("   Deleted existing ChromaDB collection")
    except Exception:
        pass

    collection = client.get_or_create_collection(
        name="riyadh_attractions",
        metadata={"hnsw:space": "cosine"},
        embedding_function=None,
    )

    print(f"   Preparing {len(places)} place documents...")

    oai = OpenAI(api_key=openai_api_key)

    documents = []
    metadatas = []
    ids = []

    for place in places:
        text = (
            f"{place.get('name_en', '')} {place.get('name_ar', '')} "
            f"{place.get('category', '')} "
            f"{place.get('description_en', '')} "
            f"{place.get('description_ar', '')} "
            f"{' '.join(place.get('tags', []))}"
        ).strip()

        doc_id = place.get("id", f"place_{len(ids)}")
        coords = place.get("coordinates", {})

        # Static metadata only — no rating, price, or opening_hours
        meta = {
            "id": doc_id,
            "name_en": place.get("name_en", "")[:200],
            "name_ar": place.get("name_ar", "")[:200],
            "category": place.get("category", ""),
            "lat": float(coords.get("lat", 0.0)),
            "lng": float(coords.get("lng", 0.0)),
            "is_outdoor": bool(place.get("is_outdoor", False)),
            "kid_friendly": bool(place.get("kid_friendly", True)),
            "wheelchair_accessible": bool(place.get("wheelchair_accessible", False)),
            "tags": ",".join(place.get("tags", [])),
            "google_place_id": place.get("google_place_id", "") or "",
            "source": place.get("source", "روح السعودية")[:200],
            "address": place.get("address", "")[:300],
            "description_ar": place.get("description_ar", "")[:500],
            "description_en": place.get("description_en", "")[:500],
        }

        documents.append(text[:2000])
        metadatas.append(meta)
        ids.append(doc_id)

    print(f"   Embedding {len(documents)} documents with text-embedding-3-small...")
    all_embeddings = []
    batch_size = 50
    for i in range(0, len(documents), batch_size):
        batch = documents[i: i + batch_size]
        try:
            resp = oai.embeddings.create(model="text-embedding-3-small", input=batch)
            all_embeddings.extend([e.embedding for e in resp.data])
            print(f"   Embedded batch {i // batch_size + 1}/{(len(documents) + batch_size - 1) // batch_size}")
        except Exception as e:
            print(f"❌ Embedding error for batch starting at {i}: {e}")
            return 0

    collection.upsert(
        ids=ids,
        documents=documents,
        embeddings=all_embeddings,
        metadatas=metadatas,
    )

    count = collection.count()
    print(f"✅ ChromaDB seeded with {count} places")
    return count


# ─────────────────────────── SQLite Seeding ──────────────────────────────────

def seed_sqlite(places: list[dict], db_path: Path) -> int:
    """Build SQLite database from places list. Stores only static fields."""
    print(f"\n🗄️  Seeding SQLite...")
    print(f"   DB path: {db_path}")

    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()

    # Schema contains only static fields.
    # Dynamic fields (opening_hours, rating, price_level) are fetched live at runtime.
    cur.executescript("""
        DROP TABLE IF EXISTS attractions;

        CREATE TABLE attractions (
            id TEXT PRIMARY KEY,
            name_en TEXT NOT NULL,
            name_ar TEXT NOT NULL,
            category TEXT,
            description_en TEXT,
            description_ar TEXT,
            address TEXT,
            lat REAL DEFAULT 0,
            lng REAL DEFAULT 0,
            is_outdoor INTEGER DEFAULT 0,
            kid_friendly INTEGER DEFAULT 1,
            wheelchair_accessible INTEGER DEFAULT 0,
            tags TEXT,
            google_place_id TEXT,
            source TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_category ON attractions(category);
        CREATE INDEX IF NOT EXISTS idx_is_outdoor ON attractions(is_outdoor);
        CREATE INDEX IF NOT EXISTS idx_kid_friendly ON attractions(kid_friendly);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_google_place_id ON attractions(google_place_id)
            WHERE google_place_id IS NOT NULL AND google_place_id != '';
    """)

    for place in places:
        coords = place.get("coordinates", {})

        cur.execute("""
            INSERT OR REPLACE INTO attractions (
                id, name_en, name_ar, category, description_en, description_ar,
                address, lat, lng, is_outdoor, kid_friendly, wheelchair_accessible,
                tags, google_place_id, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            place.get("id"),
            place.get("name_en", ""),
            place.get("name_ar", ""),
            place.get("category", ""),
            place.get("description_en", ""),
            place.get("description_ar", ""),
            place.get("address", ""),
            float(coords.get("lat", 0.0)),
            float(coords.get("lng", 0.0)),
            1 if place.get("is_outdoor") else 0,
            1 if place.get("kid_friendly") else 0,
            1 if place.get("wheelchair_accessible") else 0,
            ",".join(place.get("tags", [])),
            place.get("google_place_id") or None,
            place.get("source", "روح السعودية"),
        ))

    conn.commit()
    count = cur.execute("SELECT COUNT(*) FROM attractions").fetchone()[0]
    conn.close()

    print(f"✅ SQLite seeded with {count} places at {db_path}")
    return count


# ─────────────────────────── Main ────────────────────────────────────────────

def main():
    print("═" * 65)
    print("🧭 NavAgent | نافِذ — Database Seeding Script")
    print("═" * 65)

    load_env()

    openai_key = os.getenv("OPENAI_API_KEY", "")
    if not openai_key:
        print("\n❌ ERROR: OPENAI_API_KEY not set.")
        sys.exit(1)

    google_key = os.getenv("GOOGLE_MAPS_API_KEY", "")
    if not google_key:
        print("\n⚠️  GOOGLE_MAPS_API_KEY not set — skipping Place ID resolution.")
        print("   Places will be seeded without coordinates or google_place_id.")

    json_path = Path(__file__).parent / "riyadh_attractions.json"
    if not json_path.exists():
        print(f"\n❌ ERROR: {json_path} not found.")
        sys.exit(1)

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    places = data.get("places", [])
    print(f"\n📋 Loaded {len(places)} places from {json_path.name}")

    data_dir = Path(__file__).parent
    chroma_dir = data_dir / "chroma"
    sqlite_db = data_dir / "riyadh_attractions.db"

    # Step 1: Resolve google_place_id and coordinates from Google Places API
    if google_key:
        places = resolve_place_ids(places, google_key)
        # Save resolved IDs back to JSON so future re-seeds skip API calls
        data["places"] = places
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        resolved = sum(1 for p in places if p.get("google_place_id"))
        print(f"\n💾 Saved resolved data back to {json_path.name} ({resolved}/{len(places)} have place_id)")
    else:
        print("\n⏭️  Skipping Place ID resolution (no GOOGLE_MAPS_API_KEY)")

    # Step 2: Seed ChromaDB
    chroma_count = seed_chromadb(places, chroma_dir, openai_key)

    # Step 3: Seed SQLite
    sqlite_count = seed_sqlite(places, sqlite_db)

    print("\n" + "═" * 65)
    if chroma_count > 0 and sqlite_count > 0:
        print(f"✅ SUCCESS! Database seeded:")
        print(f"   ChromaDB: {chroma_count} places  →  {chroma_dir}")
        print(f"   SQLite:   {sqlite_count} places  →  {sqlite_db}")
        resolved = sum(1 for p in places if p.get("google_place_id"))
        print(f"   Place IDs: {resolved}/{len(places)} resolved")
        print("\n🚀 Ready to run NavAgent! Execute:")
        print("   streamlit run run.py")
    else:
        print("⚠️  Seeding partially failed. Check errors above.")
    print("═" * 65)


if __name__ == "__main__":
    main()
