"""
Agent class — wraps the LLM client and manages the tool-call loop.

Two run modes:
  agent.run(prompt)                  — non-streaming, returns str (used by cron jobs)
  agent.stream(conv_id, message)     — streaming, yields SSE lines  (used by chat endpoint)

Conversation history is owned by the Agent instance, keyed by conv_id.
Multiple Agent instances can run independently with different configs.
"""

import json
from typing import Dict, List
from openai import OpenAI

from tools import dispatch_tool


class Agent:
    def __init__(
        self,
        client: OpenAI,
        model: str,
        system_prompt: str,
        tools: list,
        max_history: int = 20,
    ):
        self.client = client
        self.model = model
        self.system_prompt = system_prompt
        self.tools = tools
        self.max_history = max_history
        self._conversations: Dict[str, List[dict]] = {}

    def delete_conversation(self, conv_id: str):
        self._conversations.pop(conv_id, None)

    def run(self, prompt: str, system_prompt: str = None) -> str:
        """Non-streaming agent loop. Runs to completion and returns the final response."""
        messages = [
            {"role": "system", "content": system_prompt or self.system_prompt},
            {"role": "user", "content": prompt},
        ]
        while True:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=self.tools,
                tool_choice="auto",
            )
            choice = response.choices[0]
            if choice.finish_reason == "tool_calls":
                messages.append(choice.message)
                for tc in choice.message.tool_calls:
                    result = dispatch_tool(tc.function.name, tc.function.arguments)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": result,
                    })
            else:
                return choice.message.content or ""

    def stream(self, conv_id: str, user_message: str, system_prompt: str = None):
        """Streaming agent loop. Yields SSE-formatted data lines."""
        if conv_id not in self._conversations:
            self._conversations[conv_id] = []

        history = self._conversations[conv_id]
        history.append({"role": "user", "content": user_message})

        yield f"data: {json.dumps({'type': 'conv_id', 'conversation_id': conv_id})}\n\n"

        messages = [{"role": "system", "content": system_prompt or self.system_prompt}] + list(history)
        full_response = ""

        while True:
            stream = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=self.tools,
                tool_choice="auto",
                stream=True,
            )

            finish_reason = None
            tool_calls_acc: List[dict] = []

            for chunk in stream:
                choice = chunk.choices[0]
                delta = choice.delta
                if choice.finish_reason:
                    finish_reason = choice.finish_reason

                if delta.content:
                    full_response += delta.content
                    yield f"data: {json.dumps({'type': 'text', 'content': delta.content})}\n\n"

                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        while len(tool_calls_acc) <= idx:
                            tool_calls_acc.append({"id": "", "name": "", "arguments": ""})
                        if tc.id:
                            tool_calls_acc[idx]["id"] = tc.id
                        if tc.function and tc.function.name:
                            tool_calls_acc[idx]["name"] = tc.function.name
                        if tc.function and tc.function.arguments:
                            tool_calls_acc[idx]["arguments"] += tc.function.arguments

            if finish_reason == "tool_calls" and tool_calls_acc:
                messages.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {"name": tc["name"], "arguments": tc["arguments"]},
                        }
                        for tc in tool_calls_acc
                    ],
                })
                for tc in tool_calls_acc:
                    yield f"data: {json.dumps({'type': 'tool_call', 'tool': tc['name'], 'args': tc['arguments']})}\n\n"
                    result = dispatch_tool(tc["name"], tc["arguments"])
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": result,
                    })
                continue

            break

        history.append({"role": "assistant", "content": full_response})
        if len(history) > self.max_history:
            self._conversations[conv_id] = history[-self.max_history:]

        yield f"data: {json.dumps({'type': 'done'})}\n\n"
