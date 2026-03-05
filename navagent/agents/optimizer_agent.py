"""
Optimizer Agent — builds the final itinerary using LLM + real travel times.
Supports multi-day plans, 3-tier cost estimation, and per-person cost breakdown.
"""
from __future__ import annotations

import asyncio
import logging
import urllib.parse
from datetime import date, timedelta
from collections import Counter
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from navagent.core.errors import PolicyViolation
from navagent.core.models import (
    CandidatePOI,
    Evidence,
    ItineraryItem,
    ToolCallLog,
    TransitInfo,
)
from navagent.core.state import NavState
from navagent.core.timeutil import utc_now_iso
from navagent.tools.maps_tool import MapsDistanceTool

logger = logging.getLogger("navagent.agents.optimizer")

# Per-person cost applies to these categories
PER_PERSON_CATS = {"restaurants", "cafes", "food", "entertainment", "adventure"}
FREE_TAGS = {"free", "مجاني", "public", "park"}

# Day themes — cycles if user requests more days than themes
DAY_THEMES = [
    {"ar": "التراث والتاريخ",      "en": "Heritage & History",      "cats": ["heritage", "culture"]},
    {"ar": "شمال الرياض العصري",   "en": "Modern North Riyadh",     "cats": ["shopping", "restaurants"]},
    {"ar": "حي الترفيه والمرح",    "en": "Entertainment District",  "cats": ["entertainment"]},
    {"ar": "الطبيعة والمتنزهات",   "en": "Parks & Nature",          "cats": ["outdoor"]},
    {"ar": "التسوق والمطاعم",      "en": "Shopping & Dining",       "cats": ["shopping", "cafes"]},
    {"ar": "الفن والثقافة",        "en": "Culture & Arts",          "cats": ["culture"]},
    {"ar": "المناطق السياحية",     "en": "Tourist Highlights",      "cats": ["heritage", "entertainment"]},
]


# ─────────────────────────── LLM Schema ──────────────────────────────────────

class LLMPlannedItem(BaseModel):
    poi_id: str
    start_time: str
    end_time: str
    description_ar: str = Field(
        description="Short attractive Arabic description — NO prices, distances, or exact hours"
    )
    description_en: str = Field(default="", description="English summary — no factual claims")
    alternative_poi_ids: List[str] = Field(default_factory=list)


class LLMPlan(BaseModel):
    items: List[LLMPlannedItem]
    day_theme_ar: str = Field(
        default="",
        description=(
            "Arabic theme name for this day based on the actual selected places. "
            "Examples: 'التراث والتاريخ', 'التسوق والمطاعم', 'الطبيعة والهواء الطلق', "
            "'ترفيه وفعاليات', 'الفن والثقافة', 'يوم متنوع'. "
            "Must reflect the actual categories of selected places."
        ),
    )
    day_theme_en: str = Field(
        default="",
        description="English theme name matching day_theme_ar.",
    )


# ─────────────────────────── Helper Functions ─────────────────────────────────

def _add_hours(base_time: str, hours: int, minutes: int = 0) -> str:
    try:
        h, m = map(int, base_time.split(":"))
        total_min = h * 60 + m + hours * 60 + minutes
        return f"{(total_min // 60) % 24:02d}:{total_min % 60:02d}"
    except Exception:
        return "12:00"


def _get_hours_text(
    verified_facts: Dict, poi_id: str, opening_hours_dict: Optional[Dict] = None
) -> str:
    """Return opening hours from verified facts, then local DB, then fallback."""
    f = verified_facts.get(f"hours:{poi_id}") or {}
    wd = f.get("weekday_descriptions") or []
    if wd:
        return " | ".join(wd[:2])
    ht = f.get("hours_text", "")
    if ht and ht != "يُرجى التحقق من المكان مباشرة":
        return ht
    # Local DB opening hours
    if opening_hours_dict:
        parts = [f"{d}: {h}" for d, h in list(opening_hours_dict.items())[:3] if h]
        if parts:
            return " | ".join(parts)
    return "يُرجى التحقق من المكان مباشرة"


def _get_evidence(verified_facts: Dict, poi_id: str) -> Optional[Evidence]:
    f = verified_facts.get(f"hours:{poi_id}") or {}
    raw_ev = f.get("evidence")
    if raw_ev:
        try:
            return Evidence(**raw_ev)
        except Exception:
            pass
    return None


def _enforce_no_new_facts(text: str) -> None:
    if not text:
        return
    lowered = text.lower()
    forbidden = [
        ("sar" in lowered or "ريال" in text, "Price claim in LLM description"),
        ("km" in lowered or "كم" in text, "Distance claim in LLM description"),
        (
            ":" in text
            and any(x in lowered for x in ["am", "pm", "صباحًا", "مساءً", "صباح", "مساء"])
            and any(ch.isdigit() for ch in text),
            "Time claim in LLM description",
        ),
    ]
    for condition, message in forbidden:
        if condition:
            raise PolicyViolation(message)


def _build_cost_note(c: CandidatePOI, num_people: int) -> Optional[str]:
    """
    3-tier cost estimation — always labelled, never shown as verified fact.
    Tier 1: Google price_level  → 'تقديري بناءً على Google'
    Tier 2: Local DB price_range → 'تقديري بناءً على قاعدة البيانات المحلية'
    Tier 3: Free heuristic      → 'مجاني ✅ متحقق'
    """
    is_per_person = c.category in PER_PERSON_CATS

    # Tier 1
    if c.price_level is not None:
        if c.price_level == 0:
            return "مجاني ✅ متحقق"
        sar_ranges = {1: "٢٠–٥٠", 2: "٥٠–١٥٠", 3: "١٥٠–٣٠٠", 4: "٣٠٠+"}
        r = sar_ranges.get(c.price_level, "غير محدد")
        label = "تقديري بناءً على Google"
        if is_per_person and num_people > 1:
            return f"{label}: {r} ريال × {num_people} أشخاص"
        return f"{label}: {r} ريال"

    # Tier 2
    if c.price_range_max > 0:
        r = f"{int(c.price_range_min)}–{int(c.price_range_max)}"
        label = "تقديري بناءً على قاعدة البيانات المحلية"
        if is_per_person and num_people > 1:
            return f"{label}: {r} ريال × {num_people} أشخاص"
        return f"{label}: {r} ريال"

    # Tier 3
    if c.category in {"outdoor"} or any(t in FREE_TAGS for t in (c.tags or [])):
        return "مجاني ✅ متحقق"

    return None


def _make_maps_url(name: str, name_ar: str) -> str:
    """Build a Google Maps search URL using the place name only — no place_id."""
    q = urllib.parse.quote_plus(f"{name_ar or name} Riyadh Saudi Arabia")
    return f"https://www.google.com/maps/search/?api=1&query={q}"


# ─────────────────────────── Main Node ───────────────────────────────────────

async def optimizer_node(
    state: NavState,
    maps_tool: MapsDistanceTool,
    llm,
) -> dict:
    """
    LangGraph node: route_optimizer
    Builds a full multi-day itinerary, ensuring no place repeats across days.
    """
    req = state.get("user_request")
    candidates: List[CandidatePOI] = state.get("candidates") or []
    verified_facts: Dict[str, Any] = state.get("verified_facts") or {}
    tool_logs: List[ToolCallLog] = list(state.get("tool_logs") or [])

    if not candidates:
        return {"error_message": "لا توجد أماكن لبناء الجدول.", "current_node": "route_optimizer"}

    req_days = getattr(req, "days", 1)
    req_style = getattr(req, "style", "Mid")
    req_kids = getattr(req, "kids", False)
    req_transport = getattr(req, "transport_pref", "car")
    req_budget = getattr(req, "budget_sar", 500)
    req_date = getattr(req, "start_date", str(date.today()))
    req_wake = getattr(req, "wake_time", "09:00")
    req_sleep = getattr(req, "sleep_time", "22:00")
    req_interests = getattr(req, "interests", [])
    req_custom = getattr(req, "custom_note", "") or ""
    num_people = getattr(req, "num_people", 1)

    weather_facts = verified_facts.get(f"weather:{req_date}", {})
    outdoor_ok = weather_facts.get("outdoor_ok", True)
    w_summary = weather_facts.get("summary", "")

    # ── Pre-filter candidates ─────────────────────────────────────────────────
    verified_cands = [c for c in candidates if verified_facts.get(f"hours:{c.poi_id}")]
    if not verified_cands:
        verified_cands = candidates[:]

    if req_kids:
        vc_kids = [c for c in verified_cands if c.kid_friendly is not False]
        if len(vc_kids) >= 4:
            verified_cands = vc_kids

    if not outdoor_ok:
        vc_indoor = [c for c in verified_cands if not c.is_outdoor]
        if len(vc_indoor) >= 4:
            verified_cands = vc_indoor

    def make_slots(wake: str) -> List[Dict]:
        return [
            {"start": wake,                    "end": _add_hours(wake, 2)},
            {"start": _add_hours(wake, 2, 30), "end": _add_hours(wake, 4, 30)},
            {"start": "13:00",                 "end": "15:00"},
            {"start": "16:00",                 "end": "18:00"},
            {"start": "19:00",                 "end": _add_hours("19:00", 2)},
        ]

    # ── Multi-day loop ────────────────────────────────────────────────────────
    all_itinerary: List[ItineraryItem] = []
    used_ids: set = set()
    total_dist = 0.0
    total_travel_min = 0
    hallucination_blocked = state.get("hallucination_blocked_count") or 0
    start_date_obj = date.fromisoformat(req_date) if req_date else date.today()

    for day_num in range(1, req_days + 1):
        theme = DAY_THEMES[(day_num - 1) % len(DAY_THEMES)]
        day_date = str(start_date_obj + timedelta(days=day_num - 1))
        slots = make_slots(req_wake)

        # Candidates not yet used in previous days
        available = [c for c in verified_cands if c.poi_id not in used_ids]
        if not available:
            logger.warning(f"Day {day_num}: no unused candidates — stopping")
            break

        # Prefer theme-matching categories for variety
        themed = [c for c in available if c.category in theme["cats"]]
        other = [c for c in available if c.category not in theme["cats"]]
        day_pool = (themed + other)[:15]

        # ── LLM: select & order 4–5 places ───────────────────────────────────
        cands_payload = []
        for c in day_pool:
            hours_text = _get_hours_text(verified_facts, c.poi_id, c.opening_hours_dict)
            cands_payload.append({
                "poi_id": c.poi_id,
                "name_ar": c.name_ar or c.name,
                "name_en": c.name,
                "category": c.category,
                "is_outdoor": bool(c.is_outdoor),
                "kid_friendly": c.kid_friendly,
                "price_level": c.price_level,
                "google_rating": c.google_rating,
                "duration_min": c.average_duration_minutes,
                "tags": c.tags[:5],
                "hours_text": hours_text,
            })

        developer_msg = (
            f"أنت وكيل تخطيط مسارات سياحية في الرياض — اليوم {day_num} من {req_days}.\n"
            "اختر 4-5 أماكن مناسبة تناسب اهتمامات المستخدم، ورتبها جغرافياً لتقليل التنقل.\n"
            "قيود صارمة:\n"
            "- اختر فقط أماكن تطابق اهتمامات المستخدم المذكورة\n"
            "- ممنوع ذكر أسعار، مسافات، أو ساعات عمل محددة في الأوصاف\n"
            "- اختر فقط poi_ids من القائمة المعطاة\n"
            "- بعد الاختيار: أنتج day_theme_ar و day_theme_en يعكسان فعلياً "
            "تصنيفات الأماكن المختارة (مثال: إذا اخترت مطاعم ومراكز تسوق → 'التسوق والمطاعم'، "
            "إذا اخترت حدائق وأماكن خارجية → 'الطبيعة والهواء الطلق'، "
            "إذا اخترت ترفيه وفعاليات → 'ترفيه وفعاليات'، "
            "إذا كان مزيجاً → 'يوم متنوع')\n"
            "- أخرج JSON صالح فقط"
        )
        user_msg = (
            f"قيود المستخدم:\n"
            f"- الميزانية: {req_budget} ريال | الأشخاص: {num_people}\n"
            f"- الاهتمامات المطلوبة (التزم بها): {', '.join(req_interests) or 'عام'} | نمط: {req_style}\n"
            f"- أطفال: {'نعم' if req_kids else 'لا'} | الطقس: {w_summary or 'غير محدد'}\n"
            f"- فترة اليوم: {req_wake} – {req_sleep}\n"
            f"- ملاحظة: {req_custom}\n\n"
            f"الأماكن المتاحة لليوم {day_num}: {cands_payload}\n\n"
            f"الفترات الزمنية: {slots}\n\n"
            "أخرج JSON يحتوي على: items (مع poi_id, start_time, end_time, "
            "description_ar, description_en, alternative_poi_ids), "
            "day_theme_ar, day_theme_en"
        )

        try:
            plan: LLMPlan = llm.generate_structured(
                LLMPlan, developer_msg, user_msg, use_cheap_model=True
            )
            allowed_ids = {c["poi_id"] for c in cands_payload}
            cat_count: Dict[str, int] = {}  # enforce ≤2 same category per day
            id_to_pool = {c.poi_id: c for c in day_pool}
            valid_items = []
            for item in plan.items:
                if item.poi_id not in allowed_ids:
                    logger.warning(f"Day {day_num}: unknown poi_id {item.poi_id} — skipping")
                    hallucination_blocked += 1
                    continue
                # Category diversity: skip if same category already appears twice
                pool_cand = id_to_pool.get(item.poi_id)
                if pool_cand:
                    cat = pool_cand.category or ""
                    if cat_count.get(cat, 0) >= 2:
                        logger.debug(f"Day {day_num}: category diversity skip — {cat}")
                        continue
                    cat_count[cat] = cat_count.get(cat, 0) + 1
                try:
                    _enforce_no_new_facts(item.description_ar)
                    _enforce_no_new_facts(item.description_en)
                except PolicyViolation as e:
                    logger.warning(f"Day {day_num}: hallucination blocked — {e}")
                    hallucination_blocked += 1
                    item.description_ar = "مكان موصى به في الرياض"
                    item.description_en = "Recommended place in Riyadh"
                valid_items.append(item)
            plan.items = valid_items

        except Exception as e:
            logger.error(f"Optimizer LLM failed for day {day_num}: {e} — using top candidates")
            plan = LLMPlan(
                items=[
                    LLMPlannedItem(
                        poi_id=day_pool[i].poi_id,
                        start_time=slots[i]["start"],
                        end_time=slots[i]["end"],
                        description_ar=f"زيارة {day_pool[i].name_ar or day_pool[i].name}",
                        description_en=f"Visit {day_pool[i].name}",
                    )
                    for i in range(min(4, len(day_pool), len(slots)))
                ],
                day_theme_ar=theme["ar"],
                day_theme_en=theme["en"],
            )

        # ── Build lookup map (needed by theme detection AND item building) ─────
        by_id = {c.poi_id: c for c in day_pool}

        # ── Determine day theme from LLM output or actual categories ─────────
        llm_theme_ar = (plan.day_theme_ar or "").strip()
        llm_theme_en = (plan.day_theme_en or "").strip()
        if not llm_theme_ar:
            # Deterministic fallback: count categories of selected items
            selected_cats = [
                by_id[it.poi_id].category
                for it in plan.items
                if it.poi_id in by_id
            ]
            cat_counts = Counter(selected_cats)
            top2 = [cat for cat, _ in cat_counts.most_common(2)]
            _THEME_MAP = {
                frozenset(["heritage", "culture"]): ("التراث والثقافة", "Heritage & Culture"),
                frozenset(["heritage"]):            ("التراث والتاريخ", "Heritage & History"),
                frozenset(["culture"]):             ("الفن والثقافة", "Culture & Arts"),
                frozenset(["shopping", "restaurants"]): ("التسوق والمطاعم", "Shopping & Dining"),
                frozenset(["shopping", "cafes"]):   ("التسوق والمقاهي", "Shopping & Cafes"),
                frozenset(["shopping"]):            ("التسوق", "Shopping"),
                frozenset(["restaurants", "cafes"]): ("المطاعم والمقاهي", "Dining & Cafes"),
                frozenset(["restaurants"]):         ("المطاعم", "Dining"),
                frozenset(["outdoor"]):             ("الطبيعة والهواء الطلق", "Parks & Nature"),
                frozenset(["outdoor", "heritage"]): ("الطبيعة والتراث", "Nature & Heritage"),
                frozenset(["entertainment"]):       ("ترفيه وفعاليات", "Entertainment"),
                frozenset(["entertainment", "shopping"]): ("ترفيه وتسوق", "Entertainment & Shopping"),
            }
            key = frozenset(top2)
            if key in _THEME_MAP:
                llm_theme_ar, llm_theme_en = _THEME_MAP[key]
            elif len(top2) >= 2:
                llm_theme_ar, llm_theme_en = "يوم متنوع", "Mixed Day"
            else:
                # Last fallback: use original cycling theme
                llm_theme_ar = theme["ar"]
                llm_theme_en = theme["en"]

        # ── Build ItineraryItems for this day ─────────────────────────────────
        # First pass: collect valid (item, candidate) pairs in plan order.
        ordered_items = [
            (item, by_id[item.poi_id])
            for item in plan.items
            if item.poi_id in by_id
        ]

        # Pre-fetch all N-1 leg distances in parallel.
        # Only legs where both endpoints have coordinates get a real API call;
        # legs missing coords are tracked by absence from leg_dist.
        legs_with_coords = [
            (i, ordered_items[i][1], ordered_items[i + 1][1])
            for i in range(len(ordered_items) - 1)
            if (ordered_items[i][1].lat and ordered_items[i][1].lon
                and ordered_items[i + 1][1].lat and ordered_items[i + 1][1].lon)
        ]
        dist_coroutines = [
            maps_tool.get_distance(
                origin_lat=orig.lat,
                origin_lon=orig.lon,
                dest_lat=dest.lat,
                dest_lon=dest.lon,
                mode=req_transport,
            )
            for _, orig, dest in legs_with_coords
        ]
        dist_fetched = await asyncio.gather(*dist_coroutines, return_exceptions=True)

        # Map leg index → fetch result so the item loop can look it up by position.
        leg_dist: Dict[int, Any] = {
            leg_idx: dist_fetched[j]
            for j, (leg_idx, _, _) in enumerate(legs_with_coords)
        }

        # Second pass: build ItineraryItems using pre-fetched distances (no awaits).
        for idx, (item, c) in enumerate(ordered_items):
            used_ids.add(c.poi_id)

            # Transit from previous stop — result already in leg_dist
            transit = None
            if idx > 0:
                leg = leg_dist.get(idx - 1)
                if leg is None:
                    pass  # missing coords for this leg — no transit info
                elif isinstance(leg, Exception):
                    logger.warning(f"Distance fetch failed ({c.poi_id}): {leg}")
                else:
                    vr, dist_log = leg
                    tool_logs.append(dist_log)
                    if vr.data:
                        d = vr.data
                        transit = TransitInfo(
                            mode=req_transport if req_transport != "agent_decides" else "car",
                            minutes=d.get("minutes", 0),
                            distance_km=d.get("distance_km", 0),
                            evidence=Evidence(
                                source_type="google_distance_matrix",
                                source_id=f"dm:{c.poi_id}",
                                retrieved_at=utc_now_iso(),
                            ),
                        )
                        total_dist += d.get("distance_km", 0)
                        total_travel_min += d.get("minutes", 0)

            # Evidence
            evidence_list: List[Evidence] = []
            if ev := _get_evidence(verified_facts, c.poi_id):
                evidence_list.append(ev)
            w_fact = verified_facts.get(f"weather:{req_date}", {})
            if w_fact.get("evidence"):
                try:
                    evidence_list.append(Evidence(**w_fact["evidence"]))
                except Exception:
                    pass
            if transit and transit.evidence:
                evidence_list.append(transit.evidence)

            hours_text = _get_hours_text(verified_facts, c.poi_id, c.opening_hours_dict)
            cost_note = _build_cost_note(c, num_people)
            weather_note = f"الطقس (متحقق): {w_summary}" if w_summary else None
            maps_url = _make_maps_url(c.name, c.name_ar or "")

            confidence = (
                "Verified"
                if any(e.source_type == "google_places" for e in evidence_list)
                else "PartiallyVerified"
            )

            print(f"[OPTIMIZER] {c.name} rating passed: {c.google_rating}")
            all_itinerary.append(ItineraryItem(
                item_id=f"day{day_num}_{idx + 1}",
                day=f"Day {day_num}",
                date=day_date,
                start_time=item.start_time,
                end_time=item.end_time,
                poi_id=c.poi_id,
                activity=c.name,
                description_ar=item.description_ar,
                description_en=item.description_en,
                location_name=c.name,
                location_name_ar=c.name_ar or c.name,
                neighborhood=c.neighborhood,
                lat=c.lat,
                lon=c.lon,
                google_maps_url=maps_url,
                transit=transit,
                opening_hours_text=hours_text,
                weather_note_ar=weather_note,
                cost_note_ar=cost_note,
                evidence=evidence_list,
                last_verified_at=utc_now_iso(),
                confidence=confidence,
                day_theme_ar=llm_theme_ar,
                day_theme_en=llm_theme_en,
                google_rating=c.google_rating,
                alternatives_ar=[
                    f"بديل: {by_id[aid].name_ar or by_id[aid].name}"
                    for aid in (item.alternative_poi_ids or [])[:2]
                    if aid in by_id
                ],
            ))

    if not all_itinerary:
        return {
            "error_message": "فشل بناء الجدول — لم يتم اختيار أي مكان.",
            "current_node": "route_optimizer",
        }

    return {
        "itinerary": all_itinerary,
        "tool_logs": tool_logs,
        "total_distance_km": round(total_dist, 2),
        "total_travel_minutes": total_travel_min,
        "hallucination_blocked_count": hallucination_blocked,
        "current_node": "route_optimizer",
    }
