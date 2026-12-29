"""Module defining SQLAlchemy model of Users."""

from datetime import datetime, date

from flask_login import UserMixin
from sqlalchemy import String, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from personalhq.models.subscriptions import SubscriptionStatus
from personalhq.extensions import db, bcrypt


class User(UserMixin, db.Model):
    """Class representing table Users in database."""
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)

    email: Mapped[str] = mapped_column(unique=True, nullable=False)
    stripe_customer_id: Mapped[str | None] = mapped_column(unique=True, nullable=True)
    first_name: Mapped[str] = mapped_column(nullable=False)
    last_name: Mapped[str] = mapped_column(nullable=False)
    password: Mapped[str] = mapped_column(nullable=False)
    last_login: Mapped[datetime | None]
    date_of_birth: Mapped[date | None]
    life_expectancy: Mapped[int | None]
    timezone: Mapped[str] = mapped_column(default="UTC", server_default="UTC")
    day_reset_hour: Mapped[int] = mapped_column(default=3, server_default="3")
    # Whether Kairos may move the reset hour. Off once the user picks an hour themselves.
    day_reset_auto: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Tracks if the user manually ended their day early
    day_closed_on: Mapped[date | None] = mapped_column(nullable=True)
    # How much the user wants from today: full, light or rest. Only valid on day_size_on.
    day_size: Mapped[str] = mapped_column(String(10), default="full", server_default="full")
    day_size_on: Mapped[date | None]
    last_active_on: Mapped[date | None]
    # The last day before a longer gap. Cleared once the welcome back is dismissed.
    away_since: Mapped[date | None]
    # Local hour for the optional email nudge. None means off.
    nudge_hour: Mapped[int | None]
    # The day the daily question was answered or put away
    invite_closed_on: Mapped[date | None]
    nudges_unanswered: Mapped[int] = mapped_column(default=0, server_default="0")

    subscriptions = relationship("Subscription",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="dynamic"
    )
    habits = relationship("Habit",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    time_buckets = relationship("TimeBucket",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    core_themes = relationship("CoreTheme",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    emotional_values = relationship("EmotionalValue",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    tasks = relationship("Task",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    brain_dumps = relationship("BrainDump",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    focus_sessions = relationship("FocusSession",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    identities = relationship("Identity",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    journals = relationship("Journal",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    daily_notes = relationship("DailyNote",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    

    def check_password(self, password: str) -> bool:
        """Verifies if the provided plain-text password matches the hash."""
        return bcrypt.check_password_hash(self.password, password)

    @property
    def active_plan(self):
        """Returns the name of the user's currently active plan, or 'Basic' if none."""
        active_sub = self.subscriptions.filter_by(status=SubscriptionStatus.ACTIVE).first()
        if active_sub and active_sub.plan:
            return active_sub.plan.name.lower()
        return 'basic'
    
    @property
    def active_subscription(self):
        """Returns the user's currently active Subscription record."""
        from personalhq.models.subscriptions import SubscriptionStatus
        return self.subscriptions.filter_by(status=SubscriptionStatus.ACTIVE).first()

    @property
    def access_level(self):
        """Returns the user's numeric access level based on their active plan.
        1 = Basic, 2 = Pro, 3 = Limitless, 4 = Lifetime
        """
        from personalhq.models.subscriptions import SubscriptionStatus
        active_sub = self.subscriptions.filter_by(status=SubscriptionStatus.ACTIVE).first()
        if active_sub and active_sub.plan:
            return active_sub.plan.access_level
        return 1 # Default to Basic

    def __init__(self, email: str,
                 first_name: str,
                 last_name: str,
                 password: str):
        self.email = email
        self.first_name = first_name
        self.last_name = last_name
        self.last_login = datetime.now()
        self.password = bcrypt.generate_password_hash(password).decode('utf-8')

    def __repr__(self):
        return (
            f'<User {self.id} - {self.first_name} {self.last_name}>'
            f' {self.email}'
            f' {self.last_login}'
        )
    
    
