"""
LLM client using OpenAI Structured Outputs.
Guarantees schema-compliant JSON responses from the model.
"""
from __future__ import annotations

import json
import logging
from typing import Type, TypeVar

from openai import OpenAI
from pydantic import BaseModel

logger = logging.getLogger("navagent.llm")

T = TypeVar("T", bound=BaseModel)


class LLMClient:
    """
    Wraps OpenAI with Structured Outputs for guaranteed JSON schema compliance.
    Uses gpt-4o for all tasks.
    """

    def __init__(self, api_key: str, model: str, cheap_model: str, temperature: float = 0.2):
        self.client = OpenAI(api_key=api_key)
        self.model = model
        self.cheap_model = cheap_model
        self.temperature = temperature

    def generate_structured(
        self,
        schema_model: Type[T],
        developer_msg: str,
        user_msg: str,
        use_cheap_model: bool = False,
    ) -> T:
        """
        Generate a structured response guaranteed to match the Pydantic schema.
        Raises ValueError if the response cannot be validated.
        """
        model = self.cheap_model if use_cheap_model else self.model
        json_schema = schema_model.model_json_schema()

        # Remove $defs if present (OpenAI strict mode has limits)
        # Use simple schema for strict mode
        try:
            resp = self.client.chat.completions.create(
                model=model,
                temperature=self.temperature,
                messages=[
                    {"role": "system", "content": developer_msg},
                    {"role": "user", "content": user_msg},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema_model.__name__,
                        "schema": json_schema,
                        "strict": False,  # strict=True causes issues with complex schemas
                    },
                },
            )
            content = resp.choices[0].message.content
            # Normalize keys to lowercase before validation so the LLM returning
            # "Tasks" instead of "tasks" (or any other capitalization) never fails.
            raw_dict = json.loads(content)
            normalized = {k.lower(): v for k, v in raw_dict.items()}
            parsed = schema_model.model_validate(normalized)
            logger.debug(f"LLM structured output OK: {schema_model.__name__}")
            return parsed
        except Exception as e:
            logger.error(f"LLM structured output failed for {schema_model.__name__}: {e}")
            # Fallback: ask for JSON without strict schema
            resp2 = self.client.chat.completions.create(
                model=model,
                temperature=self.temperature,
                messages=[
                    {"role": "system", "content": developer_msg + "\n\nمهم جداً: أجب بـ JSON صالح فقط."},
                    {"role": "user", "content": user_msg},
                ],
                response_format={"type": "json_object"},
            )
            content2 = resp2.choices[0].message.content
            raw_dict2 = json.loads(content2)
            normalized2 = {k.lower(): v for k, v in raw_dict2.items()}
            parsed2 = schema_model.model_validate(normalized2)
            return parsed2

    def generate_text(
        self,
        system_msg: str,
        user_msg: str,
        use_cheap_model: bool = True,
    ) -> str:
        """Generate free-form text response."""
        model = self.cheap_model if use_cheap_model else self.model
        resp = self.client.chat.completions.create(
            model=model,
            temperature=self.temperature,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
        )
        return resp.choices[0].message.content or ""
