"""
Verification badge renderer for NavAgent.
Every piece of dynamic data shown to users must have a visible verification badge.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import streamlit as st

from navagent.core.models import Evidence, VerifiedResult


def render_verification_badge(
    source: str,
    retrieved_at: str,
    is_real_time: bool,
    confidence: float = 0.9,
    url: Optional[str] = None,
    lang: str = "ar",
) -> None:
    """Render a compact verification badge."""
    if is_real_time:
        try:
            dt = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
            time_str = dt.strftime("%H:%M")
            if lang == "ar":
                badge_text = f"🔄 آخر تحقق: اليوم {time_str} | {source}"
            else:
                badge_text = f"🔄 Last verified: Today {time_str} | {source}"
        except Exception:
            if lang == "ar":
                badge_text = f"🔄 تم التحقق | {source}"
            else:
                badge_text = f"🔄 Verified | {source}"
        badge_color = "#1A5C8A"
        bg_color = "rgba(41, 128, 185, 0.1)"
    else:
        if lang == "ar":
            badge_text = f"📌 المصدر: {source}"
        else:
            badge_text = f"📌 Source: {source}"
        badge_color = "#5D6B7A"
        bg_color = "rgba(93, 107, 122, 0.08)"

    if url:
        st.markdown(
            f'<a href="{url}" target="_blank" style="text-decoration:none;">'
            f'<span style="background:{bg_color};color:{badge_color};padding:3px 10px;'
            f'border-radius:20px;font-size:0.78rem;font-weight:600;border:1px solid {badge_color}30;">'
            f'{badge_text}</span></a>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f'<span style="background:{bg_color};color:{badge_color};padding:3px 10px;'
            f'border-radius:20px;font-size:0.78rem;font-weight:600;border:1px solid {badge_color}30;">'
            f'{badge_text}</span>',
            unsafe_allow_html=True,
        )


def render_confidence_indicator(confidence: str, lang: str = "ar") -> None:
    """Render a small confidence indicator."""
    icons = {
        "Verified": ("✅", "#1A8A4A", "rgba(46,204,113,0.12)"),
        "PartiallyVerified": ("⚠️", "#9A6200", "rgba(243,156,18,0.12)"),
        "Unverified": ("❓", "#8B0000", "rgba(231,76,60,0.12)"),
    }
    labels = {
        "ar": {
            "Verified": "متحقق",
            "PartiallyVerified": "متحقق جزئياً",
            "Unverified": "غير متحقق",
        },
        "en": {
            "Verified": "Verified",
            "PartiallyVerified": "Partially Verified",
            "Unverified": "Unverified",
        },
    }
    icon, color, bg = icons.get(confidence, ("❓", "#666", "#eee"))
    label = labels.get(lang, labels["ar"]).get(confidence, confidence)

    st.markdown(
        f'<span style="background:{bg};color:{color};padding:2px 8px;'
        f'border-radius:12px;font-size:0.75rem;font-weight:600;">'
        f'{icon} {label}</span>',
        unsafe_allow_html=True,
    )


def render_evidence_section(evidence_list: list, lang: str = "ar") -> None:
    """Render all evidence badges for an itinerary item."""
    if not evidence_list:
        label = "⚠️ لا توجد أدلة تحقق" if lang == "ar" else "⚠️ No verification evidence"
        st.markdown(
            f'<span style="color:#9A6200;font-size:0.8rem;">{label}</span>',
            unsafe_allow_html=True,
        )
        return

    source_labels = {
        "google_places": "Google Places",
        "google_distance_matrix": "Google Maps",
        "openweather": "OpenWeatherMap",
        "local_db": "روح السعودية / Local DB",
        "webook": "Webook.com",
        "chromadb_rag": "قاعدة البيانات المحلية",
    }

    badges_html = []
    for ev in evidence_list:
        source_type = ev.source_type if hasattr(ev, "source_type") else ev.get("source_type", "")
        retrieved_at = ev.retrieved_at if hasattr(ev, "retrieved_at") else ev.get("retrieved_at", "")
        url = ev.url if hasattr(ev, "url") else ev.get("url")

        is_realtime = source_type not in ("local_db", "chromadb_rag")
        source_label = source_labels.get(source_type, source_type)

        if is_realtime and retrieved_at:
            try:
                dt = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
                time_str = dt.strftime("%H:%M")
                if lang == "ar":
                    text = f"🔄 {source_label} — {time_str}"
                else:
                    text = f"🔄 {source_label} — {time_str}"
            except Exception:
                text = f"🔄 {source_label}"
        else:
            text = f"📌 {source_label}"

        color = "#1A5C8A" if is_realtime else "#5D6B7A"
        bg = "rgba(41,128,185,0.08)" if is_realtime else "rgba(93,107,122,0.06)"

        badges_html.append(
            f'<span style="background:{bg};color:{color};padding:2px 8px;'
            f'border-radius:12px;font-size:0.75rem;font-weight:600;'
            f'border:1px solid {color}25;margin:2px;">'
            f'{text}</span>'
        )

    st.markdown(
        f'<div style="display:flex;flex-wrap:wrap;gap:4px;margin:4px 0;">{"".join(badges_html)}</div>',
        unsafe_allow_html=True,
    )
