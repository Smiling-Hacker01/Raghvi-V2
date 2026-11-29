"""Concurrency safety for subscription create (user_id is unique).

create_subscription uses get-or-create and, on a losing insert race, catches
IntegrityError, rolls back, and upgrades the row the other request created — the
same proven pattern as ChatService.get_or_create_conversation. The real race is
only reproducible against PostgreSQL; here we assert the get-or-create invariant.
"""

from sqlalchemy import func, select

from app.models.subscription import UserSubscription
from app.services.subscription_service import SubscriptionService


async def test_repeated_create_yields_single_subscription(test_session, user):
    await SubscriptionService.create_subscription(
        user_id=str(user.id), plan_id="pro", session=test_session
    )
    await SubscriptionService.create_subscription(
        user_id=str(user.id), plan_id="premium", session=test_session
    )

    count = await test_session.scalar(
        select(func.count(UserSubscription.id)).where(UserSubscription.user_id == str(user.id))
    )
    assert count == 1

    sub = await SubscriptionService.get_user_subscription(str(user.id), test_session)
    assert sub.plan_id == "premium"
