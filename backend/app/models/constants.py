"""Supported persisted status values."""

# Students use anonymous access and have no persisted identity or account.
ACTIVE_ROLES = ("admin", "faculty", "lab_assistant", "student")
USER_ROLES = ("admin", "faculty", "lab_assistant")  # Historical maintenance actors
COMPUTER_STATUSES = ("healthy", "attention", "critical", "offline", "unchecked")
FAULT_SEVERITIES = ("unknown", "low", "medium", "high", "critical")
FAULT_STATUSES = ("open", "in_progress", "resolved", "escalated")
INPUT_METHODS = ("wispr_flow_dictation", "manual", "monitoring_agent", "other_voice")
REPAIR_VERIFICATION_STATUSES = ("unverified", "verified", "failed")
DIAGNOSTIC_RESULTS = ("passed", "failed", "warning", "unknown", "unsupported")
DIAGNOSTIC_SOURCES = ("agent", "manual", "sample")

DIAGNOSTIC_CHECK_NAMES = frozenset(
    {
        "mysql_installed",
        "mysql_service_running",
        "mysql_connection",
        "mysql_query_execution",
        "python_installed",
        "java_installed",
        "java_compiler_available",
        "java_program_execution",
        "python_program_execution",
        "jupyter_installed",
        "numpy_installed",
        "pandas_installed",
        "sklearn_installed",
        "nodejs_installed",
        "browser_available",
        "network_connected",
        "disk_space",
        "cpu_usage",
        "ram_usage",
    }
)
