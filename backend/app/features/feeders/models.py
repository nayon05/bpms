from sqlalchemy import BigInteger, Boolean, ForeignKey, Identity, String, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.shared.orm import TimestampMixin


class Feeder(TimestampMixin, Base):
    __tablename__ = "feeders"
    __table_args__ = (UniqueConstraint("grid_id", "code", name="uq_feeders_grid_code"),)
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    grid_id: Mapped[int] = mapped_column(ForeignKey("grids.id", ondelete="RESTRICT"))
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true())
