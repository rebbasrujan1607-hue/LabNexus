"""SQLAlchemy model registry. Import all models before creating metadata."""

from app.models.base import Base
from app.models.agent_credential import AgentCredential
from app.models.computer import Computer
from app.models.diagnostic import Diagnostic
from app.models.exam_profile import ExaminationProfile
from app.models.fault import Fault
from app.models.knowledge import KnowledgeBaseEntry
from app.models.lab import Laboratory
from app.models.repair import Repair
from app.models.user import User
from app.models.monitoring_session import MonitoringOperatorSession
from app.models.agent_enrollment import AgentEnrollment
from app.models.monitoring_telemetry import (AgentMonitoringCapability, CloudAgentReport, DiagnosticState,
    MonitoringSnapshot, ResourceSample, ResourceSampleBucket)
from app.models.monitoring_icons import ComputerIcon, MonitoringIcon

__all__ = [
    "Base",
    "AgentCredential",
    "Computer",
    "Diagnostic",
    "ExaminationProfile",
    "Fault",
    "KnowledgeBaseEntry",
    "Laboratory",
    "Repair",
    "User",
    "MonitoringOperatorSession",
    "AgentEnrollment",
    "MonitoringSnapshot",
    "AgentMonitoringCapability",
    "CloudAgentReport",
    "ResourceSample",
    "DiagnosticState",
    "ResourceSampleBucket",
    "ComputerIcon", "MonitoringIcon",
]

from app.models.complaint import Complaint, StaffAccount, StaffLab, StaffSession
__all__ += ["Complaint", "StaffAccount", "StaffLab", "StaffSession"]

from app.models.cloud_access import CloudStaffIdentity, CloudStudentGrant, CloudRateBucket
__all__ += ["CloudStaffIdentity", "CloudStudentGrant", "CloudRateBucket"]
