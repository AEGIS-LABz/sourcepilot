"""Research execution with persisted, reconnectable progress and revision-safe promotion."""
import asyncio
import inspect
import logging

from fastapi import HTTPException

from app.db.factory import open_store
from app.optimiser.solver import optimise_procurement
from app.quotation.auditor import enrich_quotation_with_market_benchmarks
from app.research.coordinator import ResearchOrchestrator

TASKS = set()


def launch_research_job(user, project_id, state, client, run_id, depth="standard"):
    async def execute():
        queue = asyncio.Queue()
        async def persist_events():
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=30)
                except TimeoutError:
                    event = {"event": "heartbeat", "data": {}}
                    queue.put_nowait(event)
                    continue
                try:
                    if event is None:
                        return
                    async with open_store(user) as store:
                        run = await store.get_research_run(run_id)
                        if run and run["status"] == "running":
                            await store.append_research_event(run_id, event)
                finally:
                    queue.task_done()
        writer = asyncio.create_task(persist_events())
        def emit(name, data):
            queue.put_nowait({"event": name, "data": data})
        status, error = "completed", None
        try:
            orchestrator = ResearchOrchestrator(client=client)
            sig = inspect.signature(orchestrator.research_requirements)
            kwargs = {"emit": emit}
            if "depth" in sig.parameters:
                kwargs["depth"] = depth
            offers, matches, telemetry = await orchestrator.research_requirements(
                state["requirements"], state["constraints"], **kwargs)
            opt = await asyncio.to_thread(optimise_procurement, project_id,
                state["requirements"], offers, matches, state["constraints"])
            telemetry.optimisation_duration_ms = opt.duration_ms
            quotation = state["quotation"]
            if quotation:
                quotation = enrich_quotation_with_market_benchmarks(quotation, state["requirements"], offers, matches)
            async with open_store(user) as store:
                run = await store.get_research_run(run_id)
                if not run or run["status"] != "running":
                    status = run["status"] if run else "cancelled"
                else:
                    await store.save_research_and_optimisation(project_id, offers, matches, telemetry, opt,
                        quotation=quotation, expected_revision=state["input_revision"])
                    from app.db.monitoring import record_research_observations
                    await record_research_observations(store, project_id, offers)
                    emit("optimisation_complete", {"optimisation_run_id": opt.optimisation_run_id,
                        "solver_status": opt.solver_status, "plans_count": len(opt.plans)})
        except HTTPException as exc:
            status = "superseded" if exc.status_code == 409 else "failed"
            error = str(exc.detail)
            emit("api_error", {"error": error})
        except Exception as exc:
            logging.getLogger("sourcepilot.research").error("research_failed run_id=%s error_type=%s", run_id, type(exc).__name__)
            status, error = "failed", "Research did not complete. Review progress and credit usage before retrying."
            emit("api_error", {"error": error})
        finally:
            queue.put_nowait(None)
            try:
                await writer
            except Exception:
                status, error = "failed", "Research progress could not be saved. Review the run before retrying."
            async with open_store(user) as store:
                await store.finish_research_run(run_id, status, error=error)
    task = asyncio.create_task(execute())
    TASKS.add(task)
    task.add_done_callback(TASKS.discard)
