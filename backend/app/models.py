"""Import every ORM model so Base.metadata is complete (used by Alembic and drift tests)."""

from app.features.admin_delegation.models import AdminDelegationVersion  # noqa: F401
from app.features.anomalies.models import AnomalyDetection, AnomalyFlatRunVersion  # noqa: F401
from app.features.audit.models import AuditLog  # noqa: F401
from app.features.auth.models import RefreshToken  # noqa: F401
from app.features.data_entry.models import HourlyPowerEntry, HourlyPowerEntryRevision  # noqa: F401
from app.features.eligibility.models import EligibilityPolicyVersion  # noqa: F401
from app.features.feeders.models import Feeder  # noqa: F401
from app.features.forecasting.models import (  # noqa: F401
    ModelVersion,
    PowerForecast,
    TargetDefinition,
    TrainingRun,
)
from app.features.grids.models import Grid  # noqa: F401
from app.features.holiday_coverage.models import HolidayCoverageVersion  # noqa: F401
from app.features.jobs.models import BackgroundJob, WorkerStatus  # noqa: F401
from app.features.network_assignments.models import FeederPbsAssignment  # noqa: F401
from app.features.operational_schedules.models import (  # noqa: F401
    OperationalSchedule,
    OperationalScheduleVersion,
    PbsOperationalScheduleAssignment,
)
from app.features.organizations.models import Organization  # noqa: F401
from app.features.pbs.models import Pbs  # noqa: F401
from app.features.report_access.models import ReportViewerPbsGrant  # noqa: F401
from app.features.tou_schedules.models import (  # noqa: F401
    PbsTouAssignment,
    TouHolidayEntry,
    TouSchedule,
    TouScheduleVersionRow,
    TouTimeBandRow,
)
from app.features.users.models import Permission, Role, User, role_permissions, user_roles  # noqa: F401
from app.features.zones.models import Zone  # noqa: F401
