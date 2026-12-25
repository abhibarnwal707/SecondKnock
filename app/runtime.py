"""In-memory pieces shared by the one running process: TMS clients, locks, the LLM and the worker's alarm bell."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from weakref import WeakValueDictionary

import httpx

from app.agent.llm import Classifier, make_llm
from app.config import get_settings
from app.models import Tenant
from app.security import decrypt
from app.tms.client import TmsClient
from app.tms.limiter import Limiter


class Runtime:
    def __init__(self) -> None:
        self.http: httpx.AsyncClient | None = None  # tests put a fake TMS here
        self.backoff: tuple[float, ...] | None = None
        self.limiter: Callable[[], Limiter] = Limiter  # the eval lifts the limit to run faster than real time
        self.llm: Classifier | None = None
        self.clients: dict[int, TmsClient] = {}
        self.locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self.wake = asyncio.Event()
        self.pincodes: dict[str, bool] = {}
        self.listeners: set[asyncio.Queue] = set()
        self.closing = False

    def tms(self, tenant: Tenant) -> TmsClient:
        if tenant.id not in self.clients:
            self.clients[tenant.id] = self.client_for(decrypt(tenant.key_encrypted))
        return self.clients[tenant.id]

    def client_for(self, key: str) -> TmsClient:
        extra = {"backoff": self.backoff} if self.backoff else {}
        return TmsClient(get_settings().tms_base_url, key, limiter=self.limiter(), http=self.http, **extra)

    def lock(self, conversation_id: str) -> asyncio.Lock:
        lock = self.locks.get(conversation_id)
        if lock is None:
            lock = self.locks[conversation_id] = asyncio.Lock()
        return lock

    def classifier(self) -> Classifier:
        if self.llm is None:
            self.llm = make_llm(get_settings())
        return self.llm

    def notify(self, conversation_id: str) -> None:
        """Tell open screens that something changed. Only the id is sent."""
        for q in list(self.listeners):
            if q.qsize() < 100:
                q.put_nowait(conversation_id)


runtime = Runtime()
