import frappe

SERIES_ROLE_MAP = {
    "CUMMINS./.YYYY./.###": "CUMMINS",
    "MG/2026-27/.####": "MG",
}


def series_permission_query_conditions(user=None):
    user = user or frappe.session.user
    roles = frappe.get_roles(user)

    if user == "Administrator" or BYPASS_ROLES & set(roles):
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


def series_has_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    roles = frappe.get_roles(user)

    if user == "Administrator" or BYPASS_ROLES & set(roles):
        return None

    required_role = SERIES_ROLE_MAP.get(doc.naming_series)
    if required_role and required_role not in roles:
        return False

    return None


ROLE_FIELD = "custom_user_role"

GROUP_ROLES = ["Cummins Phaltan", "Titan Warehouse", "Mailit Admin", "Mailit HR"]

BYPASS_ROLES = {"System Manager"}

DIRECT_DOCTYPES = ["Item", "Customer", "Supplier"]

VIA_PARTY = {
    "Sales Order": ("customer", "Customer"),
    "Sales Invoice": ("customer", "Customer"),
    "Delivery Note": ("customer", "Customer"),
    "Purchase Order": ("supplier", "Supplier"),
    "Purchase Invoice": ("supplier", "Supplier"),
    "Purchase Receipt": ("supplier", "Supplier"),
}

ADDRESS_PARTY_DOCTYPES = ("Customer", "Supplier")

ALL_DOCTYPES = DIRECT_DOCTYPES + list(VIA_PARTY) + ["Address"]


def _has_role_field(doctype):
    try:
        return frappe.db.has_column(doctype, ROLE_FIELD)
    except Exception:
        return False


def _user_groups(user=None):
    user = user or frappe.session.user
    if user in ("Administrator", "Guest"):
        return []
    roles = set(frappe.get_roles(user))
    if BYPASS_ROLES & roles:
        return []
    return [r for r in GROUP_ROLES if r in roles]


def _in_clause(groups):
    return ", ".join(frappe.db.escape(g) for g in groups)



def _address_party_doctypes():
    return [dt for dt in ADDRESS_PARTY_DOCTYPES if _has_role_field(dt)]


def _address_party_links(doc):
    party_dts = _address_party_doctypes()
    return [
        (row.link_doctype, row.link_name)
        for row in (doc.get("links") or [])
        if row.link_doctype in party_dts and row.link_name
    ]


def _address_allowed(doc, groups):

    links = _address_party_links(doc)
    if not links:
        return True
    for link_dt, link_name in links:
        if frappe.db.get_value(link_dt, link_name, ROLE_FIELD) in groups:
            return True
    return False


def _address_query_condition(groups):
    party_dts = _address_party_doctypes()
    if not party_dts:
        return ""

    in_list = _in_clause(groups)
    party_dt_list = ", ".join(frappe.db.escape(dt) for dt in party_dts)

    allowed_parties = " or ".join(
        f"(`dl2`.`link_doctype` = {frappe.db.escape(dt)} and `dl2`.`link_name` in "
        f"(select `name` from `tab{dt}` where `{ROLE_FIELD}` in ({in_list})))"
        for dt in party_dts
    )

    return (
        "("
        # address not linked to any Customer / Supplier -> visible
        "not exists (select 1 from `tabDynamic Link` `dl1` "
        "where `dl1`.`parenttype` = 'Address' and `dl1`.`parentfield` = 'links' "
        "and `dl1`.`parent` = `tabAddress`.`name` "
        f"and `dl1`.`link_doctype` in ({party_dt_list}))"
        " or "
        # linked to at least one Customer / Supplier of the user's group -> visible
        "exists (select 1 from `tabDynamic Link` `dl2` "
        "where `dl2`.`parenttype` = 'Address' and `dl2`.`parentfield` = 'links' "
        "and `dl2`.`parent` = `tabAddress`.`name` "
        f"and ({allowed_parties}))"
        ")"
    )


# ------------------------------- Hook methods ------------------------------

def get_permission_query_conditions(user=None, doctype=None):
    groups = _user_groups(user)
    if not groups or not doctype:
        return ""

    in_list = _in_clause(groups)

    if doctype == "Address":
        return _address_query_condition(groups)

    if doctype in DIRECT_DOCTYPES:
        if not _has_role_field(doctype):
            return ""
        return f"`tab{doctype}`.`{ROLE_FIELD}` in ({in_list})"

    if doctype in VIA_PARTY:
        party_field, party_dt = VIA_PARTY[doctype]
        if not _has_role_field(party_dt):
            return ""
        return (
            f"`tab{doctype}`.`{party_field}` in "
            f"(select `name` from `tab{party_dt}` where `{ROLE_FIELD}` in ({in_list}))"
        )

    return ""


def has_permission(doc, ptype=None, user=None, **kwargs):
    groups = _user_groups(user)
    if not groups:
        return None

    doctype = doc.doctype

    if doctype == "Address":
        return None if _address_allowed(doc, groups) else False

    if doctype in DIRECT_DOCTYPES:
        if not _has_role_field(doctype):
            return None
        doc_role = doc.get(ROLE_FIELD)
        if not doc_role and doc.is_new():
            return None
        return doc_role in groups or False

    if doctype in VIA_PARTY:
        party_field, party_dt = VIA_PARTY[doctype]
        if not _has_role_field(party_dt):
            return None
        party = doc.get(party_field)
        if not party:
            return None
        party_role = frappe.db.get_value(party_dt, party, ROLE_FIELD)
        return party_role in groups or False

    return None


def set_role_on_new(doc, method=None):
    groups = _user_groups()
    if len(groups) == 1 and _has_role_field(doc.doctype) and not doc.get(ROLE_FIELD):
        doc.set(ROLE_FIELD, groups[0])


def validate_party_role(doc, method=None):
    groups = _user_groups()
    if not groups:
        return

    if doc.doctype == "Address":
        if not _address_allowed(doc, groups):
            frappe.throw(
                "You are not allowed to use an Address linked to a Customer/Supplier "
                f"outside your group ({', '.join(groups)}).",
                frappe.PermissionError,
            )
        return

    if doc.doctype not in VIA_PARTY:
        return
    party_field, party_dt = VIA_PARTY[doc.doctype]
    if not _has_role_field(party_dt):
        return
    party = doc.get(party_field)
    if party and frappe.db.get_value(party_dt, party, ROLE_FIELD) not in groups:
        frappe.throw(
            f"You are not allowed to use {party_dt} {frappe.bold(party)}: "
            f"it does not belong to your group ({', '.join(groups)}).",
            frappe.PermissionError,
        )