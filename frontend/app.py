"""
NavAgent | نافِذ — Main Streamlit Application
Bilingual (Arabic / English) travel planning UI for Riyadh.
"""
from __future__ import annotations

import asyncio
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import streamlit as st

# ─── Path Setup ───────────────────────────────────────────────────────────────
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


# ─── Page Config ──────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="NavAgent | نافِذ",
    page_icon="🧭",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ─── Load CSS ─────────────────────────────────────────────────────────────────
css_path = project_root / "frontend" / "styles" / "custom.css"
if css_path.exists():
    with open(css_path, encoding="utf-8") as f:
        st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)


# ─── Session State Init ────────────────────────────────────────────────────────
def init_session():
    defaults = {
        "lang": "ar",
        "session_id": str(uuid.uuid4()),
        "planning_state": None,
        "last_request": None,
        "planning_log": [],
        "show_map": False,
        "user_approved": None,
        "chat_history": [],
        "error_message": None,
        "is_planning": False,
        "_pending_modification": None,
        "accepted_event_ids": set(),
        "dismissed_event_ids": set(),
        "_accepted_event_dates": {},
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


init_session()
lang = st.session_state.lang


# ─── i18n ─────────────────────────────────────────────────────────────────────
I18N = {
    "ar": {
        "title": "نافِذ",
        "subtitle": "🧭 NavAgent | نافِذ",
        "tagline": "خطط أقل، اكتشف أكثر",
        "tagline_en": "Plan Less. Discover More.",
        "welcome_title": "مرحباً بك في نافِذ",
        "welcome_desc": "نظام تخطيط رحلات ذكي للرياض مدعوم بالذكاء الاصطناعي. كل حقيقة تُعرض عليك مُتحقَّق منها عبر مصادر حية.",
        "lang_toggle": "🌐 English",
        "planning": "⏳ جارٍ التخطيط...",
        "step_planner": "🔍 جارٍ تحليل تفضيلاتك...",
        "step_research": "📍 جارٍ البحث عن الأماكن المناسبة...",
        "step_verify": "✅ جارٍ التحقق من البيانات...",
        "step_weather": "🌤️ التحقق من الطقس...",
        "step_route": "🗺️ جارٍ بناء الخطة النهائية...",
        "step_budget": "💰 التحقق من الميزانية...",
        "step_events": "🎟️ البحث عن الفعاليات...",
        "step_reflect": "🔎 مراجعة الخطة...",
        "step_done": "✨ اكتملت خطتك!",
        "approve_title": "هل تريد تأكيد هذه الخطة؟",
        "btn_approve": "✅ تأكيد الخطة",
        "btn_modify": "✏️ طلب تعديل",
        "btn_regenerate": "🔄 إعادة التخطيط",
        "modify_placeholder": "اكتب تعديلاتك هنا... مثال: أضف مطعماً بعد الزيارة الثانية",
        "tab_itinerary": "📋 الخطة",
        "tab_map": "🗺️ الخريطة",
        "tab_evaluation": "📊 التقييم",
        "tab_chat": "💬 المحادثة",
        "violations_title": "⚠️ ملاحظات على الخطة",
        "hallucination_blocked": "🛡️ محاولات اختلاق مسدودة",
        "verification_rate": "معدل التحقق",
        "api_calls": "استدعاءات API",
        "planning_time": "وقت التخطيط",
        "chat_placeholder": "اكتب سؤالاً أو طلب تعديل...",
        "chat_send": "إرسال",
        "error_config": "⚠️ لم يتم تكوين مفاتيح API. يرجى نسخ .env.example إلى .env وملء المفاتيح.",
        "no_plan_yet": "لا توجد خطة بعد. استخدم الشريط الجانبي لبدء التخطيط.",
        "seed_warning": "⚠️ قاعدة البيانات المحلية فارغة. شغّل: `python data/seed_database.py` أولاً.",
        "plan_complete": "✅ تم إنشاء خطتك!",
    },
    "en": {
        "title": "NavAgent",
        "subtitle": "🧭 NavAgent | نافِذ",
        "tagline": "Plan Less. Discover More.",
        "tagline_en": "خطط أقل، اكتشف أكثر",
        "welcome_title": "Welcome to NavAgent",
        "welcome_desc": "AI-powered travel planning system for Riyadh. Every fact presented to you is verified via live sources.",
        "lang_toggle": "🌐 العربية",
        "planning": "⏳ Planning...",
        "step_planner": "🧠 Analyzing your request...",
        "step_research": "🔍 Searching for places...",
        "step_verify": "✅ Verifying opening hours...",
        "step_weather": "🌤️ Checking weather...",
        "step_route": "🗺️ Optimizing route...",
        "step_budget": "💰 Checking budget...",
        "step_events": "🎟️ Finding events...",
        "step_reflect": "🔎 Reviewing plan...",
        "step_done": "✅ Plan ready!",
        "approve_title": "Would you like to confirm this plan?",
        "btn_approve": "✅ Confirm Plan",
        "btn_modify": "✏️ Request Modification",
        "btn_regenerate": "🔄 Regenerate Plan",
        "modify_placeholder": "Describe your modification... E.g., add a restaurant after stop 2",
        "tab_itinerary": "📋 Itinerary",
        "tab_map": "🗺️ Map",
        "tab_evaluation": "📊 Evaluation",
        "tab_chat": "💬 Chat",
        "violations_title": "⚠️ Plan Notes",
        "hallucination_blocked": "🛡️ Hallucinations Blocked",
        "verification_rate": "Verification Rate",
        "api_calls": "API Calls",
        "planning_time": "Planning Time",
        "chat_placeholder": "Type a question or modification request...",
        "chat_send": "Send",
        "error_config": "⚠️ API keys not configured. Please copy .env.example to .env and fill in your keys.",
        "no_plan_yet": "No plan yet. Use the sidebar to start planning.",
        "seed_warning": "⚠️ Local database is empty. Run: `python data/seed_database.py` first.",
        "plan_complete": "✅ Your plan is ready!",
    },
}

t = I18N.get(lang, I18N["ar"])
is_rtl = lang == "ar"


# ─── Header ───────────────────────────────────────────────────────────────────
col_logo, col_lang = st.columns([5, 1])
with col_logo:
    st.markdown(
        f"""
        <div style="background:linear-gradient(135deg,#0A1628 0%,#132040 100%);
                    color:white;padding:1.25rem 1.5rem;border-radius:16px;
                    margin-bottom:1rem;position:relative;overflow:hidden;">
            <div style="position:absolute;top:0;right:0;width:200px;height:200px;
                        background:radial-gradient(circle,rgba(201,168,76,0.15) 0%,transparent 70%);"></div>
            <div style="font-size:1.8rem;font-weight:900;color:white;">
                🧭 NavAgent <span style="color:#E8C97A;">| نافِذ</span>
            </div>
            <div style="font-size:0.9rem;color:rgba(255,255,255,0.85);margin-top:2px;">
                {t['tagline']} &nbsp;|&nbsp; <span style="opacity:0.75;">{t['tagline_en']}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

with col_lang:
    if st.button(t["lang_toggle"], use_container_width=True):
        st.session_state.lang = "en" if lang == "ar" else "ar"
        st.rerun()


# ─── Sidebar (Preferences Panel) ─────────────────────────────────────────────
from frontend.components.preferences_panel import render_preferences_panel

user_request = render_preferences_panel(lang)


# ─── Main Content Area ────────────────────────────────────────────────────────

# Check if settings are available
settings_ok = True
try:
    from navagent.core.config import get_settings
    settings = get_settings()
except Exception as e:
    settings_ok = False
    st.error(t["error_config"])
    st.code(str(e))
    st.stop()


# Check if database is seeded
try:
    from navagent.core.config import get_settings
    s = get_settings()
    from navagent.tools.rag_tool import RAGTool
    rag = RAGTool(chroma_dir=s.chroma_dir, openai_api_key=s.openai_api_key)
    rag.initialize()
    if not rag.is_populated():
        st.warning(t["seed_warning"])
except Exception:
    pass


# ─── Helper Functions (must be defined before the display blocks below) ────────

def _verify_new_place_sync(location_name: str, google_maps_api_key: str) -> Optional[dict]:
    """
    Verify a place name exists via Google Places Text Search (synchronous).
    Returns a dict with google_place_id, lat, lng, display_name — or None if not found.
    """
    import httpx
    url = "https://places.googleapis.com/v1/places:searchText"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": google_maps_api_key,
        "X-Goog-FieldMask": "places.id,places.displayName,places.location,places.rating",
    }
    body = {"textQuery": f"{location_name}, Riyadh, Saudi Arabia", "languageCode": "ar"}
    try:
        resp = httpx.post(url, json=body, headers=headers, timeout=8)
        places = resp.json().get("places", [])
        if places:
            p = places[0]
            return {
                "google_place_id": p.get("id", ""),
                "display_name": p.get("displayName", {}).get("text", location_name),
                "lat": p.get("location", {}).get("latitude"),
                "lng": p.get("location", {}).get("longitude"),
                "rating": p.get("rating"),
            }
    except Exception:
        pass
    return None


def apply_modification(
    current_itinerary: list,
    user_instruction: str,
    openai_api_key: str,
    model: str = "gpt-4o",
    google_maps_api_key: str = "",
) -> list:
    """
    Directly modify the itinerary via LLM.
    Any newly added places (poi_id not in original) are verified via Google Places
    before being inserted. Unverified places are rejected with a warning.
    """
    import json
    from openai import OpenAI
    from navagent.core.models import Evidence, ItineraryItem
    from navagent.core.timeutil import utc_now_iso

    if not current_itinerary:
        return current_itinerary

    raw_items = []
    for item in current_itinerary:
        if hasattr(item, "model_dump"):
            raw_items.append(item.model_dump(mode="json"))
        elif isinstance(item, dict):
            raw_items.append(item)

    # Map item_id → original object for fallback
    original_by_id = {}
    original_poi_ids: set = set()
    for raw, item in zip(raw_items, current_itinerary):
        original_by_id[raw.get("item_id", "")] = item
        original_poi_ids.add(raw.get("poi_id", ""))

    # Also collect known poi_ids from existing candidates
    _state = st.session_state.get("planning_state") or {}
    for c in (_state.get("candidates") or []):
        pid = c.poi_id if hasattr(c, "poi_id") else (c.get("poi_id", "") if isinstance(c, dict) else "")
        if pid:
            original_poi_ids.add(pid)

    client = OpenAI(api_key=openai_api_key)
    system_prompt = (
        "You are a travel plan editor for Riyadh, Saudi Arabia.\n"
        "The user has an existing itinerary and wants ONE specific change.\n"
        "IMPORTANT: You may ONLY add places that are REAL, VERIFIED locations in Riyadh.\n"
        "For any new place you add, use its EXACT official name as it appears in Google Maps.\n"
        "Apply ONLY the requested change. Preserve every field in unchanged stops.\n"
        "Return the COMPLETE modified itinerary as JSON: {\"items\": [...]}\n"
        "Required fields per item: item_id, day, date, start_time, end_time, poi_id, "
        "activity, description_ar, location_name, location_name_ar, confidence.\n"
        "confidence must be exactly one of: Verified, PartiallyVerified, Unverified.\n"
        "Return valid JSON only — no markdown, no commentary."
    )
    user_prompt = (
        f"Current itinerary:\n{json.dumps(raw_items, ensure_ascii=False, indent=2)}\n\n"
        f"Modification request: {user_instruction}\n\n"
        'Return: {"items": [<complete modified itinerary>]}'
    )

    try:
        resp = client.chat.completions.create(
            model=model,
            temperature=0.1,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
        )
        content = resp.choices[0].message.content or "{}"
        parsed = json.loads(content)
        items_raw = parsed.get("items", [])

        result = []
        rejected_names = []
        for raw in items_raw:
            orig = original_by_id.get(raw.get("item_id", ""))
            safe = {k: v for k, v in raw.items() if k not in ("evidence", "transit")}
            try:
                item = ItineraryItem.model_validate(safe)
            except Exception:
                if orig:
                    result.append(orig)
                continue

            if orig:
                # Existing item — restore evidence/transit, keep as-is
                item = item.model_copy(update={"evidence": orig.evidence, "transit": orig.transit})
                result.append(item)
            elif item.poi_id in original_poi_ids:
                # poi_id existed in original candidates (known verified place)
                result.append(item)
            else:
                # NEW place — must verify via Google Places before accepting
                if google_maps_api_key:
                    verified = _verify_new_place_sync(item.location_name, google_maps_api_key)
                else:
                    verified = None

                if verified:
                    maps_url = (
                        f"https://www.google.com/maps/search/?api=1&query={verified['lat']},{verified['lng']}"
                        if verified.get("lat") else None
                    )
                    item = item.model_copy(update={
                        "confidence": "PartiallyVerified",
                        "location_name": verified["display_name"] or item.location_name,
                        "lat": verified.get("lat"),
                        "lon": verified.get("lng"),
                        "google_maps_url": maps_url,
                        "google_rating": verified.get("rating"),
                        "evidence": [Evidence(
                            source_type="google_places",
                            source_id=verified["google_place_id"],
                            retrieved_at=utc_now_iso(),
                            note="تم التحقق عبر Google Places أثناء التعديل",
                        )],
                    })
                    result.append(item)
                else:
                    # Place not found — reject it, warn user
                    rejected_names.append(item.location_name)

        if rejected_names:
            lang = st.session_state.get("lang", "ar")
            if lang == "ar":
                st.warning(
                    f"⚠️ تعذّر التحقق من الأماكن التالية ولم تُضف للخطة: "
                    f"**{', '.join(rejected_names)}**. "
                    "يُرجى طلب مكان آخر معروف في الرياض."
                )
            else:
                st.warning(
                    f"⚠️ The following places could not be verified and were NOT added: "
                    f"**{', '.join(rejected_names)}**. Please request a different known place in Riyadh."
                )

        return result if result else current_itinerary
    except Exception as e:
        st.error(f"❌ فشل التعديل: {str(e)[:200]}")
        return current_itinerary


def _save_to_long_term_memory(state: dict, session_id: str) -> None:
    """Persist a confirmed plan and update user preferences in SQLite."""
    try:
        from navagent.memory.long_term import get_long_term_memory
        ltm = get_long_term_memory()
        req = state.get("user_request")
        itinerary = state.get("itinerary") or []

        plan_data = {
            "confirmed_at": datetime.now().isoformat(),
            "trip_date": getattr(req, "start_date", ""),
            "num_days": getattr(req, "days", 1),
            "budget_sar": getattr(req, "budget_sar", 500),
            "num_people": getattr(req, "num_people", 1),
            "travel_style": getattr(req, "style", "Mid"),
            "interests": getattr(req, "interests", []) or [],
            "transport": getattr(req, "transport_pref", "agent_decides"),
            "itinerary_summary": [
                {
                    "day": getattr(item, "day", ""),
                    "name_ar": getattr(item, "location_name_ar", "") or getattr(item, "location_name", ""),
                    "category": getattr(item, "category", ""),
                }
                for item in itinerary
            ],
        }
        ltm.save_confirmed_plan(session_id, plan_data)

        if req:
            ltm.save_preferences(session_id, req)

        for item in itinerary:
            poi_id = getattr(item, "poi_id", None)
            if poi_id and not str(poi_id).startswith("event_"):
                ltm.mark_visited(session_id, poi_id)
    except Exception as _e:
        pass  # Memory errors must never break the UI


def render_evaluation_tab(state: dict, lang: str, t: dict) -> None:
    """Render the evaluation metrics tab."""
    hallucination_blocked = state.get("hallucination_blocked_count") or 0
    verification_failures = state.get("verification_failures") or 0
    tool_logs = state.get("tool_logs") or []
    elapsed = getattr(st.session_state, "planning_elapsed", 0.0)

    itinerary = state.get("itinerary") or []
    total_facts = len(itinerary) * 3
    verified_facts = sum(1 for it in itinerary if (it.get("evidence") if isinstance(it, dict) else it.evidence))
    ver_rate = verified_facts / total_facts if total_facts > 0 else 0.0

    heading = "📊 تقييم الجودة" if lang == "ar" else "📊 Quality Evaluation"
    st.markdown(f"### {heading}")

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric(
            t["hallucination_blocked"],
            hallucination_blocked,
            delta=f"-{hallucination_blocked}" if hallucination_blocked > 0 else "0",
            delta_color="inverse",
        )
    with col2:
        st.metric(t["verification_rate"], f"{ver_rate:.0%}")
    with col3:
        st.metric(t["api_calls"], len(tool_logs))
    with col4:
        st.metric(t["planning_time"], f"{elapsed:.1f}s")

    # Tool logs
    if tool_logs:
        logs_heading = "📡 سجل الأدوات" if lang == "ar" else "📡 Tool Logs"
        with st.expander(logs_heading, expanded=False):
            for log in tool_logs:
                status = log.status if hasattr(log, "status") else log.get("status", "?")
                tool = log.tool_name if hasattr(log, "tool_name") else log.get("tool_name", "?")
                latency = log.latency_ms if hasattr(log, "latency_ms") else log.get("latency_ms", 0)
                icon = "✅" if status == "ok" else "❌"
                st.markdown(f"`{icon} {tool}` — {latency}ms")


def render_chat_tab(lang: str, t: dict, itinerary: list) -> None:
    """Render the chat interface tab."""
    chat_heading = "💬 المحادثة مع نافِذ" if lang == "ar" else "💬 Chat with NavAgent"
    st.markdown(f"### {chat_heading}")

    if not st.session_state.chat_history:
        intro = (
            "مرحباً! يمكنني مساعدتك في تعديل خطتك. مثلاً: 'أضف مطعماً بعد الوجهة الثانية' أو 'ابدأ في وقت أبكر'."
            if lang == "ar"
            else "Hello! I can help you modify your plan. E.g., 'Add a restaurant after stop 2' or 'Start earlier'."
        )
        st.session_state.chat_history.append({"role": "assistant", "content": intro})

    # Display history
    for msg in st.session_state.chat_history:
        role = msg["role"]
        content = msg["content"]
        align = "flex-end" if role == "user" else "flex-start"
        bg = "linear-gradient(135deg,#0A1628,#132040)" if role == "user" else "white"
        color = "white" if role == "user" else "#1a1a1a"
        border_r = "12px 12px 2px 12px" if role == "user" else "12px 12px 12px 2px"

        st.markdown(
            f'<div style="display:flex;justify-content:{align};margin:4px 0;">'
            f'<div style="background:{bg};color:{color};padding:10px 14px;border-radius:{border_r};'
            f'max-width:80%;font-size:0.95rem;box-shadow:0 2px 8px rgba(10,22,40,0.08);">'
            f'{content}</div></div>',
            unsafe_allow_html=True,
        )

    # Input
    user_input = st.chat_input(t["chat_placeholder"])
    if user_input:
        st.session_state.chat_history.append({"role": "user", "content": user_input})

        # Queue the modification — will be applied directly via LLM (bypasses LangGraph)
        st.session_state["_pending_modification"] = user_input

        reply = (
            f"⏳ جارٍ تطبيق التعديل: \"{user_input[:60]}\""
            if lang == "ar"
            else f"⏳ Applying: \"{user_input[:60]}\""
        )
        st.session_state.chat_history.append({"role": "assistant", "content": reply})
        st.rerun()


# ─── Start Planning ────────────────────────────────────────────────────────────
if user_request is not None and not st.session_state.is_planning:
    st.session_state.last_request = user_request
    st.session_state.planning_state = None
    st.session_state.user_approved = None
    st.session_state.is_planning = True
    st.session_state.error_message = None
    st.session_state.planning_log = []
    st.session_state["_replan_instruction"] = None   # fresh plan — no instruction


# ─── Run Planning Pipeline ─────────────────────────────────────────────────────
if st.session_state.is_planning and st.session_state.last_request:
    req = st.session_state.last_request
    # Pick up any pending modification instruction
    replan_instruction: str | None = st.session_state.get("_replan_instruction")

    # Progress display
    st.markdown(f"## {t['planning']}")
    progress_bar = st.progress(0)
    status_text = st.empty()
    log_container = st.empty()

    # Map LangGraph node names → (display message, progress %)
    # Checkpoints: started=10, research=30, verify=60, optimizer=85, done=100
    _NODE_PROGRESS = {
        "input_processor":    (t["step_planner"],  10),
        "planner_agent":      (t["step_planner"],  15),
        "research_agent":     (t["step_research"], 30),
        "verifier_agent":     (t["step_verify"],   60),
        "weather_checker":    (t["step_route"],    68),
        "route_optimizer":    (t["step_route"],    85),
        "budget_validator":   (t["step_budget"],   88),
        "webook_checker":     (t["step_events"],   91),
        "reflection_agent":   (t["step_reflect"],  95),
        "replanner_agent":    (t["step_reflect"],  97),
        "hallucination_guard":(t["step_done"],     99),
        "response_formatter": (t["step_done"],    100),
    }

    try:
        from navagent.core.graph import get_nav_agent
        import threading as _threading

        nav = get_nav_agent()
        start_time = time.time()

        status_text.markdown(f"**{t['step_planner']}**")
        progress_bar.progress(10)

        # asyncio.run() blocks the script thread so Streamlit never flushes
        # intermediate st.empty() updates to the browser. Fix: run the graph
        # in a background thread. The main thread polls a shared list every
        # 0.3 s — each time.sleep() yields to Streamlit's server thread so it
        # can push the updated placeholder to the browser in real time.
        _result_box: list = []   # [NavState] or [Exception]
        _node_box:   list = [""] # [current_node_name]

        # Capture session_id in the main thread — st.session_state is not
        # accessible from background threads (Streamlit raises AttributeError).
        _session_id = st.session_state.session_id

        def _graph_worker() -> None:
            def _set_node(node: str) -> None:
                _node_box[0] = node
            try:
                import asyncio as _asyncio
                _result_box.append(_asyncio.run(nav.arun_streaming(
                    user_request=req,
                    session_id=_session_id,
                    language=lang,
                    replan_instruction=replan_instruction,
                    on_node=_set_node,
                )))
            except Exception as _exc:
                _result_box.append(_exc)

        _worker = _threading.Thread(target=_graph_worker, daemon=True)
        _worker.start()

        while _worker.is_alive():
            _node = _node_box[0]
            if _node in _NODE_PROGRESS:
                _msg, _pct = _NODE_PROGRESS[_node]
                status_text.markdown(f"**{_msg}**")
                progress_bar.progress(_pct)
            time.sleep(0.3)   # yields to Streamlit server → browser update

        _worker.join(timeout=180)

        if not _result_box:
            raise TimeoutError("Planning timed out after 3 minutes")

        result = _result_box[0]
        if isinstance(result, Exception):
            raise result

        progress_bar.progress(100)
        status_text.markdown(f"**{t['step_done']}**")

        elapsed = time.time() - start_time
        st.session_state.planning_state = result
        st.session_state.is_planning = False
        st.session_state.planning_elapsed = elapsed
        st.session_state["_replan_instruction"] = None   # clear after use

        if result.get("error_message"):
            st.session_state.error_message = result["error_message"]

    except Exception as e:
        st.session_state.is_planning = False
        st.session_state.error_message = str(e)
        status_text.error(f"❌ {str(e)[:300]}")

    st.rerun()


# ─── Display Error ─────────────────────────────────────────────────────────────
if st.session_state.error_message:
    st.error(f"❌ {st.session_state.error_message}")
    if st.button("🔄 " + ("حاول مرة أخرى" if lang == "ar" else "Try Again")):
        st.session_state.error_message = None
        st.rerun()


# ─── Apply Pending Modification ────────────────────────────────────────────────
_pending_mod = st.session_state.get("_pending_modification")
if _pending_mod and st.session_state.planning_state and not st.session_state.is_planning:
    st.session_state["_pending_modification"] = None  # clear first to prevent re-trigger
    _state = st.session_state.planning_state
    _current_itinerary = _state.get("itinerary") or []
    if _current_itinerary:
        _spin_msg = "⏳ جارٍ تطبيق التعديل..." if lang == "ar" else "⏳ Applying modification..."
        with st.spinner(_spin_msg):
            _modified = apply_modification(
                _current_itinerary, _pending_mod,
                settings.openai_api_key, settings.llm_model,
                google_maps_api_key=settings.google_maps_api_key,
            )
        if _modified:
            _new_state = dict(_state)
            _new_state["itinerary"] = _modified
            st.session_state.planning_state = _new_state
            # Update the "applying" chat message to a success confirmation
            _hist = st.session_state.chat_history
            if _hist and _hist[-1]["role"] == "assistant" and "⏳" in _hist[-1]["content"]:
                _hist[-1]["content"] = "✅ " + (
                    "تم تطبيق التعديل بنجاح!" if lang == "ar" else "Modification applied!"
                )
    st.rerun()


# ─── Display Plan ─────────────────────────────────────────────────────────────
if st.session_state.planning_state and not st.session_state.is_planning:
    state = st.session_state.planning_state
    itinerary = state.get("itinerary") or []
    webook_events = state.get("webook_events") or []
    violations = state.get("violations") or []
    evaluation = state.get("evaluation")
    total_cost = state.get("total_cost_sar") or 0.0
    total_dist = state.get("total_distance_km") or 0.0
    total_travel = state.get("total_travel_minutes") or 0

    if itinerary:
        if st.session_state.user_approved:
            _saved_msg = "👌 تم حفظ خطتك بنجاح!" if lang == "ar" else "👌 Your plan has been saved!"
            st.success(_saved_msg)
        else:
            st.success(t["plan_complete"])

        # ── Human-in-the-Loop Approval ────────────────────────────────────────
        if st.session_state.user_approved is None:
            st.markdown(f"### {t['approve_title']}")
            col_a, col_r = st.columns(2)

            with col_a:
                if st.button(t["btn_approve"], type="primary", use_container_width=True):
                    st.session_state.user_approved = True
                    _save_to_long_term_memory(state, st.session_state.session_id)
                    st.rerun()

            with col_r:
                if st.button(t["btn_regenerate"], use_container_width=True):
                    st.session_state.planning_state = None
                    st.session_state.user_approved = None
                    st.session_state.is_planning = True
                    st.rerun()

        # ── Handle accepted events → insert as itinerary items ────────────────
        _accepted_ids = st.session_state.get("accepted_event_ids") or set()
        if _accepted_ids and webook_events:
            from navagent.core.models import Evidence, ItineraryItem
            from navagent.core.timeutil import utc_now_iso
            import uuid as _uuid
            _accepted_dates = st.session_state.get("_accepted_event_dates") or {}
            _existing_poi_ids = {getattr(x, "poi_id", "") for x in itinerary}
            _current_itin = list(itinerary)
            _modified = False
            for _ev in webook_events:
                _poi_key = f"event_{_ev.event_id}"
                if _ev.event_id not in _accepted_ids or _poi_key in _existing_poi_ids:
                    continue
                _date_str = _accepted_dates.get(_ev.event_id, _ev.start_date)
                # Find day label from itinerary
                _day_label = "Day 1"
                for _x in _current_itin:
                    if getattr(_x, "date", "") == _date_str:
                        _day_label = getattr(_x, "day", _day_label)
                        break
                _cost_note = (
                    "مجاني ✅" if (_ev.is_free or _ev.price_sar == 0)
                    else (f"~{_ev.price_sar:.0f} ريال / شخص" if _ev.price_sar else None)
                )
                _ev_item = ItineraryItem(
                    item_id=f"event_{_ev.event_id}_{_uuid.uuid4().hex[:6]}",
                    day=_day_label,
                    date=_date_str or _ev.start_date,
                    start_time=_ev.start_time or "19:00",
                    end_time=_ev.end_time or "22:00",
                    poi_id=_poi_key,
                    activity=_ev.name_en or _ev.name_ar,
                    description_ar=_ev.description_ar or _ev.description_en or "",
                    description_en=_ev.description_en or "",
                    location_name=_ev.name_en or _ev.name_ar,
                    location_name_ar=_ev.name_ar or _ev.name_en,
                    lat=_ev.lat,
                    lon=_ev.lng,
                    google_maps_url=_ev.google_maps_url,
                    opening_hours_text=(
                        f"{_ev.start_time or ''} – {_ev.end_time or ''}".strip("– ") or None
                    ),
                    cost_note_ar=_cost_note,
                    evidence=[Evidence(
                        source_type="local_db",
                        source_id=_ev.event_id,
                        retrieved_at=utc_now_iso(),
                        url=_ev.booking_url or None,
                        note="فعالية مضافة يدوياً من قاعدة بيانات الفعاليات",
                    )],
                    confidence="PartiallyVerified",
                    webook_url=(_ev.booking_url if _ev.booking_url and _ev.booking_url.startswith("http") else None),
                    ticket_available=(_ev.availability == "available"),
                    ticket_price_sar=_ev.price_sar,
                )
                # Insert after the last item of that day
                _insert_idx = len(_current_itin)
                for _i, _x in enumerate(_current_itin):
                    if getattr(_x, "day", "") == _day_label:
                        _insert_idx = _i + 1
                _current_itin.insert(_insert_idx, _ev_item)
                _existing_poi_ids.add(_poi_key)
                _modified = True
            if _modified:
                _new_state = dict(state)
                _new_state["itinerary"] = _current_itin
                st.session_state.planning_state = _new_state
                itinerary = _current_itin
                state = _new_state

        # ── Tabs ──────────────────────────────────────────────────────────────
        tab_labels = [t["tab_itinerary"], t["tab_map"], t["tab_evaluation"], t["tab_chat"]]
        tabs = st.tabs(tab_labels)

        # Tab 1: Itinerary
        with tabs[0]:
            import importlib, sys as _sys
            _mod_key = "frontend.components.itinerary_display"
            if _mod_key in _sys.modules:
                importlib.reload(_sys.modules[_mod_key])
            from frontend.components.itinerary_display import render_itinerary
            _req = state.get("user_request")
            _num_people = getattr(_req, "num_people", 1) if _req else 1
            render_itinerary(
                itinerary=itinerary,
                webook_events=webook_events,
                lang=lang,
                total_cost=total_cost,
                total_distance=total_dist,
                total_travel_min=total_travel,
                num_people=_num_people,
            )

            # Violations / notes
            if violations:
                with st.expander(t["violations_title"], expanded=False):
                    for v in violations:
                        st.warning(f"• {v}")

        # Tab 2: Map
        with tabs[1]:
            from frontend.components.map_view import render_map
            render_map(itinerary=itinerary, lang=lang)

        # Tab 3: Evaluation
        with tabs[2]:
            render_evaluation_tab(state, lang, t)

        # Tab 4: Chat
        with tabs[3]:
            render_chat_tab(lang, t, itinerary)

    else:
        msg = "لم يتم إنشاء خطة. حاول مرة أخرى بتعديل التفضيلات." if lang == "ar" else "No plan generated. Try again with different preferences."
        st.warning(msg)

else:
    if not st.session_state.is_planning:
        # Welcome screen
        st.markdown(
            f"""
            <div style="text-align:center;padding:3rem 1rem;">
                <div style="font-size:4rem;margin-bottom:1rem;">🧭</div>
                <h1 style="color:#0A1628;font-size:2rem;font-weight:900;">{t['welcome_title']}</h1>
                <p style="color:#4A5568;font-size:1.1rem;max-width:600px;margin:0 auto;line-height:1.7;">
                    {t['welcome_desc']}
                </p>
                <div style="margin-top:2rem;padding:1rem;background:rgba(201,168,76,0.1);
                            border-radius:12px;border:1px solid rgba(201,168,76,0.3);
                            max-width:500px;margin:2rem auto 0;">
                    <p style="color:#7A5C1E;font-size:0.9rem;margin:0;">
                        👈 {'استخدم الشريط الجانبي لتحديد تفضيلاتك والبدء!' if lang == 'ar' else 'Use the sidebar to set your preferences and start!'}
                    </p>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Feature highlights
        st.markdown("---")
        feat_cols = st.columns(4)
        features = [
            ("🛡️", "تحقق 100%", "100% Verified", "كل حقيقة مدعومة بمصدر حي", "Every fact backed by a live source"),
            ("🗺️", "خريطة تفاعلية", "Interactive Map", "عرض مسارك على الخريطة", "See your route on the map"),
            ("🌤️", "طقس حي", "Live Weather", "تعديل تلقائي بناءً على الطقس", "Auto-adjust based on weather"),
            ("🎟️", "فعاليات Webook", "Webook Events", "فعاليات وتذاكر متوفرة", "Events & tickets availability"),
        ]
        for i, (icon, title_ar, title_en, desc_ar, desc_en) in enumerate(features):
            with feat_cols[i]:
                title = title_ar if lang == "ar" else title_en
                desc = desc_ar if lang == "ar" else desc_en
                st.markdown(
                    f"""<div style="text-align:center;padding:1rem;background:white;
                                    border-radius:12px;box-shadow:0 2px 12px rgba(10,22,40,0.06);">
                        <div style="font-size:2rem;">{icon}</div>
                        <div style="font-weight:700;color:#0A1628;margin:0.5rem 0;">{title}</div>
                        <div style="font-size:0.85rem;color:#4A5568;">{desc}</div>
                    </div>""",
                    unsafe_allow_html=True,
                )


