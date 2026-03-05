"""
Interactive map view using Folium.
For multi-day trips: shows a separate tab per day with that day's route.
For single-day trips: shows a single map.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import List

import streamlit as st

from navagent.core.models import ItineraryItem

RIYADH_CENTER = [24.7136, 46.6753]

_DAY_ORDINALS_AR = [
    "الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع",
    "الثامن", "التاسع", "العاشر", "الحادي عشر", "الثاني عشر",
    "الثالث عشر", "الرابع عشر",
]

MARKER_COLORS = ["#0A1628", "#C9A84C", "#2ECC71", "#E74C3C", "#9B59B6", "#F39C12"]


def _day_tab_label(day_str: str, lang: str) -> str:
    """Convert 'Day 1' → 'اليوم الأول' (AR) or 'Day 1' (EN)."""
    try:
        n = int(day_str.strip().split()[-1])
    except (ValueError, IndexError):
        return day_str
    if lang == "ar":
        ordinal = _DAY_ORDINALS_AR[n - 1] if 0 < n <= len(_DAY_ORDINALS_AR) else str(n)
        return f"اليوم {ordinal}"
    return f"Day {n}"


def _render_single_map(items: List[ItineraryItem], lang: str) -> None:
    """Render one Folium map for a list of itinerary items."""
    try:
        import folium
        from streamlit_folium import st_folium
    except ImportError:
        label = (
            "⚠️ خريطة التفاعلية تتطلب: `pip install folium streamlit-folium`"
            if lang == "ar"
            else "⚠️ Interactive map requires: `pip install folium streamlit-folium`"
        )
        st.warning(label)
        return

    valid_items = [it for it in items if it.lat and it.lon]
    if not valid_items:
        msg = "لا توجد إحداثيات لعرضها." if lang == "ar" else "No coordinates available."
        st.info(msg)
        return

    center_lat = sum(it.lat for it in valid_items) / len(valid_items)
    center_lon = sum(it.lon for it in valid_items) / len(valid_items)

    m = folium.Map(
        location=[center_lat, center_lon],
        zoom_start=12,
        tiles="CartoDB positron",
    )

    route_coords = []
    for idx, item in enumerate(valid_items):
        color = MARKER_COLORS[idx % len(MARKER_COLORS)]
        num = idx + 1
        location_name = item.location_name_ar or item.location_name
        time_range = f"{item.start_time} – {item.end_time}"
        hours = item.opening_hours_text or ""
        conf_icon = {"Verified": "✅", "PartiallyVerified": "⚠️", "Unverified": "❓"}.get(
            item.confidence, "❓"
        )

        popup_html = f"""
        <div style="font-family:Cairo,sans-serif;min-width:220px;direction:rtl;text-align:right;">
            <div style="background:#0A1628;color:white;padding:8px 12px;border-radius:8px 8px 0 0;
                        font-weight:700;font-size:14px;">
                {num}. {location_name}
            </div>
            <div style="padding:10px 12px;background:white;border-radius:0 0 8px 8px;
                        border:1px solid #E2D9C8;border-top:none;">
                <p style="margin:4px 0;font-size:13px;color:#1a1a1a;"><strong>⏰</strong> {time_range}</p>
                {"<p style='margin:4px 0;font-size:12px;color:#4A5568;'>" + hours + "</p>" if hours else ""}
                <p style="margin:4px 0;font-size:12px;color:#1a1a1a;">{conf_icon} {item.confidence}</p>
                {"<a href='" + item.google_maps_url + "' target='_blank' style='font-size:12px;color:#0A1628;'>🗺️ فتح في Google Maps</a>" if item.google_maps_url else ""}
            </div>
        </div>
        """

        icon_html = f"""
            <div style="background:{color};color:white;border-radius:50%;
                        width:32px;height:32px;display:flex;align-items:center;
                        justify-content:center;font-weight:900;font-size:14px;
                        border:3px solid white;box-shadow:0 2px 8px rgba(0,0,0,0.3);
                        font-family:Cairo,sans-serif;">{num}</div>
        """

        folium.Marker(
            location=[item.lat, item.lon],
            popup=folium.Popup(popup_html, max_width=280),
            tooltip=f"{num}. {item.location_name}",
            icon=folium.DivIcon(html=icon_html, icon_size=(32, 32), icon_anchor=(16, 16)),
        ).add_to(m)

        route_coords.append([item.lat, item.lon])

    if len(route_coords) > 1:
        folium.PolyLine(
            locations=route_coords,
            weight=3,
            color="#C9A84C",
            opacity=0.8,
            dash_array="10,5",
        ).add_to(m)

    st_folium(m, use_container_width=True, height=450, returned_objects=[])


def render_map(itinerary: List[ItineraryItem], lang: str = "ar") -> None:
    """
    Render interactive map(s) for the itinerary.
    Multi-day: one Streamlit tab per day, each showing only that day's stops & route.
    Single-day: one map directly.
    """
    # Group items by day, preserving insertion order
    days: OrderedDict[str, List[ItineraryItem]] = OrderedDict()
    for item in itinerary:
        day_key = getattr(item, "day", "") or "Day 1"
        days.setdefault(day_key, []).append(item)

    if len(days) <= 1:
        # Single day — show one map
        _render_single_map(itinerary, lang)
        return

    # Multi-day — one tab per day
    tab_labels = [_day_tab_label(dk, lang) for dk in days]
    tabs = st.tabs(tab_labels)
    for tab, (day_key, day_items) in zip(tabs, days.items()):
        with tab:
            _render_single_map(day_items, lang)
