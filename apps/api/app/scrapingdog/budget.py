"""Owner-scoped durable reservations for every paid provider dispatch, including retries."""
from app.config import get_settings
from app.db.factory import open_store
from app.scrapingdog.client import ScrapingdogClient
from datetime import datetime, timezone
from sqlalchemy import select
from app.db.store import ProviderQuotaRow, ProviderReservationRow


def budgeted_client(user, credit_budget=None):
    client = ScrapingdogClient(credit_budget)
    async def before_dispatch(credits):
        async with open_store(user) as store:
            return await store.reserve_provider_credits(credits, get_settings().scrapingdog_daily_credit_budget)
    async def after_dispatch(reservation, known_credits, outcome):
        async with open_store(user) as store:
            await store.settle_provider_credits(reservation, known_credits, outcome)
    client.before_dispatch = before_dispatch
    client.after_dispatch = after_dispatch
    return client


async def provider_usage(store):
    day = datetime.now(timezone.utc).date().isoformat()
    if hasattr(store, "_request"):
        quotas = await store._request("GET", "sourcepilot_provider_daily_quotas", params={
            "owner_id": f"eq.{store.workspace_id}", "day": f"eq.{day}", "limit": "1"})
        reservations = await store._request("GET", "sourcepilot_provider_credit_reservations", params={
            "owner_id": f"eq.{store.workspace_id}", "order": "created_at.desc", "limit": "50"})
        reserved = quotas[0]["reserved_credits"] if quotas else 0
    else:
        quota = (await store.session.execute(select(ProviderQuotaRow).where(
            ProviderQuotaRow.workspace_id == store.workspace_id, ProviderQuotaRow.day == day))).scalar_one_or_none()
        reserved = quota.reserved_credits if quota else 0
        rows = (await store.session.execute(select(ProviderReservationRow).where(
            ProviderReservationRow.workspace_id == store.workspace_id).order_by(ProviderReservationRow.created_at.desc()).limit(50))).scalars().all()
        reservations = [{"id": row.id, "reserved_credits": row.reserved_credits,
            "actual_known_credits": row.actual_known_credits, "outcome": row.outcome,
            "created_at": row.created_at.isoformat()} for row in rows]
    daily_limit = get_settings().scrapingdog_daily_credit_budget
    return {"day_utc": day, "daily_limit": daily_limit, "reserved_credits": reserved,
        "remaining_allowance": max(0, daily_limit - reserved), "reservations": reservations,
        "note": "Conservative per-buyer allowance; reservations are retained after dispatch. Historical recorded charges may be rate-table estimates; new invoice-specific charges stay unconfirmed. Resets at 00:00 UTC (05:30 IST)."}
