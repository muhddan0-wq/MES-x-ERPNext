from __future__ import annotations

import frappe

DEFAULT_MAX_LIST_ROWS = 50
DEFAULT_TOKEN_TTL_MINUTES = 60


def get_settings():
    """BIL Settings, cached per request. Falls back to defaults on a site that has not migrated it yet."""
    try:
        return frappe.get_cached_doc("BIL Settings")
    except frappe.DoesNotExistError:
        return frappe._dict(enabled=1, default_model=None, log_read_actions=0,
                            approval_token_ttl_minutes=DEFAULT_TOKEN_TTL_MINUTES,
                            max_list_rows=DEFAULT_MAX_LIST_ROWS)
