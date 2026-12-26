"""Check the configured Gemini model and text generation without MCP actions."""
import asyncio
import logging

from google import genai
from google.genai import errors, types

from app.config import settings
from app.genie.gemini import Gemini, GeminiFailure, classify


async def check():
    if not settings.gemini_api_key:
        print("GEMINI_API_KEY is not configured.")
        return 1
    try:
        client = genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(
            timeout=settings.gemini_timeout_ms, retry_options=types.HttpRetryOptions(attempts=1)))
        async with client.aio as api:
            model = await api.models.get(model=settings.gemini_model)
            if "generateContent" not in (model.supported_actions or []):
                print("Configured model does not advertise generateContent.")
                return 1
        print("Configured model supports generateContent through the model API.")
        response = await Gemini().request("Reply with the word OK.", types.GenerateContentConfig(max_output_tokens=128))
        if not response.text:
            print("Gemini returned no text.")
            return 1
        print("Gemini text generation succeeded.")
        return 0
    except errors.APIError as exc:
        failure = classify(exc)
    except GeminiFailure as exc:
        failure = exc
    except Exception as exc:
        print(f"Gemini model check failed: {type(exc).__name__}.")
        return 1
    print(f"Gemini check failed: {failure.kind}; HTTP status: {failure.upstream_status or 'unavailable'}.")
    print(failure.message)
    return 1


if __name__ == "__main__":
    logging.getLogger("httpx").setLevel(logging.ERROR)
    logging.getLogger("google").setLevel(logging.ERROR)
    raise SystemExit(asyncio.run(check()))
