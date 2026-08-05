import json
import os
import time
import requests
from typing import List
from services.tools import BaseTool
from services import db
from services.app_logger import get_logger

logger = get_logger(__name__)

# Known OpenAI-compatible providers: base URL + a sensible default model.
# Any other provider works too — just set LLM_BASE_URL explicitly.
PROVIDER_DEFAULTS = {
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "together": ("https://api.together.xyz/v1", "meta-llama/Llama-3.3-70B-Instruct-Turbo"),
    "openrouter": ("https://openrouter.ai/api/v1", "meta-llama/llama-3.3-70b-instruct"),
    "ollama": ("http://localhost:11434/v1", "llama3.3"),
}


def resolve_llm_config(api_key=None, api_url=None, model=None):
    """Resolves credentials for any OpenAI-compatible Chat Completions endpoint.

    Precedence: explicit arguments > generic LLM_* variables > provider-specific
    variables (OPENAI_*, GROQ_*) > legacy LLAMA_* variables. This lets the same
    agent talk to OpenAI, Groq, Together, OpenRouter, or a local Ollama/LM Studio
    server without any code change.
    """
    provider = (os.environ.get("LLM_PROVIDER") or "").strip().lower()

    key = (
        api_key
        or os.environ.get("LLM_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("GROQ_API_KEY")
    )

    # Infer the provider from whichever key was supplied, when not stated outright.
    if not provider:
        if os.environ.get("LLM_BASE_URL") or api_url or os.environ.get("LLAMA_API_URL"):
            provider = ""
        elif os.environ.get("OPENAI_API_KEY") and not os.environ.get("GROQ_API_KEY"):
            provider = "openai"
        else:
            provider = "groq"

    default_url, default_model = PROVIDER_DEFAULTS.get(provider, PROVIDER_DEFAULTS["groq"])

    url = (
        api_url
        or os.environ.get("LLM_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or os.environ.get("LLAMA_API_URL")
        or default_url
    )

    name = (
        model
        or os.environ.get("LLM_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or os.environ.get("LLAMA_MODEL")
        or default_model
    )

    return key, url, name


class LlamaAgent:
    """Conversational tool-routing agent over any OpenAI-compatible Chat Completions API."""

    def __init__(self, api_key=None, api_url=None, model=None, tools: List[BaseTool] = None,
                 style_rules=None):
        self.api_key, self.api_url, self.model = resolve_llm_config(api_key, api_url, model)
        # Channel-specific presentation rules (Telegram, WhatsApp, dashboard...),
        # appended to every system prompt so each surface renders correctly.
        self.style_rules = style_rules
        self.tools: List[BaseTool] = tools or []
        self._tool_registry = {tool.get_name(): tool for tool in self.tools}
        logger.info(f"LLM configured: model='{self.model}' endpoint='{self.api_url}'")

    def ask(self, user_message, user_id=None, max_retries=3):
        """Sends the message to the Llama (Groq) API with dynamically registered tool definitions.
        If Llama invokes a tool, it dispatches to the registered tool by name and submits the results back.
        Maintains conversational history keyed by user_id via SQLite.
        """
        if not self.api_key:
            return "Error: no LLM API key configured. Set LLM_API_KEY (or OPENAI_API_KEY / GROQ_API_KEY)."

        url = f"{self.api_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        # 1. Load conversation history from SQLite
        history = []
        if user_id:
            try:
                history = db.get_chat_history(user_id, limit=14)
            except Exception as e:
                logger.warning(f"Failed to load chat history for user '{user_id}': {e}")

        system_prompt = (
            "You are an interactive Steam Wishlist Assistant. You have access to tools to check a user's wishlist, search for game details, compare prices to historical lows, check Steam bundle availability, and get review summaries.\n"
            "CRITICAL FACTUAL RULES:\n"
            "- You have NO knowledge of any game's price, discount, rating or release date. That information exists only in tool results.\n"
            "- If the user names a game, or asks about any price, discount, historical low or rating, you MUST call a tool before answering. Never answer such a question from memory.\n"
            "- Report tool results exactly as returned, including the currency shown. Never convert, estimate, round or invent a number, and never reuse a price from an earlier message.\n"
            "- If a tool returns an error or no data, say so plainly instead of guessing.\n"
            "RULES FOR CONVERSATIONAL RESPONSES:\n"
            "- Be extremely concise, neat, and direct. Avoid overwhelming the user with long text blocks. Keep chat answers to 1-3 sentences maximum unless listing games.\n"
            "- Never repeat or list the entire wishlist games list unless explicitly asked to show the list.\n"
            "- If asked 'what is the best' or similar, directly analyze the history and return the single best game/deal with a 1-sentence reasoning.\n"
            "- Use double newlines \\n\\n for paragraph breaks to ensure neat formatting in Markdown.\n"
            "Refer to the conversation history to answer follow-up queries or remember context."
        )
        if self.style_rules:
            system_prompt += "\n" + self.style_rules

        tool_definitions = [tool.get_definition() for tool in self.tools]
        last_error = None

        for attempt in range(max_retries):
            try:
                messages = (
                    [{"role": "system", "content": system_prompt}]
                    + history
                    + [{"role": "user", "content": user_message}]
                )

                payload = {
                    "model": self.model,
                    "messages": messages,
                    "tools": tool_definitions,
                    "tool_choice": "auto",
                }

                logger.info(f"Sending prompt to Llama (attempt {attempt + 1}/{max_retries}): '{user_message}'")
                response = requests.post(url, headers=headers, json=payload, timeout=30)
                if response.status_code != 200:
                    logger.error(f"Groq API error {response.status_code}: {response.text}")
                response.raise_for_status()
                data = response.json()

                choice = data.get("choices", [{}])[0]
                assistant_message = choice.get("message", {})
                tool_calls = assistant_message.get("tool_calls")

                if tool_calls:
                    logger.info(f"Tool calls requested: {[tc.get('function', {}).get('name') for tc in tool_calls]}")
                    messages.append(assistant_message)

                    for tool_call in tool_calls:
                        func_name = tool_call.get("function", {}).get("name")
                        args_str = tool_call.get("function", {}).get("arguments", "{}")
                        try:
                            args = json.loads(args_str)
                        except Exception:
                            args = {}

                        tool = self._tool_registry.get(func_name)
                        if tool:
                            logger.info(f"Dispatching to tool '{func_name}' with args: {args}")
                            tool_result = tool.run(**args)
                        else:
                            logger.warning(f"Unknown tool '{func_name}' was requested.")
                            tool_result = {"error": f"Tool '{func_name}' is not registered."}

                        messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.get("id"),
                            "name": func_name,
                            "content": json.dumps(tool_result),
                        })

                    system_prompt_format = (
                        "You are an interactive Steam Wishlist Assistant.\n"
                        "Every price, discount, rating and date in your answer must come verbatim from the tool "
                        "results in this conversation. Never alter a number or add one that is not present there.\n"
                        "RULES FOR RESPONDING TO THE USER:\n"
                        "- If the user asks for a listing/list of all wishlist deals, use the header: *Steam Wishlist Live Sale Alert* and format the games neatly as bullet points with double newlines \\n\\n (bold game names, show discount, sale/initial price, and link).\n"
                        "- If the user is asking for advice, recommendations, help choosing what to buy, or 'what is the best', DO NOT just dump the entire list. Instead, analyze and compare the discounted games (considering discount percentage, price, and ratings). Select the top 1-2 absolute best deals on the wishlist and explain in a friendly, conversational manner why they are the best value (e.g. historical low, massive savings, or high review score).\n"
                        "- Keep responses extremely neat and readable. Do not use excessive emojis (keep at most 1-2 clean symbols in the entire response)."
                    )
                    if self.style_rules:
                        system_prompt_format += "\n" + self.style_rules
                    messages[0] = {"role": "system", "content": system_prompt_format}

                    second_payload = {"model": self.model, "messages": messages}
                    logger.info("Sending tool output back to Llama for final response...")
                    second_response = requests.post(url, headers=headers, json=second_payload, timeout=30)
                    if second_response.status_code != 200:
                        logger.error(f"Groq API second call error {second_response.status_code}: {second_response.text}")
                    second_response.raise_for_status()
                    second_data = second_response.json()

                    final_content = second_data.get("choices", [{}])[0].get("message", {}).get("content", "")
                    final_response = final_content
                else:
                    final_response = assistant_message.get("content", "")

                # 2. Persist conversation turn to SQLite
                if user_id:
                    try:
                        db.append_chat_message(user_id, "user", user_message)
                        db.append_chat_message(user_id, "assistant", final_response)
                    except Exception as e:
                        logger.warning(f"Failed to save chat history for user '{user_id}': {e}")

                return final_response

            except Exception as e:
                last_error = e
                if "response" in locals() and hasattr(response, "text"):
                    logger.error(f"Error on attempt {attempt + 1}: {e}. Body: {response.text}")
                elif "second_response" in locals() and hasattr(second_response, "text"):
                    logger.error(f"Error on attempt {attempt + 1} (second call): {e}. Body: {second_response.text}")
                else:
                    logger.error(f"Error on attempt {attempt + 1}: {e}")
                time.sleep(0.5)

        return f"Sorry, I couldn't process that request due to an LLM API connection issue: {last_error}"

    def generate_proactive_digest(self, sale_items):
        """Generates a personalized, friendly daily deals digest using Llama."""
        if not self.api_key or not sale_items:
            return "Steam Wishlist Live Sale Alert!\n\n" + "\n\n".join(sale_items)

        url = f"{self.api_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        system_prompt = (
            "You are a friendly, expert gaming assistant.\n"
            "Write a daily alert digest telling a user which games on their Steam wishlist are discounted.\n"
            "The message is read in WhatsApp and Telegram, which support only *bold* with single asterisks.\n"
            "LAYOUT - follow it exactly:\n"
            "- First line: one short greeting, no more than eight words.\n"
            "- Then one block per game, separated by a blank line, in exactly this shape:\n"
            "*Game Name* - 70% off\n"
            "35.70 SR (was 119.00 SR)\n"
            "One short sentence: why it matters, or that it is at its all-time low.\n"
            "https://store.steampowered.com/app/123456\n"
            "FORMATTING RULES:\n"
            "- Never start a line with '*' followed by a space, and never use '-', '+' or numbers as bullet markers. The game name itself opens the block.\n"
            "- Use single asterisks for bold and nothing else. Never use '**', '__', '##' or tables.\n"
            "- Every asterisk must be paired: one before the game name and one directly after it.\n"
            "- Write one block for EVERY game in the data, in the order given. Never omit, merge or summarise a game, however many there are.\n"
            "- Copy prices, discounts and links exactly as given. Never invent or convert a number.\n"
            "- Include each game's store link as the last line of its own block.\n"
            "- No closing sentence, no sign-off, and at most one emoji in the whole message."
        )

        deals_text = "\n\n".join(sale_items)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Today's wishlist sale deals data:\n{deals_text}"},
        ]

        try:
            payload = {"model": self.model, "messages": messages, "temperature": 0.7}
            response = requests.post(url, headers=headers, json=payload, timeout=30)
            response.raise_for_status()
            data = response.json()
            digest = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            if digest:
                return digest
        except Exception as e:
            logger.error(f"Error generating proactive digest: {e}")

        return "*Steam Wishlist Live Sale Alert!*\n\n" + deals_text


# Provider-neutral alias — the agent speaks the OpenAI Chat Completions protocol,
# so it is no longer Llama-specific. Both names refer to the same class.
OpenAIAgent = LlamaAgent
