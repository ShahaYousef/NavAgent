"""
Long-term user preferences memory using SQLite.
Stores preferences across sessions for personalization.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from navagent.core.models import UserRequest


class LongTermMemory:
    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS user_preferences (
                    session_id TEXT PRIMARY KEY,
                    language TEXT DEFAULT 'ar',
                    budget_sar INTEGER DEFAULT 500,
                    preferred_categories TEXT DEFAULT '[]',
                    visited_places TEXT DEFAULT '[]',
                    travel_style TEXT DEFAULT 'family',
                    kids INTEGER DEFAULT 0,
                    wheelchair INTEGER DEFAULT 0,
                    food_prefs TEXT DEFAULT '["halal"]',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS session_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    trace_id TEXT,
                    date TEXT,
                    itinerary_json TEXT,
                    satisfaction INTEGER DEFAULT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS confirmed_plans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    confirmed_at TEXT,
                    trip_date TEXT,
                    num_days INTEGER DEFAULT 1,
                    budget_sar INTEGER DEFAULT 500,
                    num_people INTEGER DEFAULT 1,
                    travel_style TEXT DEFAULT 'Mid',
                    interests_json TEXT DEFAULT '[]',
                    transport TEXT DEFAULT 'agent_decides',
                    itinerary_summary_json TEXT DEFAULT '[]',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def save_preferences(self, session_id: str, req: UserRequest) -> None:
        """Save user preferences from a request."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT INTO user_preferences
                    (session_id, language, budget_sar, preferred_categories, travel_style, kids, wheelchair, food_prefs, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    language=excluded.language,
                    budget_sar=excluded.budget_sar,
                    preferred_categories=excluded.preferred_categories,
                    travel_style=excluded.travel_style,
                    kids=excluded.kids,
                    wheelchair=excluded.wheelchair,
                    food_prefs=excluded.food_prefs,
                    updated_at=excluded.updated_at
            """, (
                session_id,
                getattr(req, "language", "ar"),
                getattr(req, "budget_sar", 500),
                json.dumps(getattr(req, "interests", []) or []),
                getattr(req, "style", "family"),
                1 if getattr(req, "kids", False) else 0,
                1 if getattr(req, "wheelchair", False) else 0,
                json.dumps(getattr(req, "food_prefs", ["halal"]) or ["halal"]),
                datetime.utcnow().isoformat(),
            ))
            conn.commit()

    def load_preferences(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Load saved preferences for a session."""
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "SELECT * FROM user_preferences WHERE session_id = ?", (session_id,)
            )
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            data = dict(zip(cols, row))
            data["preferred_categories"] = json.loads(data.get("preferred_categories") or "[]")
            data["visited_places"] = json.loads(data.get("visited_places") or "[]")
            data["food_prefs"] = json.loads(data.get("food_prefs") or '["halal"]')
            data["kids"] = bool(data.get("kids", 0))
            data["wheelchair"] = bool(data.get("wheelchair", 0))
            return data

    def mark_visited(self, session_id: str, place_id: str) -> None:
        """Add a place to the visited list."""
        prefs = self.load_preferences(session_id)
        if prefs is None:
            return
        visited = prefs.get("visited_places", [])
        if place_id not in visited:
            visited.append(place_id)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE user_preferences SET visited_places=?, updated_at=? WHERE session_id=?",
                (json.dumps(visited), datetime.utcnow().isoformat(), session_id),
            )
            conn.commit()

    def save_session(self, session_id: str, trace_id: str, date: str, itinerary_json: str) -> None:
        """Save a completed session to history."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT INTO session_history (session_id, trace_id, date, itinerary_json)
                VALUES (?, ?, ?, ?)
            """, (session_id, trace_id, date, itinerary_json))
            conn.commit()

    def get_session_history(self, session_id: str, limit: int = 5) -> list:
        """Get recent session history for a user."""
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "SELECT * FROM session_history WHERE session_id=? ORDER BY created_at DESC LIMIT ?",
                (session_id, limit),
            )
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in rows]

    def save_confirmed_plan(self, session_id: str, plan_data: dict) -> None:
        """Save a user-confirmed itinerary plan to the confirmed_plans table."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT INTO confirmed_plans
                    (session_id, confirmed_at, trip_date, num_days, budget_sar, num_people,
                     travel_style, interests_json, transport, itinerary_summary_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                session_id,
                plan_data.get("confirmed_at", datetime.utcnow().isoformat()),
                plan_data.get("trip_date", ""),
                plan_data.get("num_days", 1),
                plan_data.get("budget_sar", 500),
                plan_data.get("num_people", 1),
                plan_data.get("travel_style", "Mid"),
                json.dumps(plan_data.get("interests") or [], ensure_ascii=False),
                plan_data.get("transport", "agent_decides"),
                json.dumps(plan_data.get("itinerary_summary") or [], ensure_ascii=False),
            ))
            conn.commit()

    def get_confirmed_plans(self, session_id: str, limit: int = 5) -> list:
        """Get the last N confirmed plans for a session."""
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "SELECT * FROM confirmed_plans WHERE session_id=? ORDER BY created_at DESC LIMIT ?",
                (session_id, limit),
            )
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in rows]


# Module-level singleton
_LTM: Optional[LongTermMemory] = None


def get_long_term_memory() -> LongTermMemory:
    global _LTM
    if _LTM is None:
        from navagent.core.config import get_settings
        s = get_settings()
        _LTM = LongTermMemory(db_path=s.data_dir / "navagent_memory.db")
    return _LTM
