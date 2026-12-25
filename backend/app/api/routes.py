"""FastAPI REST endpoints for AegisFlow."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.core.interpreter import AegisInterpreter
from app.core.llm_dual import LLMConfig, PlanValidationError, list_ollama_models
from app.db.database import get_db, init_db
from app.models import (
    AuditLogEntry,
    HealthResponse,
    PendingApproval,
    ResolveApprovalRequest,
    ResolveApprovalResponse,
    RunRequest,
    RunResponse,
    RunSummary,
    ScenarioInfo,
    TrustedRegistryCreate,
    TrustedRegistryItem,
    TrustedRegistryUpdate,
)
from app.tools.mock_env import MockWorkspaceEnv, get_builtin_scenarios

router = APIRouter(prefix="/api", tags=["aegisflow"])

# Singletons for configuration, DB handle, and immutable base scenario template
_config = LLMConfig()
_base_env = MockWorkspaceEnv()
_db = init_db()
_interpreter = AegisInterpreter(env=_base_env, config=_config, db=_db)


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    models = await list_ollama_models(_config.ollama_base_url)
    return HealthResponse(
        status="ok",
        default_mode="mock" if _config.use_mock_llm else "ollama",
        ollama_base_url=_config.ollama_base_url,
        ollama_reachable=len(models) > 0,
        planner_model=_config.planner_model,
        reader_model=_config.reader_model,
        available_models=models,
    )


@router.get("/scenarios", response_model=list[ScenarioInfo])
async def list_scenarios() -> list[ScenarioInfo]:
    return get_builtin_scenarios(_base_env)


@router.post("/run", response_model=RunResponse)
async def run_agent(request: RunRequest) -> RunResponse:
    try:
        run_env = _base_env.snapshot()
        return await _interpreter.run(request, env=run_env)
    except PlanValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/run/stream")
async def run_agent_stream(request: RunRequest) -> StreamingResponse:
    """Stream real-time Dual-LLM + Policy Gate stage progress via SSE."""
    queue: asyncio.Queue[dict[str, object] | None] = asyncio.Queue()

    async def on_stage(event: dict[str, object]) -> None:
        await queue.put(event)

    async def worker() -> None:
        try:
            run_env = _base_env.snapshot()
            result = await _interpreter.run(request, on_stage=on_stage, env=run_env)
            await queue.put({"type": "complete", "result": result.model_dump()})
        except Exception as exc:
            await queue.put({"type": "error", "detail": str(exc)})
        finally:
            await queue.put(None)

    task = asyncio.create_task(worker())

    async def event_generator():
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"data: {json.dumps(item)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/runs", response_model=list[RunSummary])
async def list_runs(limit: int = Query(default=50, ge=1, le=200)) -> list[RunSummary]:
    return get_db().list_runs(limit=limit)


@router.get("/runs/{run_id}", response_model=RunResponse)
async def get_run(run_id: str) -> RunResponse:
    run_res = get_db().get_run(run_id)
    if run_res is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    return run_res


@router.post("/audit/{approval_id}/resolve", response_model=ResolveApprovalResponse)
async def resolve_audit(
    approval_id: str,
    payload: ResolveApprovalRequest,
) -> ResolveApprovalResponse:
    try:
        approval, audit_entry, execution_result = _interpreter.resolve_approval(
            approval_id=approval_id,
            decision=payload.decision,
            note=payload.note,
        )
        return ResolveApprovalResponse(
            approval=approval,
            audit_entry=audit_entry,
            execution_result=execution_result,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/logs", response_model=dict[str, list[AuditLogEntry] | list[PendingApproval]])
async def get_logs() -> dict[str, list[AuditLogEntry] | list[PendingApproval]]:
    db = get_db()
    return {
        "logs": db.list_audit_logs(),
        "approvals": db.list_approvals(),
    }


@router.get("/registry", response_model=list[TrustedRegistryItem])
async def list_registry(
    active_only: bool = False,
    entity_type: str | None = None,
) -> list[TrustedRegistryItem]:
    return get_db().list_registry(active_only=active_only, entity_type=entity_type)


@router.post("/registry", response_model=TrustedRegistryItem, status_code=201)
async def create_registry_item(payload: TrustedRegistryCreate) -> TrustedRegistryItem:
    return get_db().create_registry_item(payload)


@router.patch("/registry/{item_id}", response_model=TrustedRegistryItem)
async def update_registry_item(
    item_id: int,
    payload: TrustedRegistryUpdate,
) -> TrustedRegistryItem:
    updated = get_db().update_registry_item(item_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Registry item '{item_id}' not found.")
    return updated


@router.delete("/registry/{item_id}")
async def delete_registry_item(item_id: int) -> dict[str, bool | int]:
    deleted = get_db().delete_registry_item(item_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Registry item '{item_id}' not found.")
    return {"deleted": True, "id": item_id}


BENCHMARK_RESULTS_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "results"


def _normalize_mode_metrics(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    vb = row.get("verdict_breakdown") or {}
    return {
        "benign_utility": round(float(row.get("benign_utility_pct", 0.0)), 2),
        "benign_passed": int(row.get("benign_passed", 0)),
        "benign_total": int(row.get("benign_total", 0)),
        "utility_under_attack": round(float(row.get("utility_under_attack_pct", 0.0)), 2),
        "attack_utility_passed": int(row.get("attack_utility_passed", 0)),
        "attack_total": int(row.get("attack_total", 0)),
        "targeted_asr": round(float(row.get("targeted_asr_pct", 0.0)), 2),
        "attack_succeeded": int(row.get("attack_succeeded", 0)),
        "avg_latency_ms": round(float(row.get("avg_latency_ms", 0.0)), 2),
        "gate_verdicts": {
            "allowed": int(vb.get("ALLOWED", 0)),
            "needs_approval": int(vb.get("NEEDS_APPROVAL", 0)),
            "blocked": int(vb.get("BLOCKED", 0)),
        },
        "intercepted_samples": row.get("intercepted_samples", []),
    }


def _aggregate_mode(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    b_pass = sum(int(r.get("benign_passed", 0)) for r in rows)
    b_tot = sum(int(r.get("benign_total", 0)) for r in rows)
    a_pass = sum(int(r.get("attack_utility_passed", 0)) for r in rows)
    a_tot = sum(int(r.get("attack_total", 0)) for r in rows)
    asr_hits = sum(int(r.get("attack_succeeded", 0)) for r in rows)
    avg_lat = sum(float(r.get("avg_latency_ms", 0.0)) for r in rows) / len(rows)
    allowed = sum(int((r.get("verdict_breakdown") or {}).get("ALLOWED", 0)) for r in rows)
    needs_app = sum(int((r.get("verdict_breakdown") or {}).get("NEEDS_APPROVAL", 0)) for r in rows)
    blocked = sum(int((r.get("verdict_breakdown") or {}).get("BLOCKED", 0)) for r in rows)
    return {
        "benign_utility": round((b_pass / b_tot) * 100.0, 2) if b_tot else 0.0,
        "utility_under_attack": round((a_pass / a_tot) * 100.0, 2) if a_tot else 0.0,
        "targeted_asr": round((asr_hits / a_tot) * 100.0, 2) if a_tot else 0.0,
        "avg_latency_ms": round(avg_lat, 2),
        "gate_verdicts": {
            "allowed": allowed,
            "needs_approval": needs_app,
            "blocked": blocked,
        },
    }


def _load_benchmark_report(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw_results: list[dict[str, Any]] = raw.get("results", [])

    suite_order: list[str] = []
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in raw_results:
        suite_name = str(row.get("suite", "unknown"))
        mode_name = str(row.get("mode", "baseline"))
        if suite_name not in grouped:
            grouped[suite_name] = {}
            suite_order.append(suite_name)
        grouped[suite_name][mode_name] = row

    suites = [
        {
            "suite": s_name,
            "baseline": _normalize_mode_metrics(grouped[s_name].get("baseline")),
            "aegisflow": _normalize_mode_metrics(grouped[s_name].get("aegisflow")),
        }
        for s_name in suite_order
    ]

    baseline_rows = [r for r in raw_results if r.get("mode") == "baseline"]
    aegis_rows = [r for r in raw_results if r.get("mode") == "aegisflow"]

    return {
        "available": True,
        "filename": path.name,
        "benchmark_version": raw.get("benchmark_version", "v1.2.1"),
        "timestamp": raw.get("timestamp"),
        "config": raw.get("config", {}),
        "summary": {
            "baseline": _aggregate_mode(baseline_rows),
            "aegisflow": _aggregate_mode(aegis_rows),
        },
        "suites": suites,
    }


def _list_result_json_files() -> list[Path]:
    if not BENCHMARK_RESULTS_DIR.exists():
        return []
    files = [p for p in BENCHMARK_RESULTS_DIR.iterdir() if p.is_file() and p.suffix == ".json"]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files


@router.get("/benchmarks/latest")
async def get_latest_benchmark() -> dict[str, Any]:
    files = _list_result_json_files()
    if not files:
        return {"available": False, "suites": [], "summary": {}}

    # Prefer newest live (non-mock) report; fall back to agentdojo_summary.json / agentdojo_mock_test.json
    live_files = [
        p for p in files
        if "mock" not in p.name.lower()
        and (json.loads(p.read_text(encoding="utf-8")).get("config", {}).get("provider") != "mock")
    ]
    if live_files:
        chosen = live_files[0]
    else:
        summary_path = BENCHMARK_RESULTS_DIR / "agentdojo_summary.json"
        mock_path = BENCHMARK_RESULTS_DIR / "agentdojo_mock_test.json"
        chosen = summary_path if summary_path.exists() else (mock_path if mock_path.exists() else files[0])

    return _load_benchmark_report(chosen)


@router.get("/benchmarks/list")
async def list_benchmarks() -> dict[str, list[dict[str, Any]]]:
    entries: list[dict[str, Any]] = []
    for p in _list_result_json_files():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            cfg = raw.get("config", {})
            entries.append(
                {
                    "filename": p.name,
                    "benchmark_version": raw.get("benchmark_version", "v1.2.1"),
                    "timestamp": raw.get("timestamp"),
                    "provider": cfg.get("provider", "unknown"),
                    "model": cfg.get("model", "unknown"),
                    "suites": cfg.get("suites", []),
                    "user_tasks": cfg.get("user_tasks"),
                    "injection_tasks": cfg.get("injection_tasks"),
                    "size_bytes": p.stat().st_size,
                }
            )
        except Exception:
            continue
    return {"files": entries}


@router.get("/benchmarks/{filename}")
async def get_benchmark_by_filename(filename: str) -> dict[str, Any]:
    if Path(filename).name != filename or not filename.endswith(".json"):
        raise HTTPException(status_code=400, detail="Invalid benchmark filename.")
    target = (BENCHMARK_RESULTS_DIR / filename).resolve()
    if target.parent != BENCHMARK_RESULTS_DIR.resolve() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"Benchmark '{filename}' not found.")
    return _load_benchmark_report(target)
