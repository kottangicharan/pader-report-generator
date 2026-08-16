"""Layer 3 helper: one function, one provider (Gemini). No framework."""
import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

import config

load_dotenv()
_client = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _client


def generate(system_prompt: str, user_content: str, temperature: float = 0.2) -> str:
    response = _get_client().models.generate_content(
        model=config.MODEL,
        contents=user_content,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
        ),
    )
    if response.text is None:
        raise ValueError("LLM returned no content")
    return response.text


if __name__ == "__main__":
    out = generate("You are terse.", "Say the word 'pong' and nothing else.", temperature=0)
    assert "pong" in out.lower(), out
    print("OK —", out)
