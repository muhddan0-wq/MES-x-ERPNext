# POST /api/method/mes_sf_badge  {operator, employee}
# Station sign-in: the person scans their ID badge (Employee ID, attendance device ID or full name).
# Returns the ERPNext Employee who will be recorded on every scan, issue, time log and report from this station.
# F0 token mode (MES Shopfloor Settings.require_operator_token): the operator is the ERPNext user linked to the
# badge's Employee (User ID), not the email the browser sends; the reply carries a short-lived operator_token that
# every later mes_* call must send. Only its hash is stored (MES Operator Session).
if M["token_mode"](M):
    emp = M["employee"](M, True)
    user = frappe.db.get_value("Employee", emp["id"], "user_id")
    if not user:
        frappe.throw("Employee %s %s has no ERPNext user (Employee > User ID); a supervisor must link one before this badge can sign in"
                     % (emp["id"], emp["name"]), frappe.PermissionError)
    issued = M["issue_token"](M, user, emp)
    M["session"] = frappe.db.get_value(M["SF"]["SESSION_DT"], issued["session"],
                                       ["name", "user", "employee", "station_user", "expires_on", "revoked"], as_dict=True)
    who = M["operator"](M)                     # the new session's user and roles; refused here rolls the session back
    frappe.response["message"] = {"ok": True, "employee": emp, "operator": who, "operator_token": issued["token"],
                                  "token_expires_on": issued["expires_on"]}
else:
    who = M["operator"](M)
    emp = M["employee"](M, True)
    frappe.response["message"] = {"ok": True, "employee": emp, "operator": who}
