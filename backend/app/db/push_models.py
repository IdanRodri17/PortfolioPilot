"""Web Push subscriptions (V51).

One row per browser or installed app that said yes to notifications. A user
can have several (phone + laptop), so this is its own table, not a column on
User. Having a row is the opt-in: the Settings switch creates or deletes it.

The endpoint URL is unique: the same browser re-subscribing updates its row
instead of adding a second one, and a push service's 404/410 deletes it.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.sql import func

from app.db.base import Base


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint = Column(String, nullable=False, unique=True)
    p256dh = Column(String, nullable=False)
    auth = Column(String, nullable=False)
    user_agent = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_sent_at = Column(DateTime(timezone=True), nullable=True)
