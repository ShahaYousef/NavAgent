"""
ChromaDB RAG tool — semantic search over local Riyadh attractions database.
Embeds place descriptions using OpenAI text-embedding-3-small.
Returns top-K semantically relevant places with similarity scores.

Static metadata only is stored in ChromaDB. Dynamic data (rating, price_level,
opening_hours) is always fetched live from Google Places API at runtime.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.parse as _up
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from navagent.core.errors import NavAgentError
from navagent.core.models import CandidatePOI, Evidence, Place, ToolCallLog, VerifiedResult
from navagent.core.timeutil import utc_now_iso

logger = logging.getLogger("navagent.tools.rag")

COLLECTION_NAME = "riyadh_attractions"
GOOGLE_MAPS_PLACE_URL = "https://www.google.com/maps/place/?q=place_id:{place_id}"


class RAGTool:
    """
    Semantic search over the local Riyadh attractions database.
    Uses ChromaDB + OpenAI embeddings.
    """

    def __init__(
        self,
        chroma_dir: str | Path,
        openai_api_key: str,
        embedding_model: str = "text-embedding-3-small",
        top_k: int = 20,
    ):
        self.chroma_dir = str(chroma_dir)
        self.openai_api_key = openai_api_key
        self.embedding_model = embedding_model
        self.top_k = top_k
        self._client = None
        self._collection = None
        self._initialized = False

    def initialize(self) -> None:
        """Initialize ChromaDB client and collection. Call before first use."""
        if self._initialized:
            return
        try:
            import chromadb

            self._client = chromadb.PersistentClient(
                path=self.chroma_dir,
            )
            self._collection = self._client.get_or_create_collection(
                name=COLLECTION_NAME,
                embedding_function=None,
            )
            count = self._collection.count()
            logger.info(f"ChromaDB initialized. Collection '{COLLECTION_NAME}' has {count} documents.")
            self._initialized = True
        except ImportError:
            raise NavAgentError("chromadb not installed. Run: pip install chromadb")
        except Exception as e:
            raise NavAgentError(f"ChromaDB initialization failed: {e}")

    def is_populated(self) -> bool:
        """Check if the collection has documents."""
        if not self._initialized:
            self.initialize()
        return self._collection is not None and self._collection.count() > 0

    def seed_from_json(self, json_path: str | Path) -> int:
        """
        Seed ChromaDB from the local attractions JSON file.
        Stores only static metadata (no rating, price, or opening_hours).
        Returns number of documents added.
        """
        if not self._initialized:
            self.initialize()

        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        places = data.get("places", [])
        if not places:
            raise NavAgentError("No places found in JSON file")

        from openai import OpenAI
        oai = OpenAI(api_key=self.openai_api_key)

        documents = []
        metadatas = []
        ids = []

        for place in places:
            text = (
                f"{place.get('name_en', '')} {place.get('name_ar', '')} "
                f"{place.get('category', '')} "
                f"{place.get('description_en', '')} "
                f"{' '.join(place.get('tags', []))}"
            ).strip()

            doc_id = place.get("id", f"place_{len(ids)}")
            coords = place.get("coordinates", {})

            # Static metadata only — dynamic data is fetched at runtime
            meta = {
                "id": doc_id,
                "name_en": place.get("name_en", ""),
                "name_ar": place.get("name_ar", ""),
                "category": place.get("category", ""),
                "lat": float(coords.get("lat", 0.0)),
                "lng": float(coords.get("lng", 0.0)),
                "is_outdoor": bool(place.get("is_outdoor", False)),
                "kid_friendly": bool(place.get("kid_friendly", True)),
                "wheelchair_accessible": bool(place.get("wheelchair_accessible", False)),
                "tags": ",".join(place.get("tags", [])),
                "google_place_id": place.get("google_place_id", "") or "",
                "source": place.get("source", "روح السعودية"),
                "address": place.get("address", ""),
                "description_ar": place.get("description_ar", ""),
                "description_en": place.get("description_en", ""),
            }

            documents.append(text)
            metadatas.append(meta)
            ids.append(doc_id)

        batch_size = 50
        all_embeddings = []
        for i in range(0, len(documents), batch_size):
            batch = documents[i : i + batch_size]
            resp = oai.embeddings.create(model=self.embedding_model, input=batch)
            all_embeddings.extend([e.embedding for e in resp.data])

        self._collection.upsert(
            ids=ids,
            documents=documents,
            embeddings=all_embeddings,
            metadatas=metadatas,
        )
        count = self._collection.count()
        logger.info(f"Seeded {count} places into ChromaDB collection '{COLLECTION_NAME}'")
        return count

    async def search(
        self,
        query: str,
        category_filter: Optional[str] = None,
        outdoor_filter: Optional[bool] = None,
        kid_friendly_filter: Optional[bool] = None,
        top_k: Optional[int] = None,
    ) -> Tuple[VerifiedResult, ToolCallLog]:
        """
        Semantic search over the local attractions database.
        Returns (VerifiedResult with list of CandidatePOI, ToolCallLog).
        """
        if not self._initialized:
            self.initialize()

        k = top_k or self.top_k

        t0 = time.time()
        try:
            results = await self._query(query, category_filter, outdoor_filter, kid_friendly_filter, k)
            latency = int((time.time() - t0) * 1000)

            evidence = Evidence(
                source_type="chromadb_rag",
                source_id=f"rag:{COLLECTION_NAME}:{query[:40]}",
                retrieved_at=utc_now_iso(),
                note=f"Top-{k} semantic search | {len(results)} results",
            )
            log = ToolCallLog(
                tool_name="rag_search",
                args={"query": query, "k": k},
                status="ok",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=results,
                source="قاعدة بيانات الرياض المحلية | Local Riyadh Database (روح السعودية)",
                source_type="chromadb_rag",
                verified_at=datetime.now(timezone.utc),
                confidence=0.85,
                is_real_time=False,
                url=None,
            )
            return vr, log

        except Exception as e:
            latency = int((time.time() - t0) * 1000)
            logger.error(f"RAGTool search error: {e}")
            log = ToolCallLog(
                tool_name="rag_search",
                args={"query": query, "k": k},
                status="error",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                error_type=type(e).__name__,
                error_msg=str(e)[:200],
            )
            vr = VerifiedResult(
                data=[],
                source="Local DB (failed)",
                source_type="chromadb_rag",
                verified_at=datetime.now(timezone.utc),
                confidence=0.0,
                is_real_time=False,
            )
            return vr, log

    async def _query(
        self,
        query: str,
        category_filter: Optional[str],
        outdoor_filter: Optional[bool],
        kid_friendly_filter: Optional[bool],
        k: int,
    ) -> List[CandidatePOI]:
        from openai import AsyncOpenAI
        oai = AsyncOpenAI(api_key=self.openai_api_key)

        resp = await oai.embeddings.create(model=self.embedding_model, input=[query])
        q_embedding = resp.data[0].embedding

        where_conditions = []
        if category_filter:
            where_conditions.append({"category": {"$eq": category_filter}})
        if outdoor_filter is not None:
            where_conditions.append({"is_outdoor": {"$eq": outdoor_filter}})
        if kid_friendly_filter is True:
            where_conditions.append({"kid_friendly": {"$eq": True}})

        where = None
        if len(where_conditions) == 1:
            where = where_conditions[0]
        elif len(where_conditions) > 1:
            where = {"$and": where_conditions}

        query_kwargs: Dict[str, Any] = {
            "query_embeddings": [q_embedding],
            "n_results": min(k, max(1, self._collection.count())),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            query_kwargs["where"] = where

        results = self._collection.query(**query_kwargs)

        candidates = []
        for i, meta in enumerate(results["metadatas"][0]):
            distance = results["distances"][0][i]
            similarity = 1.0 - distance  # cosine: 0 = identical

            # Build Google Maps URL — prefer place_id link (stable), fall back to name search
            gplace_id = meta.get("google_place_id") or ""
            if gplace_id:
                maps_url = GOOGLE_MAPS_PLACE_URL.format(place_id=gplace_id)
            else:
                name_for_url = meta.get("name_ar") or meta.get("name_en", "")
                maps_url = (
                    "https://www.google.com/maps/search/?api=1&query="
                    + _up.quote_plus(f"{name_for_url} Riyadh Saudi Arabia")
                )

            poi = CandidatePOI(
                poi_id=meta.get("id", f"local_{i}"),
                name=meta.get("name_en", ""),
                name_ar=meta.get("name_ar", ""),
                lat=float(meta.get("lat", 0)),
                lon=float(meta.get("lng", 0)),
                category=meta.get("category", ""),
                is_outdoor=bool(meta.get("is_outdoor", False)),
                kid_friendly=bool(meta.get("kid_friendly", True)),
                price_level=None,  # fetched live at runtime
                source="local_db",
                description_ar=meta.get("description_ar", ""),
                description_en=meta.get("description_en", ""),
                tags=meta.get("tags", "").split(",") if meta.get("tags") else [],
                google_maps_url=maps_url,
                similarity_score=round(similarity, 4),
                google_place_id=gplace_id or None,
                # google_rating and opening_hours_dict are not stored — fetched live
            )
            candidates.append(poi)

        # Sort by semantic similarity descending
        candidates.sort(key=lambda c: c.similarity_score or 0, reverse=True)
        return candidates

    def get_all_places(self) -> List[Dict]:
        """Return all places from the collection (for browsing)."""
        if not self._initialized:
            self.initialize()
        if not self._collection:
            return []
        results = self._collection.get(include=["metadatas"])
        return results.get("metadatas", [])
