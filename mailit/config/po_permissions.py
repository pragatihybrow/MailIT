import frappe

SERIES_ROLE_MAP = {
    "CUMMINS./.YYYY./.###": "CUMMINS",
    "MG/2026-27/.####": "MG",
}

BYPASS_ROLES = {"System Manager"}


def _is_bypass(user, roles):
    return user == "Administrator" or bool(BYPASS_ROLES & set(roles))


def get_permission_query_conditions(user=None):
    """Hide restricted series from list view, reports, link searches."""
    user = user or frappe.session.user
    roles = frappe.get_roles(user)

    if _is_bypass(user, roles):
        return ""

    conditions = []
    for series, role in SERIES_ROLE_MAP.items():
        if role not in roles:
            conditions.append(
                "ifnull(`tabPurchase Order`.`naming_series`, '') != {0}".format(
                    frappe.db.escape(series)
                )
            )

    return " and ".join(conditions)


def has_permission(doc, ptype=None, user=None, **kwargs):
    """Block opening a single PO by URL if its series is restricted."""
    user = user or frappe.session.user
    roles = frappe.get_roles(user)

    if _is_bypass(user, roles):
        return None  

    required_role = SERIES_ROLE_MAP.get(doc.naming_series)
    if required_role and required_role not in roles:
        return False

    return None  