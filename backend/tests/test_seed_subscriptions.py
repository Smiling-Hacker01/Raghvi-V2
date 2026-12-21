"""The seeded plan catalog, which every server start writes to the database."""

import re
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models.subscription import SubscriptionPlan
from scripts import seed_subscriptions


async def test_seed_updates_an_old_annual_price(tmp_path, monkeypatch):
    """Existing databases move to the current price, and the saving we quote is true."""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'seed.db').as_posix()}"
    monkeypatch.setattr(
        seed_subscriptions, "get_settings", lambda: SimpleNamespace(database_url=url)
    )
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(SubscriptionPlan.__table__.create)
        async with AsyncSession(engine) as session:
            session.add(
                SubscriptionPlan(id="premium_annual", name="Old", price_usd=0.0, price_inr=2990.0)
            )
            await session.commit()

        await seed_subscriptions.seed_plans()

        async with AsyncSession(engine) as session:
            plans = {p.id: p for p in await session.scalars(select(SubscriptionPlan))}
    finally:
        await engine.dispose()

    monthly, annual = plans["premium_monthly"], plans["premium_annual"]
    assert monthly.price_inr == 299
    assert annual.price_inr == 2999
    saving = re.search(r"save ₹(\d+)", annual.description)
    assert saving and int(saving.group(1)) == monthly.price_inr * 12 - annual.price_inr
