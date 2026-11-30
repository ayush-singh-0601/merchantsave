import httpx


class BackendClient:
    """Authenticated transport; retries reuse turn IDs so mutations cannot be duplicated."""
    def __init__(self, settings, session_id):
        self.session_id = session_id
        self.client = httpx.AsyncClient(base_url=settings.backend_url, timeout=2.5,
            headers={"X-Service-Key": settings.service_api_key, "X-Agent-Key": settings.agent_api_key})

    async def request(self, method, suffix="", body=None):
        response = await self.client.request(method, f"/internal/sessions/{self.session_id}{suffix}", json=body)
        response.raise_for_status()
        return response.json()

    async def observe(self, text, turn_id):
        try:
            return await self.request("POST", "/observe", {"text": text, "turn_id": turn_id, "final": True})
        except (httpx.TimeoutException, httpx.NetworkError):
            return await self.request("POST", "/observe", {"text": text, "turn_id": turn_id, "final": True})

    async def event(self, kind, payload):
        return await self.request("POST", "/events", {"event_type": kind, "payload": payload})

    async def end(self, reason="disconnect"):
        return await self.request("POST", "/end", {"reason": reason})

    async def close(self):
        await self.client.aclose()
