"""
Itinerary card renderer — beautiful bilingual display for each stop.
Shows all verified data with appropriate badges.
"""
from __future__ import annotations

from typing import List, Optional

import streamlit as st

from navagent.core.models import ItineraryItem, WebookEvent
from frontend.components.verification_badges import (
    render_confidence_indicator,
    render_evidence_section,
    render_verification_badge,
)

STRINGS = {
    "ar": {
        "time": "الوقت",
        "duration": "المدة المقترحة",
        "hours": "أوقات الدوام",
        "weather": "الطقس",
        "cost": "التكلفة",
        "transit": "التنقل من المكان السابق",
        "alt": "بدائل",
        "map_btn": "عرض على الخريطة",
        "book_btn": "احجز على Webook",
        "available": "التذاكر متوفرة",
        "verified": "متحقق",
        "partial": "متحقق جزئياً",
        "minutes": "دقيقة",
        "km": "كم",
        "day": "اليوم",
        # Events section
        "events_heading": "🎟️ فعاليات مقترحة خلال رحلتك",
        "events_subtitle": "فعاليات حقيقية متاحة في الرياض خلال فترة زيارتك — تم التحقق من توفر التذاكر",
        "event_dates": "التواريخ",
        "event_time": "أوقات الدخول",
        "event_price": "السعر",
        "event_free": "مجاني ✅",
        "event_price_total": "للشخص الواحد",
        "event_location": "الموقع",
        "avail_available": "✅ متاح للحجز",
        "avail_at_gates": "🎟️ التذاكر عند البوابة",
        "avail_sold_out": "❌ نفذت التذاكر",
        "book_now": "🎟️ احجز الآن",
        "view_map": "📍 الموقع على الخريطة",
        "no_events": "لا توجد فعاليات مطابقة خلال فترة رحلتك.",
    },
    "en": {
        "time": "Time",
        "duration": "Duration",
        "hours": "Opening Hours",
        "weather": "Weather",
        "cost": "Cost",
        "transit": "Transit from Previous Stop",
        "alt": "Alternatives",
        "map_btn": "View on Map",
        "book_btn": "Book on Webook",
        "available": "Tickets Available",
        "verified": "Verified",
        "partial": "Partially Verified",
        "minutes": "min",
        "km": "km",
        "day": "Day",
        # Events section
        "events_heading": "🎟️ Suggested Events During Your Trip",
        "events_subtitle": "Real events available in Riyadh during your visit — ticket availability verified",
        "event_dates": "Dates",
        "event_time": "Entry Hours",
        "event_price": "Price",
        "event_free": "Free ✅",
        "event_price_total": "per person",
        "event_location": "Location",
        "avail_available": "✅ Available to Book",
        "avail_at_gates": "🎟️ Tickets at the Gate",
        "avail_sold_out": "❌ Sold Out",
        "book_now": "🎟️ Book Now",
        "view_map": "📍 View Location",
        "no_events": "No matching events found during your trip dates.",
    },
}


_DAY_ORDINALS_AR = [
    "الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع",
    "الثامن", "التاسع", "العاشر", "الحادي عشر", "الثاني عشر",
    "الثالث عشر", "الرابع عشر",
]


def _render_day_header(day_num: int, theme_ar: str, theme_en: str, lang: str, is_rtl: bool) -> None:
    """Render a styled day header between days."""
    if lang == "ar":
        ordinal = _DAY_ORDINALS_AR[day_num - 1] if 0 < day_num <= len(_DAY_ORDINALS_AR) else str(day_num)
        header = f"اليوم {ordinal}"
        if theme_ar:
            header += f" — {theme_ar}"
    else:
        header = f"Day {day_num}"
        if theme_en:
            header += f" — {theme_en}"

    align = "right" if is_rtl else "left"
    st.markdown(
        f"""
        <div style="background:linear-gradient(135deg,#0A1628,#132040);
                    color:#C9A84C;border-radius:12px;padding:0.85rem 1.5rem;
                    margin:1.75rem 0 0.5rem;font-size:1.1rem;font-weight:700;
                    text-align:{align};letter-spacing:0.02em;">
            📅 {header}
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_day_summary(day_items: List, day_label: str, lang: str, is_rtl: bool) -> None:
    """Render a compact summary card at the end of each day."""
    if not day_items:
        return
    stop_count = len(day_items)
    theme_ar = getattr(day_items[0], "day_theme_ar", "") or ""
    theme_en = getattr(day_items[0], "day_theme_en", "") or ""
    theme = theme_ar if lang == "ar" else theme_en

    if lang == "ar":
        summary_text = f"📍 {stop_count} {'وجهة' if stop_count == 1 else 'وجهات'}"
        theme_text = f"• {theme}" if theme else ""
        label = "ملخص اليوم"
    else:
        summary_text = f"📍 {stop_count} {'stop' if stop_count == 1 else 'stops'}"
        theme_text = f"• {theme}" if theme else ""
        label = "Day Summary"

    align = "right" if is_rtl else "left"
    st.markdown(
        f"""
        <div style="background:rgba(10,22,40,0.06);border:1px solid rgba(10,22,40,0.15);
                    border-radius:10px;padding:0.6rem 1.25rem;margin:0.75rem 0 0.25rem;
                    text-align:{align};font-size:0.9rem;color:#1a1a1a;">
            <span style="font-weight:700;color:#0A1628;">{label}:</span>
            &nbsp;{summary_text}&nbsp;{theme_text}
        </div>
        """,
        unsafe_allow_html=True,
    )


def _get_events_for_date(events: List[WebookEvent], date_str: str) -> List[WebookEvent]:
    """Return events whose date range overlaps with the given date."""
    if not events or not date_str:
        return []
    result = []
    for ev in events:
        ev_start = ev.start_date or "9999-12-31"
        ev_end = ev.end_date or "0000-01-01"
        if ev_start <= date_str <= ev_end:
            result.append(ev)
    return result


def _render_inline_event_card(
    event: WebookEvent, lang: str, t: dict, num_people: int, date_str: str = ""
) -> None:
    """Render a compact event card inline within a day's itinerary, with accept/dismiss buttons."""
    import streamlit as st  # already imported at top, but explicit for clarity

    dismissed = st.session_state.get("dismissed_event_ids") or set()
    if event.event_id in dismissed:
        return

    accepted = st.session_state.get("accepted_event_ids") or set()
    is_rtl = lang == "ar"
    dir_style = "direction:rtl;text-align:right;" if is_rtl else ""
    name = (event.name_ar if lang == "ar" and event.name_ar else event.name_en) or event.name_en

    # If already accepted — show a compact confirmed badge instead of full card
    if event.event_id in accepted:
        confirmed_label = "✅ تمت الإضافة للجدول" if lang == "ar" else "✅ Added to your schedule"
        st.markdown(
            f'<div style="background:#D4EDDA;border:1px solid #28A745;border-radius:10px;'
            f'padding:0.55rem 1rem;margin:0.4rem 0;font-size:0.88rem;font-weight:700;'
            f'color:#155724;{dir_style}">🎟️ {name} &nbsp;•&nbsp; {confirmed_label}</div>',
            unsafe_allow_html=True,
        )
        return

    if event.is_free or (event.price_sar is not None and event.price_sar == 0):
        price_str = t["event_free"]
    elif event.price_sar:
        price_str = f"{event.price_sar:.0f} {'ريال/شخص' if lang == 'ar' else 'SAR/person'}"
    else:
        price_str = "—"

    _AVAIL_BADGE = {
        "available": {"label": t["avail_available"], "bg": "#D4EDDA", "color": "#155724", "border": "#28A745"},
        "at_gates":  {"label": t["avail_at_gates"],  "bg": "#FFF3CD", "color": "#856404", "border": "#FFC107"},
        "sold_out":  {"label": t["avail_sold_out"],  "bg": "#F8D7DA", "color": "#721C24", "border": "#DC3545"},
    }
    avail_key = event.availability if event.availability in _AVAIL_BADGE else "available"
    badge = _AVAIL_BADGE[avail_key]

    time_str = ""
    if event.start_time:
        time_str = f"🕐 {event.start_time}"
        if event.end_time:
            time_str += f" – {event.end_time}"

    st.markdown(
        f"""
        <div style="background:linear-gradient(135deg,#FFFDF5,#FFF8E1);
                    border:2px solid #C9A84C;border-radius:14px;
                    padding:0.9rem 1.25rem;margin:0.5rem 0 0.2rem;
                    box-shadow:0 3px 12px rgba(201,168,76,0.18);{dir_style}">
            <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">
                <div style="display:flex;align-items:center;gap:10px;">
                    <span style="font-size:1.4rem;">🎟️</span>
                    <div>
                        <div style="font-size:1rem;font-weight:800;color:#0A1628;">{name}</div>
                        <div style="font-size:0.82rem;color:#A07830;">
                            📍 {event.venue} &nbsp;|&nbsp; 💰 {price_str}
                            {f'&nbsp;|&nbsp; {time_str}' if time_str else ''}
                        </div>
                    </div>
                </div>
                <div style="background:{badge['bg']};color:{badge['color']};
                            border:1px solid {badge['border']};border-radius:20px;
                            padding:3px 12px;font-size:0.78rem;font-weight:700;white-space:nowrap;">
                    {badge['label']}
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Accept / Dismiss buttons (native Streamlit for server-side callbacks)
    _key_suffix = f"{event.event_id}_{date_str}"
    btn_add   = "✅ أضف للجدول"   if lang == "ar" else "✅ Add to Schedule"
    btn_skip  = "❌ تخطي"          if lang == "ar" else "❌ Skip"
    col_add, col_skip, _ = st.columns([1, 1, 3])
    with col_add:
        if st.button(btn_add, key=f"accept_evt_{_key_suffix}"):
            _s = st.session_state
            if not isinstance(_s.get("accepted_event_ids"), set):
                _s["accepted_event_ids"] = set()
            _s["accepted_event_ids"].add(event.event_id)
            if not isinstance(_s.get("_accepted_event_dates"), dict):
                _s["_accepted_event_dates"] = {}
            _s["_accepted_event_dates"][event.event_id] = date_str
            st.rerun()
    with col_skip:
        if st.button(btn_skip, key=f"dismiss_evt_{_key_suffix}"):
            _s = st.session_state
            if not isinstance(_s.get("dismissed_event_ids"), set):
                _s["dismissed_event_ids"] = set()
            _s["dismissed_event_ids"].add(event.event_id)
            st.rerun()


def render_itinerary(
    itinerary: List[ItineraryItem],
    webook_events: List[WebookEvent] = None,
    lang: str = "ar",
    total_cost: float = 0.0,
    total_distance: float = 0.0,
    total_travel_min: int = 0,
    num_people: int = 1,
) -> None:
    """Render the complete itinerary with all verified data."""
    t = STRINGS.get(lang, STRINGS["ar"])
    is_rtl = lang == "ar"
    webook_events = webook_events or []

    if not itinerary:
        msg = "لا توجد خطة لعرضها بعد." if lang == "ar" else "No itinerary to display yet."
        st.info(msg)
        return

    current_day_label: Optional[str] = None
    stop_number_in_day = 0
    current_day_items: List = []
    shown_event_ids: set = set()   # track which events were shown inline

    for idx, item in enumerate(itinerary):
        item_day = getattr(item, "day", None) or ""
        item_date = getattr(item, "date", None) or ""

        # Detect day change
        if item_day and item_day != current_day_label:
            # Render per-day summary for the completed day
            if current_day_label is not None and current_day_items:
                _render_day_summary(current_day_items, current_day_label, lang, is_rtl)

            current_day_label = item_day
            stop_number_in_day = 0
            current_day_items = []

            try:
                day_num = int(item_day.split()[-1])
            except (ValueError, IndexError):
                day_num = idx + 1

            theme_ar = getattr(item, "day_theme_ar", "") or ""
            theme_en = getattr(item, "day_theme_en", "") or ""
            _render_day_header(day_num, theme_ar, theme_en, lang, is_rtl)

            # ── Inline event cards for this day ─────────────────────────────
            if webook_events and item_date:
                day_events = _get_events_for_date(webook_events, item_date)
                # Show up to 2 available/at_gates events per day; skip already shown
                shown_today = 0
                for ev in day_events:
                    if ev.event_id in shown_event_ids:
                        continue
                    if ev.availability == "sold_out":
                        continue
                    if shown_today >= 2:
                        break
                    event_heading = (
                        "🎟️ فعالية مقترحة في هذا اليوم" if lang == "ar"
                        else "🎟️ Suggested Event for This Day"
                    )
                    st.markdown(
                        f'<div style="color:#A07830;font-size:0.88rem;font-weight:700;'
                        f'margin:0.75rem 0 0.25rem;">{"→ " if not is_rtl else ""}{event_heading}</div>',
                        unsafe_allow_html=True,
                    )
                    _render_inline_event_card(ev, lang, t, num_people, date_str=item_date)
                    shown_event_ids.add(ev.event_id)
                    shown_today += 1

        stop_number_in_day += 1
        current_day_items.append(item)
        render_stop_card(item, stop_number_in_day, lang, t, is_rtl)

        # Transit arrow (only within the same day)
        if idx < len(itinerary) - 1 and item.transit:
            next_item_day = getattr(itinerary[idx + 1], "day", None) or ""
            if not next_item_day or next_item_day == current_day_label:
                transit = item.transit
                mode_ar = {"car": "سيارة", "uber": "أوبر", "walk": "مشياً", "metro": "مترو"}.get(
                    transit.mode, transit.mode
                )
                mode_label = mode_ar if lang == "ar" else transit.mode.capitalize()
                transit_text = (
                    f"🚗 {transit.minutes} {t['minutes']} | {transit.distance_km} {t['km']} | {mode_label}"
                )
                st.markdown(
                    f'<div style="text-align:center;color:#A07830;font-size:0.85rem;'
                    f'font-weight:600;padding:0.25rem 0;opacity:0.8;">↓ {transit_text}</div>',
                    unsafe_allow_html=True,
                )

    # Render per-day summary for the last day
    if current_day_items:
        _render_day_summary(current_day_items, current_day_label, lang, is_rtl)

    # Compute number of unique days for the overall summary
    num_days = len({getattr(it, "day", "") for it in itinerary if getattr(it, "day", "")}) or 1
    render_plan_summary(len(itinerary), total_cost, num_days, lang)


def render_stop_card(item: ItineraryItem, number: int, lang: str, t: dict, is_rtl: bool) -> None:
    """Render a single itinerary stop card."""
    location_name = item.location_name_ar if (lang == "ar" and item.location_name_ar) else item.location_name
    time_range = f"{item.start_time} – {item.end_time}"
    dir_style = "direction:rtl;text-align:right;" if is_rtl else ""

    # Build inline rating badge (same line as name, to the right of it)
    google_rating = getattr(item, "google_rating", None)
    if google_rating is not None:
        rating_badge = (
            f'<span style="background:rgba(255,193,7,0.15);color:#856404;'
            f'border:1px solid rgba(255,193,7,0.45);border-radius:6px;'
            f'padding:1px 7px;font-size:0.76rem;font-weight:700;'
            f'margin-left:8px;vertical-align:middle;white-space:nowrap;">'
            f'⭐ {google_rating:.1f}</span>'
        )
    else:
        no_rating_label = "⭐ غير متوفر" if lang == "ar" else "⭐ N/A"
        rating_badge = (
            f'<span style="background:rgba(108,117,125,0.07);color:#adb5bd;'
            f'border:1px solid rgba(108,117,125,0.12);border-radius:6px;'
            f'padding:1px 7px;font-size:0.73rem;font-weight:500;'
            f'margin-left:8px;vertical-align:middle;white-space:nowrap;">'
            f'{no_rating_label}</span>'
        )

    desc_text = (
        item.activity if lang == "en"
        else (item.description_ar[:80] + "…" if item.description_ar and len(item.description_ar) > 80
              else item.description_ar or "")
    )

    with st.container():
        # Card header
        st.markdown(
            f"""
            <div style="background:white;border-radius:16px;padding:1.25rem 1.5rem;
                        margin-bottom:0.5rem;box-shadow:0 4px 20px rgba(10,22,40,0.08);
                        border-{'right' if is_rtl else 'left'}:4px solid #C9A84C;{dir_style}">
                <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">
                    <div style="display:flex;align-items:center;gap:12px;">
                        <div style="background:#0A1628;color:white;border-radius:50%;width:36px;height:36px;
                                    display:flex;align-items:center;justify-content:center;font-weight:900;
                                    font-size:14px;flex-shrink:0;">{number}</div>
                        <div>
                            <div style="font-size:1.1rem;font-weight:700;color:#0A1628;line-height:1.5;">
                                {location_name}
                            </div>
                            <div style="margin-top:4px;">{rating_badge}</div>
                            <div style="font-size:0.88rem;color:#4A5568;margin-top:4px;">{desc_text}</div>
                        </div>
                    </div>
                    <div style="background:rgba(201,168,76,0.12);color:#0A1628;padding:4px 12px;
                                border-radius:8px;font-weight:700;font-size:1rem;white-space:nowrap;">
                        🕘 {time_range}
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Card details in expandable section
        with st.expander(f"{'📋 التفاصيل والتحقق' if lang == 'ar' else '📋 Details & Verification'}", expanded=False):
            col1, col2 = st.columns([3, 2])

            with col1:
                # Description
                if item.description_ar and lang == "ar":
                    st.markdown(f"**📝** {item.description_ar}")
                elif item.description_en:
                    st.markdown(f"**📝** {item.description_en}")

                # Opening hours
                if item.opening_hours_text:
                    hours_label = t["hours"]
                    st.markdown(f"**🕐 {hours_label}:** {item.opening_hours_text}")

                # Weather note
                if item.weather_note_ar:
                    st.markdown(f"**🌡️** {item.weather_note_ar}")

                # Cost note
                if item.cost_note_ar:
                    st.markdown(f"**💰 {t['cost']}:** {item.cost_note_ar}")

                # Alternatives
                if item.alternatives_ar:
                    alts = " | ".join(item.alternatives_ar[:2])
                    st.markdown(f"**🔄 {t['alt']}:** {alts}")

            with col2:
                # Confidence
                if lang == "ar":
                    st.markdown("**🛡️ مستوى التحقق:**")
                else:
                    st.markdown("**🛡️ Verification Level:**")
                render_confidence_indicator(item.confidence, lang)
                st.markdown("")

                # Evidence badges
                if lang == "ar":
                    st.markdown("**📡 مصادر البيانات:**")
                else:
                    st.markdown("**📡 Data Sources:**")
                render_evidence_section(item.evidence or [], lang)

                # Google Maps link
                if item.google_maps_url:
                    btn_label = t["map_btn"]
                    st.markdown(
                        f'<a href="{item.google_maps_url}" target="_blank">'
                        f'<button style="background:#0A1628;color:#ffffff;border:none;padding:6px 14px;'
                        f'border-radius:8px;cursor:pointer;font-size:0.85rem;margin-top:8px;">'
                        f'🗺️ {btn_label}</button></a>',
                        unsafe_allow_html=True,
                    )

                # Webook link
                if item.webook_url and item.ticket_available:
                    st.markdown(
                        f'<a href="{item.webook_url}" target="_blank">'
                        f'<button style="background:#C9A84C;color:#0A1628;border:none;padding:6px 14px;'
                        f'border-radius:8px;cursor:pointer;font-size:0.85rem;margin-top:4px;font-weight:700;">'
                        f'🎫 {t["book_btn"]}</button></a>',
                        unsafe_allow_html=True,
                    )


def render_webook_section(
    events: List[WebookEvent],
    lang: str = "ar",
    num_people: int = 1,
) -> None:
    """Render events section with rich cards, availability badges, and booking buttons."""
    t = STRINGS.get(lang, STRINGS["ar"])
    is_rtl = lang == "ar"
    dir_style = "direction:rtl;text-align:right;" if is_rtl else ""

    # Filter out events with no meaningful data
    visible = [e for e in events if e.name_en or e.name_ar]
    if not visible:
        return

    st.markdown("---")
    st.markdown(f"### {t['events_heading']}")
    st.markdown(
        f'<p style="color:#5D6B7A;font-size:0.9rem;{dir_style}">{t["events_subtitle"]}</p>',
        unsafe_allow_html=True,
    )

    _AVAIL_BADGE: dict = {
        "available":  {"label": t["avail_available"], "bg": "#D4EDDA", "color": "#155724", "border": "#28A745"},
        "at_gates":   {"label": t["avail_at_gates"],  "bg": "#FFF3CD", "color": "#856404", "border": "#FFC107"},
        "sold_out":   {"label": t["avail_sold_out"],  "bg": "#F8D7DA", "color": "#721C24", "border": "#DC3545"},
    }

    for event in visible:
        name = (event.name_ar if lang == "ar" and event.name_ar else event.name_en) or event.name_en
        desc = (event.description_ar if lang == "ar" and event.description_ar else event.description_en) or ""

        # Price string
        if event.is_free or (event.price_sar is not None and event.price_sar == 0):
            price_str = t["event_free"]
        elif event.price_sar:
            total = event.price_sar * num_people
            per_person = f"{event.price_sar:.0f}"
            if lang == "ar":
                price_str = f"{per_person} ريال / شخص"
                if num_people > 1:
                    price_str += f" &nbsp;•&nbsp; الإجمالي: <strong>{total:.0f} ريال</strong> لـ {num_people} أشخاص"
            else:
                price_str = f"{per_person} SAR / person"
                if num_people > 1:
                    price_str += f" &nbsp;•&nbsp; Total: <strong>{total:.0f} SAR</strong> for {num_people} people"
        else:
            price_str = "—"

        # Date range
        if event.start_date == event.end_date:
            date_str = event.start_date
        else:
            date_str = f"{event.start_date} → {event.end_date}"

        # Time range
        time_str = ""
        if event.start_time and event.end_time:
            time_str = f"{event.start_time} – {event.end_time}"
        elif event.start_time:
            time_str = f"{event.start_time}+"

        # Availability badge
        avail_key = event.availability if event.availability in _AVAIL_BADGE else "available"
        badge = _AVAIL_BADGE[avail_key]

        with st.container():
            _time_html = (
                f'<div style="font-size:0.88rem;color:#4A5568;">🕐 <strong>{t["event_time"]}:</strong> {time_str}</div>'
                if time_str else ""
            )
            _desc_html = (
                f'<div style="font-size:0.85rem;color:#5D6B7A;border-top:1px solid rgba(201,168,76,0.3);padding-top:0.5rem;">{desc}</div>'
                if desc else ""
            )
            st.markdown(
                f'<div style="background:linear-gradient(135deg,#FFFDF5,#FFF8E1);border:2px solid #C9A84C;border-radius:16px;padding:1.25rem 1.5rem;margin:0.75rem 0;box-shadow:0 4px 16px rgba(201,168,76,0.15);{dir_style}">'
                f'<div style="display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:0.6rem;">'
                f'<div style="font-size:1.1rem;font-weight:800;color:#0A1628;flex:1;">{name}</div>'
                f'<div style="background:{badge["bg"]};color:{badge["color"]};border:1px solid {badge["border"]};border-radius:20px;padding:3px 12px;font-size:0.82rem;font-weight:700;white-space:nowrap;align-self:flex-start;">{badge["label"]}</div>'
                f'</div>'
                f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:6px 16px;margin-bottom:0.6rem;">'
                f'<div style="font-size:0.88rem;color:#4A5568;">📅 <strong>{t["event_dates"]}:</strong> {date_str}</div>'
                f'{_time_html}'
                f'<div style="font-size:0.88rem;color:#A07830;font-weight:600;">💰 <strong>{t["event_price"]}:</strong> {price_str}</div>'
                f'<div style="font-size:0.88rem;color:#4A5568;">📍 <strong>{t["event_location"]}:</strong> {event.venue}</div>'
                f'</div>'
                f'{_desc_html}'
                f'</div>',
                unsafe_allow_html=True,
            )

            # Action buttons
            btn_cols = st.columns([1, 1, 3] if is_rtl else [1, 1, 3])
            with btn_cols[0]:
                if event.availability == "available" and event.booking_url and event.booking_url.startswith("http"):
                    st.markdown(
                        f'<a href="{event.booking_url}" target="_blank">'
                        f'<button style="background:#C9A84C;color:#0A1628;border:none;padding:8px 18px;'
                        f'border-radius:10px;cursor:pointer;font-weight:800;font-size:0.9rem;width:100%;">'
                        f'{t["book_now"]}</button></a>',
                        unsafe_allow_html=True,
                    )
            with btn_cols[1]:
                if event.google_maps_url:
                    st.markdown(
                        f'<a href="{event.google_maps_url}" target="_blank">'
                        f'<button style="background:#0A1628;color:white;border:none;padding:8px 18px;'
                        f'border-radius:10px;cursor:pointer;font-size:0.9rem;width:100%;">'
                        f'{t["view_map"]}</button></a>',
                        unsafe_allow_html=True,
                    )


def render_plan_summary(
    stop_count: int,
    total_cost: float,
    num_days: int,
    lang: str = "ar",
) -> None:
    """Render overall trip summary footer: stops, cost, and days only."""
    st.markdown("---")
    heading = "📊 ملخص الرحلة" if lang == "ar" else "📊 Trip Summary"
    st.markdown(f"### {heading}")

    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric(
            label="📍 " + ("إجمالي الوجهات" if lang == "ar" else "Total Stops"),
            value=stop_count,
        )
    with col2:
        st.metric(
            label="💰 " + ("التكلفة التقديرية" if lang == "ar" else "Est. Total Cost"),
            value=f"{total_cost:.0f} {'ريال' if lang == 'ar' else 'SAR'}" if total_cost > 0 else "—",
        )
    with col3:
        day_label = "يوم" if num_days == 1 else "أيام"
        st.metric(
            label="📅 " + ("عدد الأيام" if lang == "ar" else "Days"),
            value=f"{num_days} {day_label if lang == 'ar' else ('day' if num_days == 1 else 'days')}",
        )
