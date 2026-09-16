"""Handler for a vLLM OpenAI-compatible chat API."""

import json

from resources.system_prompt import SYSTEM_PROMPT
from tools.tool_execute_sql_query import tool_execute_sql_query
from tools.tool_get_relevant_schema import tool_get_relevant_schema
from vllm_client import (
    VLLM_AGENT_BASE_URL,
    VLLM_AGENT_MODEL,
    create_client,
    require_model,
)

USER_PROMPT = (
    "Which spacecraft subsystem had the most warning observations, and what "
    "battery trend accompanied those warnings?"
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "tool_get_relevant_schema",
            "description": (
                "Search the vector database for SQL table schemas relevant to a "
                "natural-language question."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "user_question": {"type": "string"},
                    "top_k": {"type": "integer", "default": 3},
                },
                "required": ["user_question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tool_execute_sql_query",
            "description": "Execute a read-only SQL query against PostgreSQL and return the rows.",
            "parameters": {
                "type": "object",
                "properties": {"sql_query": {"type": "string"}},
                "required": ["sql_query"],
            },
        },
    },
]


class VLLMHandler:
    """Runs the agent's tool-calling conversation against vLLM."""

    def __init__(self):
        self.user_prompt = USER_PROMPT
        self.client = create_client(VLLM_AGENT_BASE_URL)
        require_model(self.client, VLLM_AGENT_MODEL, VLLM_AGENT_BASE_URL)

    def generate_chat_response(self) -> str:
        available_functions = {
            "tool_execute_sql_query": tool_execute_sql_query,
            "tool_get_relevant_schema": tool_get_relevant_schema,
        }
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": self.user_prompt},
        ]

        for _turn in range(8):
            print("\n--- Sending request to model")
            response = self.client.chat.completions.create(
                model=VLLM_AGENT_MODEL,
                messages=messages,
                tools=TOOLS,
                max_tokens=8192,
            )
            message = response.choices[0].message
            messages.append(message.model_dump(exclude_none=True))

            if not message.tool_calls:
                print("\n----- No more tools requested. -----")
                return message.content or ""

            print("\n--- Executing Tool Calls ---")
            for tool_call in message.tool_calls:
                function = available_functions.get(tool_call.function.name)
                if function is None:
                    output = f"Error: Function {tool_call.function.name} not found"
                else:
                    try:
                        arguments = json.loads(tool_call.function.arguments)
                        print(f"Calling function: {tool_call.function.name}")
                        output = str(function(**arguments))[:4000]
                    except (json.JSONDecodeError, TypeError) as exc:
                        output = f"Error calling {tool_call.function.name}: {exc}"

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": output,
                    }
                )
        raise RuntimeError("agent exceeded the eight-turn tool-call limit")
