"""Visibility, reports, moderation actions and limits."""

VISIBILITIES = ("visible", "hidden")

REPORT_TARGETS = ("incident", "event")
REPORT_STATUSES = ("open", "actioned", "dismissed")

REASONS = (
    "spam",
    "abuse",
    "personal_info",
    "unsafe_or_illegal",
    "fake_or_irrelevant",
    "other",
)

MOD_ACTIONS = (
    "hide",
    "restore",
    "dismiss",
    "ban",
    "unban",
    "model_warn",
    "model_error",
)

REPORT_DETAIL_MAX = 280
MOD_NOTE_MAX = 500

MODERATION_WARNINGS_PER_HOUR = 5
REPORTS_PER_HOUR = 10
MODERATION_TIMEOUT_S = 5
