"""
NavAgent core Pydantic models.
Every factual claim presented to users must be backed by a VerifiedResult.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


# ─────────────────────────── Evidence / Verification ───────────────────────────

SourceType = Literal[
    "google_places",
    "google_distance_matrix",
    "openweather",
    "local_db",          # static JSON / SQLite
    "webook",
    "chromadb_rag",
]

Confidence = Literal["Verified", "PartiallyVerified", "Unverified"]


class VerifiedResult(BaseModel):
    """
    Wraps every piece of data shown to users.
    If a claim has no VerifiedResult, it must NOT be shown.
    """
    data: Any
    source: str                              # Human-readable source label
    source_type: SourceType
    verified_at: datetime = Field(default_factory=datetime.utcnow)
    confidence: float = Field(ge=0.0, le=1.0)  # 0.0 – 1.0
    is_real_time: bool = False               # True = live API, False = static DB
    cache_expires_at: Optional[datetime] = None
    url: Optional[str] = None
    note: Optional[str] = None


class Evidence(BaseModel):
    source_type: SourceType
    source_id: str
    retrieved_at: str          # ISO UTC string
    url: Optional[str] = None
    note: Optional[str] = None

    def to_verified_result(self, data: Any, confidence: float = 0.9) -> VerifiedResult:
        return VerifiedResult(
            data=data,
            source=self.source_type,
            source_type=self.source_type,
            verified_at=datetime.utcnow(),
            confidence=confidence,
            is_real_time=self.source_type not in ("local_db", "chromadb_rag"),
            url=self.url,
            note=self.note,
        )


# ──────────────────────────── Tool Call Logging ─────────────────────────────────

class ToolCallLog(BaseModel):
    tool_name: str
    args: dict[str, Any]
    status: Literal["ok", "error"]
    latency_ms: int
    retrieved_at: str          # ISO UTC
    error_type: Optional[str] = None
    error_msg: Optional[str] = None
    evidence: Optional[Evidence] = None


# ─────────────────────────────── Place / POI ────────────────────────────────────

class Coordinates(BaseModel):
    lat: float
    lng: float


class PriceRange(BaseModel):
    min: float = 0
    max: float = 0
    currency: str = "SAR"


class Place(BaseModel):
    """A verified Riyadh attraction from the local database."""
    id: str
    name_ar: str
    name_en: str
    category: str
    description_ar: str
    description_en: str
    address: str
    coordinates: Coordinates
    opening_hours: dict[str, str] = Field(default_factory=dict)
    price_range: PriceRange = Field(default_factory=PriceRange)
    average_duration_minutes: int = 90
    tags: List[str] = Field(default_factory=list)
    google_place_id: Optional[str] = None
    source: str = "روح السعودية / Visit Saudi"
    last_verified: str = "2025-01-01"
    webook_url: Optional[str] = None
    is_outdoor: bool = False
    kid_friendly: bool = True
    wheelchair_accessible: bool = False
    similarity_score: Optional[float] = None   # from RAG retrieval


# ──────────────────────────── Candidate POI (runtime) ───────────────────────────

class CandidatePOI(BaseModel):
    poi_id: str
    name: str
    name_ar: str = ""
    lat: float
    lon: float
    category: str
    neighborhood: Optional[str] = None
    kid_friendly: Optional[bool] = None
    is_outdoor: Optional[bool] = None
    price_level: Optional[int] = None
    website: Optional[str] = None
    google_maps_url: Optional[str] = None
    source: str = "local_db"              # "local_db" or "google_places"
    description_ar: str = ""
    description_en: str = ""
    average_duration_minutes: int = 90
    tags: List[str] = Field(default_factory=list)
    similarity_score: Optional[float] = None   # from RAG cosine similarity
    google_rating: Optional[float] = None      # 0–5 star rating from Google
    google_place_id: Optional[str] = None      # real Google Place ID for API calls
    opening_hours_dict: Dict[str, str] = Field(default_factory=dict)  # {day: "HH:MM-HH:MM"}
    price_range_min: float = 0.0               # from local DB price_range.min
    price_range_max: float = 0.0               # from local DB price_range.max


# ─────────────────────────── Transit / Itinerary ────────────────────────────────

class TransitInfo(BaseModel):
    mode: str
    minutes: int
    distance_km: float
    evidence: Optional[Evidence] = None


class ItineraryItem(BaseModel):
    item_id: str
    day: str
    date: str
    start_time: str
    end_time: str

    poi_id: str
    activity: str
    description_ar: str
    description_en: str = ""

    location_name: str
    location_name_ar: str = ""
    neighborhood: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    google_maps_url: Optional[str] = None

    transit: Optional[TransitInfo] = None
    opening_hours_text: Optional[str] = None
    weather_note_ar: Optional[str] = None
    cost_note_ar: Optional[str] = None

    evidence: List[Evidence] = Field(default_factory=list)
    last_verified_at: str = ""
    confidence: Confidence = "PartiallyVerified"

    day_theme_ar: str = ""   # e.g. "التراث والتاريخ"
    day_theme_en: str = ""   # e.g. "Heritage & History"

    google_rating: Optional[float] = None   # 0–5 from Google Places

    alternatives_ar: List[str] = Field(default_factory=list)
    webook_url: Optional[str] = None
    ticket_available: Optional[bool] = None
    ticket_price_sar: Optional[float] = None


class Itinerary(BaseModel):
    session_id: str
    trace_id: str
    date: str
    days: int = 1
    items: List[ItineraryItem] = Field(default_factory=list)
    total_cost_sar: Optional[float] = None
    total_distance_km: Optional[float] = None
    total_travel_minutes: Optional[int] = None
    verified_fact_count: int = 0
    violations: List[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)


# ─────────────────────────── User Request / Preferences ─────────────────────────

TripStyle = Literal["Economy", "Mid", "Luxury", "AgentDecides"]
TransportPref = Literal["car", "uber", "walk", "metro", "agent_decides"]

class UserPreferences(BaseModel):
    session_id: str
    language: Literal["ar", "en"] = "ar"
    budget_sar: int = 500
    preferred_categories: List[str] = Field(default_factory=list)
    visited_places: List[str] = Field(default_factory=list)  # place IDs
    travel_style: str = "family"
    kids: bool = False
    wheelchair: bool = False
    food_prefs: List[str] = Field(default_factory=lambda: ["halal"])


class UserRequest(BaseModel):
    city: str = "Riyadh"
    start_date: str
    days: int = 1
    budget_sar: int = 500
    style: TripStyle = "Mid"
    interests: List[str] = Field(default_factory=list)

    wake_time: str = "09:00"
    sleep_time: str = "23:00"
    walking_level: Literal["low", "medium", "high"] = "medium"
    kids: bool = False
    wheelchair: bool = False
    num_people: int = 1
    transport_pref: TransportPref = "agent_decides"
    food_prefs: List[str] = Field(default_factory=lambda: ["halal"])
    language: Literal["ar", "en"] = "ar"
    custom_note: Optional[str] = None


# ─────────────────────────── Reflection / Fix Suggestions ───────────────────────

class FixSuggestion(BaseModel):
    severity: Literal["low", "medium", "high"]
    category: Literal[
        "missing_evidence", "time_conflict", "hours_mismatch",
        "weather_mismatch", "distance_overflow", "budget_unclear",
        "ux_improvement", "other",
    ]
    message_ar: str
    message_en: str = ""
    affected_items: List[str] = Field(default_factory=list)


# ─────────────────────────── Webook Event ───────────────────────────────────────

class WebookEvent(BaseModel):
    event_id: str
    name_ar: str
    name_en: str
    venue: str                              # location_name
    start_date: str                         # "YYYY-MM-DD"
    end_date: str                           # "YYYY-MM-DD"
    start_time: Optional[str] = None        # e.g. "4:00 PM"
    end_time: Optional[str] = None          # e.g. "12:45 AM"
    price_sar: Optional[float] = None
    price_note: Optional[str] = None
    is_free: bool = False
    description_en: str = ""
    description_ar: str = ""
    availability: Literal["available", "sold_out", "at_gates"] = "available"
    booking_url: str
    enjoy_url: Optional[str] = None
    google_maps_url: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    children_allowed: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    scraped_at: str
    image_url: Optional[str] = None
    relevance_score: float = 0.0


# ─────────────────────────── Evaluation ─────────────────────────────────────────

class PlanEvaluation(BaseModel):
    session_id: str
    total_facts_presented: int = 0
    total_facts_verified: int = 0
    verification_rate: float = 0.0
    plan_coherence_score: float = 0.0
    user_preference_alignment: float = 0.0
    budget_compliance: bool = True
    time_feasibility: bool = True
    total_planning_time_seconds: float = 0.0
    api_calls_made: int = 0
    tools_invoked: List[str] = Field(default_factory=list)
    replanning_triggered: int = 0
    verification_failures: int = 0
    hallucination_attempts_blocked: int = 0
    evaluated_at: datetime = Field(default_factory=datetime.utcnow)
