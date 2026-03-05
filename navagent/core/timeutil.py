"""Time utilities."""
from __future__ import annotations
from datetime import datetime, timezone


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_time_arabic(iso_time: str) -> str:
    """Convert ISO time to Arabic-friendly display."""
    try:
        parts = iso_time.split("T")
        time_part = parts[1][:5] if len(parts) > 1 else iso_time[:5]
        h, m = time_part.split(":")
        h_int = int(h)
        period = "صباحًا" if h_int < 12 else "مساءً"
        if h_int > 12:
            h_int -= 12
        elif h_int == 0:
            h_int = 12
        return f"{h_int}:{m} {period}"
    except Exception:
        return iso_time


def format_verification_badge(source: str, retrieved_at: str, is_real_time: bool) -> str:
    """Format a verification badge string."""
    if is_real_time:
        try:
            dt = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
            time_str = dt.strftime("%H:%M")
            return f"🔄 آخر تحقق: اليوم {time_str} | {source}"
        except Exception:
            return f"🔄 تم التحقق | {source}"
    else:
        return f"📌 المصدر: {source}"
