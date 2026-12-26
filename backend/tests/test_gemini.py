import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from google.genai import errors, types

from app.config import settings
from app.genie.gemini import Gemini, GeminiFailure


def api_error(code, reason=None):
    details = [{"reason": reason}] if reason else []
    return errors.APIError(code, {"error": {"message": "test", "details": details}})


class GeminiTest(unittest.IsolatedAsyncioTestCase):
    async def request(self, outcomes):
        client = MagicMock()
        client.aio.__aenter__ = AsyncMock(return_value=client.aio)
        client.aio.__aexit__ = AsyncMock(return_value=None)
        client.aio.models.generate_content = AsyncMock(side_effect=outcomes)
        with (
            patch.object(settings, "gemini_api_key", "test-only"),
            patch.object(settings, "gemini_retries", 2),
            patch("app.genie.gemini.genai.Client", return_value=client),
            patch("app.genie.gemini.asyncio.sleep", new_callable=AsyncMock) as sleep,
        ):
            try:
                result = await Gemini().request("test")
            except GeminiFailure as exc:
                result = exc
        return result, client.aio.models.generate_content.await_count, sleep.await_count

    async def test_transient_retries(self):
        response = SimpleNamespace(text="OK")
        result, calls, sleeps = await self.request([api_error(503), api_error(504), response])
        self.assertIs(result, response)
        self.assertEqual((calls, sleeps), (3, 2))
        result, calls, sleeps = await self.request([TimeoutError()] * 3)
        self.assertEqual((result.kind, calls, sleeps), ("timeout", 3, 2))

    async def test_permanent_and_network_errors(self):
        for error, kind in [(api_error(403), "configuration"), (api_error(404), "model"),
                            (api_error(429, "QUOTA_EXCEEDED"), "quota"),
                            (httpx.ConnectError("test"), "network")]:
            result, calls, sleeps = await self.request([error])
            self.assertEqual((result.kind, calls, sleeps), (kind, 1, 0))

    async def test_tool_declarations_exclude_placement(self):
        client = MagicMock()
        client.aio.__aenter__ = AsyncMock(return_value=client.aio)
        client.aio.__aexit__ = AsyncMock(return_value=None)
        content = types.Content(role="model", parts=[types.Part(text="Hello")])
        client.aio.models.generate_content = AsyncMock(return_value=SimpleNamespace(
            candidates=[SimpleNamespace(content=content)]))
        tools = [SimpleNamespace(name=n, description=n, inputSchema={"type": "object"})
                 for n in ("search_restaurants", "place_order")]
        with (
            patch.object(settings, "gemini_api_key", "test-only"),
            patch("app.genie.gemini.genai.Client", return_value=client),
        ):
            self.assertIs(await Gemini().generate([], tools), content)
        config = client.aio.models.generate_content.call_args.kwargs["config"]
        self.assertEqual([d.name for d in config.tools[0].function_declarations], ["search_restaurants"])
