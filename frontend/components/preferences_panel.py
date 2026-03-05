"""
Preferences panel — user input form for trip planning.
Bilingual (AR/EN). Returns a UserRequest object.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

import streamlit as st

from navagent.core.models import UserRequest

STRINGS = {
    "ar": {
        "panel_title": "🗓️ تفضيلاتك للرحلة",
        "date": "تاريخ الرحلة",
        "days": "عدد الأيام",
        "budget": "الميزانية الإجمالية (ريال سعودي)",
        "style": "نمط الرحلة",
        "interests": "اهتماماتك",
        "transport": "وسيلة التنقل المفضلة",
        "kids": "مع أطفال؟",
        "wheelchair": "يُراعى إمكانية الوصول للمعاقين؟",
        "wake": "وقت البداية",
        "sleep": "وقت الانتهاء",
        "note": "ملاحظة إضافية (اختياري)",
        "note_placeholder": "مثال: أفضل الأماكن الهادئة، أو تجنب الأماكن المزدحمة...",
        "plan_btn": "🗺️ ابدأ التخطيط!",
        "styles": {
            "Economy": "🪙 اقتصادي",
            "Mid": "⭐ متوسط",
            "Luxury": "💎 فاخر",
            "AgentDecides": "🤖 يختار الوكيل",
        },
        "transports": {
            "car": "🚗 سيارة",
            "uber": "🚕 أوبر / تاكسي",
            "walk": "🚶 مشياً",
            "metro": "🚇 مترو",
            "agent_decides": "🤖 يختار الوكيل",
        },
        "interest_options": [
            ("heritage", "🏛️ تراث وتاريخ"),
            ("restaurants", "🍽️ مطاعم ومقاهي"),
            ("outdoor", "🌿 حدائق وطبيعة"),
            ("entertainment", "🎭 ترفيه وفعاليات"),
            ("shopping", "🛍️ تسوق"),
            ("culture", "🎨 ثقافة وفنون"),
            ("adventure", "🏕️ مغامرة"),
        ],
        "num_people": "عدد الأشخاص",
    },
    "en": {
        "panel_title": "🗓️ Your Trip Preferences",
        "date": "Trip Date",
        "days": "Number of Days",
        "budget": "Total Budget (SAR)",
        "style": "Trip Style",
        "interests": "Your Interests",
        "transport": "Preferred Transport",
        "kids": "Traveling with Kids?",
        "wheelchair": "Wheelchair Accessibility Needed?",
        "wake": "Start Time",
        "sleep": "End Time",
        "note": "Additional Note (Optional)",
        "note_placeholder": "E.g., prefer quiet places, avoid crowded venues...",
        "plan_btn": "🗺️ Start Planning!",
        "styles": {
            "Economy": "🪙 Economy",
            "Mid": "⭐ Mid-range",
            "Luxury": "💎 Luxury",
            "AgentDecides": "🤖 Agent Decides",
        },
        "transports": {
            "car": "🚗 Car",
            "uber": "🚕 Uber / Taxi",
            "walk": "🚶 Walking",
            "metro": "🚇 Metro",
            "agent_decides": "🤖 Agent Decides",
        },
        "interest_options": [
            ("heritage", "🏛️ Heritage & History"),
            ("restaurants", "🍽️ Restaurants & Cafes"),
            ("outdoor", "🌿 Parks & Nature"),
            ("entertainment", "🎭 Entertainment & Events"),
            ("shopping", "🛍️ Shopping"),
            ("culture", "🎨 Culture & Arts"),
            ("adventure", "🏕️ Adventure"),
        ],
        "num_people": "Number of People",
    },
}


def render_preferences_panel(lang: str = "ar") -> Optional[UserRequest]:
    """
    Render the preferences panel.
    Returns a UserRequest if the user clicks the plan button, else None.
    """
    t = STRINGS.get(lang, STRINGS["ar"])

    # Read pre-fill values set by the history "Replan" buttons
    _pf: Dict[str, Any] = st.session_state.get("_prefill") or {}

    with st.sidebar:
        st.markdown(
            f'<h2 style="color:rgba(255,255,255,0.95);font-size:1.1rem;">{t["panel_title"]}</h2>',
            unsafe_allow_html=True,
        )

        # Date picker
        min_date = date.today()
        max_date = date.today() + timedelta(days=365)
        selected_date = st.date_input(
            t["date"],
            value=date.today() + timedelta(days=1),
            min_value=min_date,
            max_value=max_date,
        )

        # Days
        days = st.slider(t["days"], min_value=1, max_value=14, value=_pf.get("num_days", 1))

        # Budget
        budget = st.slider(
            t["budget"], min_value=50, max_value=50000,
            value=_pf.get("budget_sar", 500), step=250,
        )

        # Number of people
        num_people = st.slider(t["num_people"], min_value=1, max_value=10, value=_pf.get("num_people", 1))

        # Trip style
        style_options = list(t["styles"].keys())
        style_labels = [t["styles"][s] for s in style_options]
        _default_style = _pf.get("style", "Mid")
        _style_default_idx = style_options.index(_default_style) if _default_style in style_options else 1
        style_idx = st.selectbox(
            t["style"],
            options=range(len(style_options)),
            format_func=lambda i: style_labels[i],
            index=_style_default_idx,
        )
        selected_style = style_options[style_idx]

        # Interests — pre-fill checked boxes from history
        interest_options = t["interest_options"]
        _pf_interests: List[str] = _pf.get("interests") or []
        selected_interests = []
        st.markdown(
            f'<p style="color:rgba(255,255,255,0.85);font-size:0.9rem;margin-bottom:4px;">{t["interests"]}</p>',
            unsafe_allow_html=True,
        )
        cols = st.columns(2)
        for i, (slug, label) in enumerate(interest_options):
            with cols[i % 2]:
                default_checked = slug in _pf_interests
                if st.checkbox(label, key=f"interest_{slug}", value=default_checked):
                    selected_interests.append(slug)

        # Transport
        transport_options = list(t["transports"].keys())
        transport_labels = [t["transports"][s] for s in transport_options]
        _default_transport = _pf.get("transport", "car")
        _transport_default_idx = (
            transport_options.index(_default_transport)
            if _default_transport in transport_options else 0
        )
        transport_idx = st.selectbox(
            t["transport"],
            options=range(len(transport_options)),
            format_func=lambda i: transport_labels[i],
            index=_transport_default_idx,
        )
        selected_transport = transport_options[transport_idx]

        # Checkboxes
        kids = st.checkbox(t["kids"])
        wheelchair = st.checkbox(t["wheelchair"])

        # Time range
        wake_time = st.select_slider(
            t["wake"],
            options=[f"{h:02d}:00" for h in range(6, 14)],
            value="09:00",
        )
        sleep_time = st.select_slider(
            t["sleep"],
            options=[f"{h:02d}:00" for h in range(18, 25)],
            value="22:00",
        )

        # Custom note
        custom_note = st.text_area(
            t["note"],
            placeholder=t["note_placeholder"],
            height=80,
        )

        st.markdown("---")

        # Plan button
        clicked = st.button(t["plan_btn"], type="primary", use_container_width=True)
        if clicked:
            # Clear pre-fill after it has been applied
            st.session_state.pop("_prefill", None)
            return UserRequest(
                city="Riyadh",
                start_date=str(selected_date),
                days=days,
                budget_sar=budget,
                style=selected_style,
                interests=selected_interests if selected_interests else ["heritage", "restaurants"],
                wake_time=wake_time,
                sleep_time=sleep_time,
                walking_level="medium",
                kids=kids,
                wheelchair=wheelchair,
                num_people=num_people,
                transport_pref=selected_transport,
                food_prefs=["halal"],
                language=lang,
                custom_note=custom_note or None,
            )

        # ── Previous Plans History ─────────────────────────────────────────────
        try:
            from navagent.memory.long_term import get_long_term_memory
            _ltm = get_long_term_memory()
            _session_id = st.session_state.get("session_id", "")
            _plans = _ltm.get_confirmed_plans(_session_id, limit=5) if _session_id else []
        except Exception:
            _plans = []

        _history_label = "📋 خططك السابقة" if lang == "ar" else "📋 Your Previous Plans"
        with st.expander(_history_label, expanded=False):
            if not _plans:
                _empty_msg = "لا توجد خطط محفوظة بعد. أكّد خطتك لحفظها هنا." if lang == "ar" else "No saved plans yet. Confirm a plan to save it here."
                st.caption(_empty_msg)
            for _plan in _plans:
                _trip_date = _plan.get("trip_date", "")
                _num_days = _plan.get("num_days", 1)
                _budget_val = _plan.get("budget_sar", "")
                _days_word = "أيام" if lang == "ar" else "days"
                _caption = f"🗓️ {_trip_date} — {_num_days} {_days_word}"
                if _budget_val:
                    _caption += f" — {_budget_val} {'ريال' if lang == 'ar' else 'SAR'}"
                st.markdown(f"**{_caption}**")

                # Show first 4 stop names
                try:
                    _summary = json.loads(_plan.get("itinerary_summary_json") or "[]")
                except Exception:
                    _summary = []
                _stop_names = [s.get("name_ar", "") for s in _summary[:4]]
                _stop_str = " • ".join(filter(None, _stop_names))
                if _stop_str:
                    st.caption(_stop_str)

                _btn_label = (
                    "🔄 أعد التخطيط بنفس التفضيلات" if lang == "ar"
                    else "🔄 Replan with these preferences"
                )
                _btn_key = f"replan_hist_{_plan.get('id', '')}"
                if st.button(_btn_label, key=_btn_key, type="primary", use_container_width=True):
                    try:
                        _interests_val = json.loads(_plan.get("interests_json") or "[]")
                    except Exception:
                        _interests_val = []
                    st.session_state["_prefill"] = {
                        "budget_sar": _plan.get("budget_sar", 500),
                        "num_days": _plan.get("num_days", 1),
                        "num_people": _plan.get("num_people", 1),
                        "style": _plan.get("travel_style", "Mid"),
                        "interests": _interests_val,
                        "transport": _plan.get("transport", "agent_decides"),
                    }
                    st.rerun()
                st.markdown("---")

    return None
