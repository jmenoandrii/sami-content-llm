"""HTTP API: синхронне витягування сторінки й асинхронні задачі генерації з одним воркером."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, HttpUrl

from .backends import BackendConfig, ChatBackend, OpenAICompatBackend, default_backend_name, load_backends
from .extract import ExtractionError, extract_source, make_client
from .generate import generate
from .jobs import JobStore, JobView
from .prompt import load_style_examples
from .schemas import ExtractedPage, GenerateRequest, Source
from .settings import Settings

log = logging.getLogger("samicontent")

BackendFactory = Callable[[BackendConfig], ChatBackend]
_IDLE_POLL_S = 1.0


class ExtractRequest(BaseModel):
    url: HttpUrl


class JobCreated(BaseModel):
    id: str


class ModelInfo(BaseModel):
    name: str
    model: str
    default: bool


def create_app(settings: Settings, backend_factory: BackendFactory | None = None) -> FastAPI:
    backends = load_backends(settings.backends_path)
    default_name = default_backend_name(backends)
    factory = backend_factory or OpenAICompatBackend
    store = JobStore(settings.db_path)
    examples = load_style_examples(settings.style_examples_path)
    wake = asyncio.Event()
    instances: dict[str, ChatBackend] = {}

    def backend_for(name: str) -> ChatBackend:
        if name not in instances:
            instances[name] = factory(backends[name])
        return instances[name]

    async def process(job_id: str, req: GenerateRequest, http) -> None:
        name = req.backend or default_name
        if name not in backends:  # бекенд прибрали з конфігу, поки задача чекала в черзі
            await asyncio.to_thread(store.fail, job_id, f"unknown_backend: {name}")
            return
        cfg = backends[name]
        try:
            page = await extract_source(req.source, http)
            result = await generate(req, page, backend_for(cfg.name), cfg, examples)
        except ExtractionError as e:
            await asyncio.to_thread(store.fail, job_id, f"extraction:{e.code}")
            return
        except Exception as e:  # будь-яка помилка бекенда не має зупиняти воркер
            log.exception("job %s failed", job_id)
            await asyncio.to_thread(store.fail, job_id, f"backend_error: {type(e).__name__}: {e}"[:500])
            return
        if result.content is None:
            await asyncio.to_thread(store.fail, job_id, result.error or "no_content", result)
        else:
            await asyncio.to_thread(store.finish, job_id, result)

    async def idle() -> None:
        wake.clear()
        try:
            await asyncio.wait_for(wake.wait(), timeout=_IDLE_POLL_S)
        except TimeoutError:
            pass

    async def worker(http) -> None:
        while True:
            try:
                claimed = await asyncio.to_thread(store.claim_next)
                if claimed is None:
                    await idle()
                    continue
                await process(*claimed, http)
            except asyncio.CancelledError:
                raise
            except Exception:  # напр. БД заблокована: воркер не має зупинятися назавжди
                log.exception("worker iteration failed")
                await idle()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        requeued = await asyncio.to_thread(store.requeue_running)
        if requeued:
            log.info("requeued %d interrupted jobs", requeued)
        async with make_client() as http:
            task = asyncio.create_task(worker(http))
            try:
                yield
            finally:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    def require_token(authorization: str | None = Header(default=None)) -> None:
        if settings.api_token and authorization != f"Bearer {settings.api_token}":
            raise HTTPException(status_code=401, detail="invalid or missing token")

    app = FastAPI(title="samicontent", lifespan=lifespan)
    auth = [Depends(require_token)]

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/models", dependencies=auth)
    async def models() -> list[ModelInfo]:
        return [ModelInfo(name=b.name, model=b.model, default=b.name == default_name) for b in backends.values()]

    @app.post("/extract", dependencies=auth)
    async def extract(body: ExtractRequest) -> ExtractedPage:
        try:
            async with make_client() as http:
                return await extract_source(Source(url=body.url), http)
        except ExtractionError as e:
            raise HTTPException(status_code=422, detail={"code": e.code, "detail": e.detail}) from e

    @app.post("/jobs", status_code=202, dependencies=auth)
    async def create_job(req: GenerateRequest) -> JobCreated:
        if req.backend is not None and req.backend not in backends:
            raise HTTPException(status_code=422, detail=f"unknown backend: {req.backend}")
        job_id = await asyncio.to_thread(store.create, req)
        wake.set()
        return JobCreated(id=job_id)

    @app.get("/jobs/{job_id}", dependencies=auth)
    async def get_job(job_id: str) -> JobView:
        view = await asyncio.to_thread(store.get, job_id)
        if view is None:
            raise HTTPException(status_code=404, detail="job not found")
        return view

    return app
