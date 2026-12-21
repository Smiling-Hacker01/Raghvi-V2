"""Seed default subscription plans."""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.models.subscription import SubscriptionPlan


async def seed_plans():
    """Seed default subscription plans."""

    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # Active catalog shown in the app. Premium is sold as two Google Play plans
    # (monthly / annual); the Play Console is the source of truth for the price the
    # user is actually charged, so price_inr here is for display/admin reference.
    plans = [
        {
            "id": "free",
            "name": "Free",
            "description": "Chat with Raghvi, plus a 7-day trial of the premium features",
            "price_usd": 0.0,
            "price_inr": 0.0,
            "billing_cycle": "monthly",
            "max_custom_voices": 0,
            "supported_languages": "en,hi",
        },
        {
            "id": "premium_monthly",
            "name": "Raghvi Premium (Monthly)",
            "description": (
                "Everything in Raghvi: meeting scheduling, email & WhatsApp, daily "
                "briefings, and the premium cloned voice."
            ),
            "price_usd": 0.0,
            "price_inr": 299.0,
            "billing_cycle": "monthly",
            "play_product_id": "raghvi_premium_monthly",
            "max_custom_voices": 3,
            "supported_languages": "en,hi",
            "priority_support": True,
        },
        {
            "id": "premium_annual",
            "name": "Raghvi Premium (Annual)",
            "description": "All Premium features, billed yearly — save ₹589 a year.",
            "price_usd": 0.0,
            "price_inr": 2999.0,
            "billing_cycle": "yearly",
            "play_product_id": "raghvi_premium_annual",
            "max_custom_voices": 3,
            "supported_languages": "en,hi",
            "priority_support": True,
        },
    ]

    # Legacy USD/Stripe tiers that predate the Play Billing catalog — hide them.
    deactivate_ids = ["pro", "premium", "platinum"]

    async with async_session() as session:
        for plan_data in plans:
            existing = await session.scalar(
                select(SubscriptionPlan).where(SubscriptionPlan.id == plan_data["id"])
            )
            if existing:
                for field, value in plan_data.items():
                    setattr(existing, field, value)
                existing.is_active = True
                print(f"~ Updated plan '{plan_data['id']}'")
            else:
                session.add(SubscriptionPlan(**plan_data))
                print(f"+ Created plan '{plan_data['id']}'")

        for plan_id in deactivate_ids:
            existing = await session.scalar(
                select(SubscriptionPlan).where(SubscriptionPlan.id == plan_id)
            )
            if existing and existing.is_active:
                existing.is_active = False
                print(f"- Deactivated legacy plan '{plan_id}'")

        await session.commit()

    await engine.dispose()
    print("\n✓ Seeding complete!")


if __name__ == "__main__":
    asyncio.run(seed_plans())
