"""
NavAgent main LangGraph StateGraph.
Orchestrates all agents and tools in the correct order.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from langgraph.graph import END, StateGraph

from navagent.core.config import get_settings
from navagent.core.llm_client import LLMClient
from navagent.core.models import UserRequest
from navagent.core.state import NavState, initial_state
from navagent.core.timeutil import utc_now_iso

from navagent.tools.maps_tool import MapsDistanceTool
from navagent.tools.places_tool import PlacesTool
from navagent.tools.rag_tool import RAGTool
from navagent.tools.weather_tool import WeatherTool
from navagent.tools.webook_scraper import WebookScraper

from navagent.agents.planner_agent import planner_node
from navagent.agents.research_agent import research_node
from navagent.agents.verifier_agent import verifier_node
from navagent.agents.optimizer_agent import optimizer_node
from navagent.agents.replanner_agent import replanner_node
from navagent.agents.reflection_agent import reflection_node

from navagent.guardrails.input_validator import InputValidator
from navagent.guardrails.hallucination_guard import HallucinationGuard
from navagent.guardrails.budget_guard import BudgetGuard

logger = logging.getLogger("navagent.graph")


class NavAgentGraph:
    """
    Main LangGraph StateGraph for NavAgent.
    Instantiates tools and agents once, compiles the graph.
    """

    def __init__(self):
        self.settings = get_settings()
        self._llm: LLMClient | None = None
        self._rag: RAGTool | None = None
        self._weather: WeatherTool | None = None
        self._maps: MapsDistanceTool | None = None
        self._places: PlacesTool | None = None
        self._webook: WebookScraper | None = None
        self._input_validator: InputValidator | None = None
        self._hallucination_guard: HallucinationGuard | None = None
        self._budget_guard: BudgetGuard | None = None
        self._graph = None

    def _init_tools(self):
        s = self.settings
        if self._llm is None:
            self._llm = LLMClient(
                api_key=s.openai_api_key,
                model=s.llm_model,
                cheap_model=s.llm_model_cheap,
                temperature=s.llm_temperature,
            )
        if self._rag is None:
            self._rag = RAGTool(
                chroma_dir=s.chroma_dir,
                openai_api_key=s.openai_api_key,
                embedding_model=s.embedding_model,
                top_k=s.rag_top_k,
            )
            self._rag.initialize()

        if self._weather is None:
            self._weather = WeatherTool(api_key=s.openweather_api_key)
        if self._maps is None:
            self._maps = MapsDistanceTool(api_key=s.google_maps_api_key)
        if self._places is None:
            self._places = PlacesTool(api_key=s.google_maps_api_key)
        if self._webook is None:
            self._webook = WebookScraper(
                timeout_s=s.webook_timeout_s,
                retries=s.webook_retries,
            )
        if self._input_validator is None:
            self._input_validator = InputValidator()
        if self._hallucination_guard is None:
            self._hallucination_guard = HallucinationGuard(llm=self._llm)
        if self._budget_guard is None:
            self._budget_guard = BudgetGuard()

    def _build_graph(self):
        """Build and compile the LangGraph StateGraph."""
        self._init_tools()
        llm = self._llm
        rag = self._rag
        weather = self._weather
        maps = self._maps
        places = self._places
        webook = self._webook
        input_validator = self._input_validator
        hallucination_guard = self._hallucination_guard
        budget_guard = self._budget_guard

        # ─── Node implementations ────────────────────────────────────────────

        async def input_processor(state: NavState) -> dict:
            state["current_node"] = "input_processor"
            req = state.get("user_request")
            if not req:
                return {"error_message": "لم يتم تحديد طلب.", "current_node": "input_processor"}
            # Validate input
            try:
                validation = input_validator.validate(state.get("raw_user_input", ""), req)
                if not validation["valid"]:
                    return {
                        "error_message": validation["message"],
                        "current_node": "input_processor",
                    }
            except Exception as e:
                logger.warning(f"Input validation error: {e}")
            return {"current_node": "input_processor"}

        async def planner(state: NavState) -> dict:
            state["current_node"] = "planner_agent"
            return await planner_node(state, llm)

        async def researcher(state: NavState) -> dict:
            state["current_node"] = "research_agent"
            return await research_node(state, rag, places)

        async def verifier(state: NavState) -> dict:
            state["current_node"] = "verifier_agent"
            return await verifier_node(state, places)

        async def weather_checker(state: NavState) -> dict:
            state["current_node"] = "weather_checker"
            req = state.get("user_request")
            if not req:
                return {"current_node": "weather_checker"}
            date = getattr(req, "start_date", "")
            candidates = state.get("candidates") or []
            lat = candidates[0].lat if candidates else 24.7136
            lon = candidates[0].lon if candidates else 46.6753

            try:
                vr, log = await weather.get_weather(lat=lat, lon=lon, date=date)
                tool_logs = list(state.get("tool_logs") or [])
                tool_logs.append(log)
                verified_facts = dict(state.get("verified_facts") or {})
                weather_data = vr.data or {}
                verified_facts[f"weather:{date}"] = {
                    "summary": weather_data.get("summary", ""),
                    "outdoor_ok": weather_data.get("outdoor_ok", True),
                    "temp_c": weather_data.get("temp_c"),
                    "retrieved_at": utc_now_iso(),
                    "source": vr.source,
                    "is_real_time": vr.is_real_time,
                    "confidence": vr.confidence,
                    "full_data": weather_data,
                    "evidence": {
                        "source_type": "openweather",
                        "source_id": f"forecast:{date}",
                        "retrieved_at": utc_now_iso(),
                        "url": "https://openweathermap.org/api",
                    },
                }
                return {
                    "verified_facts": verified_facts,
                    "tool_logs": tool_logs,
                    "current_node": "weather_checker",
                }
            except Exception as e:
                logger.error(f"Weather checker failed: {e}")
                return {"current_node": "weather_checker"}

        async def route_optimizer(state: NavState) -> dict:
            state["current_node"] = "route_optimizer"
            optimizer_run_count = (state.get("optimizer_run_count") or 0) + 1
            print(f"[GRAPH] Optimizer run #{optimizer_run_count}")
            result = await optimizer_node(state, maps, llm)
            result["optimizer_run_count"] = optimizer_run_count
            return result

        async def budget_validator(state: NavState) -> dict:
            state["current_node"] = "budget_validator"
            req = state.get("user_request")
            if not req:
                return {"current_node": "budget_validator"}
            budget = getattr(req, "budget_sar", 500)
            itinerary = state.get("itinerary") or []
            try:
                result = budget_guard.check(itinerary, budget)
                return {
                    "total_cost_sar": result.get("total_cost", 0.0),
                    "violations": (state.get("violations") or []) + result.get("violations", []),
                    "current_node": "budget_validator",
                }
            except Exception as e:
                logger.warning(f"Budget validator failed: {e}")
                return {"current_node": "budget_validator"}

        async def webook_checker(state: NavState) -> dict:
            state["current_node"] = "webook_checker"
            req = state.get("user_request")
            if not req:
                return {"current_node": "webook_checker"}

            start_date = getattr(req, "start_date", "")
            days = getattr(req, "days", 1)

            # Compute trip end date
            try:
                from datetime import date as _Date, timedelta
                end_date = (_Date.fromisoformat(start_date) + timedelta(days=days - 1)).isoformat()
            except Exception:
                end_date = start_date

            try:
                vr, log = await webook.get_events(
                    start_date=start_date,
                    end_date=end_date,
                    user_request=req,
                )
                tool_logs = list(state.get("tool_logs") or [])
                tool_logs.append(log)
                scraped_events = vr.data or []
                logger.info(f"Webook checker: {len(scraped_events)} scraped events")

                # Merge with seed events already in state (set by planner)
                existing = list(state.get("webook_events") or [])
                existing_keys = {
                    (getattr(e, "name_en", "") + getattr(e, "venue", "")).lower()
                    for e in existing
                }
                new_events = [
                    e for e in scraped_events
                    if (getattr(e, "name_en", "") + getattr(e, "venue", "")).lower()
                    not in existing_keys
                ]
                merged = existing + new_events
                logger.info(f"Webook checker: {len(merged)} total events after merge")
                return {
                    "webook_events": merged,
                    "tool_logs": tool_logs,
                    "current_node": "webook_checker",
                }
            except Exception as e:
                logger.error(f"Webook checker failed: {e}")
                # Keep seed events from planner unchanged
                return {"current_node": "webook_checker"}

        async def reflector(state: NavState) -> dict:
            state["current_node"] = "reflection_agent"
            return await reflection_node(state, llm)

        async def replanner(state: NavState) -> dict:
            state["current_node"] = "replanner_agent"
            return await replanner_node(state, llm)

        async def hallucination_check(state: NavState) -> dict:
            state["current_node"] = "hallucination_guard"
            itinerary = state.get("itinerary") or []
            verified_facts = state.get("verified_facts") or {}
            blocked = state.get("hallucination_blocked_count") or 0
            try:
                result = hallucination_guard.check(itinerary, verified_facts)
                blocked += result.get("blocked_count", 0)
                return {
                    "itinerary": result.get("itinerary", itinerary),
                    "hallucination_blocked_count": blocked,
                    "current_node": "hallucination_guard",
                }
            except Exception as e:
                logger.warning(f"Hallucination guard error: {e}")
                return {"current_node": "hallucination_guard"}

        async def response_formatter(state: NavState) -> dict:
            state["current_node"] = "response_formatter"
            itinerary = state.get("itinerary") or []
            if not itinerary:
                return {
                    "formatted_response": "لم يتم إنشاء خطة. يرجى المحاولة مرة أخرى.",
                    "current_node": "response_formatter",
                }
            # Simple text summary (full display is in Streamlit)
            lines = [f"✅ تم إنشاء خطة تحتوي على {len(itinerary)} وجهات في الرياض:\n"]
            for item in itinerary:
                lines.append(
                    f"🕘 {item.start_time}–{item.end_time}  📍 {item.location_name_ar or item.location_name}"
                )
            return {
                "formatted_response": "\n".join(lines),
                "awaiting_user_approval": True,
                "current_node": "response_formatter",
            }

        # ─── Conditional edges ───────────────────────────────────────────────

        def should_replan(state: NavState) -> str:
            if state.get("error_message"):
                return "end"
            # Allow at most 1 replan (2 optimizer runs total: initial + 1 on hard failure).
            # optimizer_run_count is incremented by route_optimizer each time it runs.
            if state.get("needs_replan") and (state.get("optimizer_run_count") or 0) < 2:
                return "replan"
            return "done"

        def check_error(state: NavState) -> str:
            if state.get("error_message"):
                return "end"
            return "continue"

        # ─── Build graph ─────────────────────────────────────────────────────
        g = StateGraph(NavState)

        g.add_node("input_processor", input_processor)
        g.add_node("planner_agent", planner)
        g.add_node("research_agent", researcher)
        g.add_node("verifier_agent", verifier)
        g.add_node("weather_checker", weather_checker)
        g.add_node("route_optimizer", route_optimizer)
        g.add_node("budget_validator", budget_validator)
        g.add_node("webook_checker", webook_checker)
        g.add_node("reflection_agent", reflector)
        g.add_node("replanner_agent", replanner)
        g.add_node("hallucination_guard", hallucination_check)
        g.add_node("response_formatter", response_formatter)

        # Linear flow
        g.set_entry_point("input_processor")

        g.add_conditional_edges(
            "input_processor",
            check_error,
            {"continue": "planner_agent", "end": END},
        )
        g.add_edge("planner_agent", "research_agent")
        g.add_edge("research_agent", "verifier_agent")
        g.add_edge("verifier_agent", "weather_checker")
        g.add_edge("weather_checker", "route_optimizer")
        g.add_edge("route_optimizer", "budget_validator")
        g.add_edge("budget_validator", "webook_checker")
        g.add_edge("webook_checker", "reflection_agent")

        g.add_conditional_edges(
            "reflection_agent",
            should_replan,
            {
                "replan": "replanner_agent",
                "done": "hallucination_guard",
                "end": END,
            },
        )
        g.add_edge("replanner_agent", "research_agent")
        g.add_edge("hallucination_guard", "response_formatter")
        g.add_edge("response_formatter", END)

        from navagent.memory.short_term import get_short_term_memory
        self._graph = g.compile(checkpointer=get_short_term_memory().checkpointer)
        logger.info("NavAgent graph compiled successfully")
        return self._graph

    def get_graph(self):
        if self._graph is None:
            self._build_graph()
        return self._graph

    async def arun(
        self,
        user_request: UserRequest,
        session_id: str,
        language: str = "ar",
        replan_instruction: Optional[str] = None,
    ) -> NavState:
        """Run the full planning pipeline asynchronously."""
        import uuid
        from navagent.memory.short_term import get_short_term_memory
        from navagent.memory.long_term import get_long_term_memory

        trace_id = f"trace_{uuid.uuid4().hex[:12]}"

        state = initial_state(
            session_id=session_id,
            user_request=user_request,
            trace_id=trace_id,
            language=language,
        )

        # Load long-term preferences and inject as context for the planner
        try:
            ltm = get_long_term_memory()
            prev_prefs = ltm.load_preferences(session_id)
            if prev_prefs:
                state["previous_preferences"] = prev_prefs
        except Exception as e:
            logger.warning(f"Failed to load long-term memory: {e}")

        # Inject user modification instruction so replanner can act on it immediately
        if replan_instruction:
            state["replan_instruction"] = replan_instruction

        # Build thread config: LangGraph checkpointer thread_id + recursion limit
        stm = get_short_term_memory()
        config = {**stm.get_thread_config(session_id), "recursion_limit": 100}

        graph = self.get_graph()
        try:
            result = await graph.ainvoke(state, config=config)
            return result
        except Exception as e:
            logger.error(f"Graph execution failed: {e}")
            state["error_message"] = f"خطأ في التنفيذ: {str(e)[:200]}"
            return state

    async def arun_streaming(
        self,
        user_request: UserRequest,
        session_id: str,
        language: str = "ar",
        replan_instruction: Optional[str] = None,
        on_node: Optional[Any] = None,
    ) -> NavState:
        """
        Run the planning pipeline with per-node progress callbacks.
        Uses LangGraph astream(stream_mode='values') so on_node is called with
        the node name after each node completes, enabling real-time UI updates.
        """
        import uuid
        from navagent.memory.short_term import get_short_term_memory
        from navagent.memory.long_term import get_long_term_memory

        trace_id = f"trace_{uuid.uuid4().hex[:12]}"
        state = initial_state(
            session_id=session_id,
            user_request=user_request,
            trace_id=trace_id,
            language=language,
        )

        try:
            ltm = get_long_term_memory()
            prev_prefs = ltm.load_preferences(session_id)
            if prev_prefs:
                state["previous_preferences"] = prev_prefs
        except Exception as e:
            logger.warning(f"Failed to load long-term memory: {e}")

        if replan_instruction:
            state["replan_instruction"] = replan_instruction

        stm = get_short_term_memory()
        config = {**stm.get_thread_config(session_id), "recursion_limit": 100}
        graph = self.get_graph()

        final_state = state
        try:
            # stream_mode="values" yields the full state snapshot after each node,
            # so we can call on_node with the current_node field for real-time updates.
            async for snapshot in graph.astream(state, config=config, stream_mode="values"):
                final_state = snapshot
                node_name = snapshot.get("current_node", "")
                if on_node and node_name:
                    on_node(node_name)
        except Exception as e:
            logger.error(f"Graph streaming failed: {e}")
            final_state["error_message"] = f"خطأ في التنفيذ: {str(e)[:200]}"

        return final_state

    def run(
        self,
        user_request: UserRequest,
        session_id: str,
        language: str = "ar",
        replan_instruction: Optional[str] = None,
    ) -> NavState:
        """Synchronous wrapper for Streamlit compatibility."""
        return asyncio.run(self.arun(user_request, session_id, language, replan_instruction))


# Singleton instance
_graph_instance: NavAgentGraph | None = None


def get_nav_agent() -> NavAgentGraph:
    global _graph_instance
    if _graph_instance is None:
        _graph_instance = NavAgentGraph()
    return _graph_instance
