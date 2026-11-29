"""Endpoint-by-endpoint parity between the old role guards and the new permissions.

``LEGACY_GUARDS`` is a frozen snapshot of each route's guard before permissions
existed.  The built-in roles (مدير / شيخ / مدقق مالي) must allow exactly what
the old admin / sheikh / auditor roles allowed, apart from the documented
exceptions below.
"""
import unittest

from fastapi.routing import APIRoute

from app.main import app
from app.permissions import ALL_PERMISSIONS, SYSTEM_ROLE_DEFAULTS, normalize_permissions
from app.routers.auth import get_current_user_depends, get_tenant_context

LEGACY_GUARDS = {
    ("PATCH", "/attendance/{attendance_id}"): "member",
    ("POST", "/attendance/upsert"): "member",
    ("POST", "/attendance/batch"): "member",
    ("GET", "/audit-logs"): "admin",
    ("POST", "/auth/login"): "public",
    ("POST", "/auth/refresh"): "public",
    ("POST", "/auth/revoke-device"): "public",
    ("POST", "/auth/logout"): "user",
    ("POST", "/auth/signup"): "public",
    ("POST", "/auth/tahfiz"): "user",
    ("GET", "/auth/me"): "user",
    ("POST", "/auth/default-tahfiz"): "user",
    ("GET", "/competitions"): "staff",
    ("GET", "/competitions/students"): "admin",
    ("GET", "/competitions/public/{token}"): "public",
    ("GET", "/competitions/student/{student_id}"): "staff",
    ("POST", "/competitions"): "admin",
    ("GET", "/competitions/{competition_id}"): "staff",
    ("PUT", "/competitions/{competition_id}"): "admin",
    ("PATCH", "/competitions/{competition_id}/status"): "admin",
    ("POST", "/competitions/{competition_id}/public-link"): "admin",
    ("PUT", "/competitions/{competition_id}/whatsapp"): "admin",
    ("POST", "/competitions/{competition_id}/whatsapp/send"): "admin",
    ("POST", "/competitions/{competition_id}/participants"): "admin",
    ("DELETE", "/competitions/{competition_id}/participants/{participant_id}"): "admin",
    ("POST", "/competitions/{competition_id}/entries"): "staff",
    ("POST", "/feedback"): "member",
    ("GET", "/platform/feedback"): "super",
    ("PATCH", "/platform/feedback/{feedback_id}"): "super",
    ("GET", "/finance/settings"): "finance",
    ("GET", "/finance/overview"): "finance",
    ("GET", "/finance/expenses"): "finance",
    ("GET", "/finance/expenses/export"): "finance",
    ("POST", "/finance/expenses"): "admin",
    ("PATCH", "/finance/expenses/{expense_id}"): "admin",
    ("DELETE", "/finance/expenses/{expense_id}"): "admin",
    ("GET", "/invitations/"): "admin",
    ("POST", "/invitations/"): "admin",
    ("GET", "/invitations/preview/{token}"): "public",
    ("POST", "/invitations/register/{token}"): "public",
    ("POST", "/invitations/accept/{token}"): "user",
    ("DELETE", "/invitations/{invitation_id}"): "admin",
    ("POST", "/invitations/{invitation_id}/resend"): "admin",
    ("GET", "/student-custom-fields"): "member",
    ("POST", "/student-custom-fields"): "member",
    ("PUT", "/student-custom-fields/{field_id}"): "member",
    ("PUT", "/students/{student_id}/custom-field-values"): "member",
    ("GET", "/student-categories"): "admin",
    ("POST", "/student-categories"): "admin",
    ("PUT", "/student-categories/{category_id}"): "admin",
    ("DELETE", "/student-categories/{category_id}"): "admin",
    ("GET", "/whatsend/groups"): "admin",
    ("GET", "/sheikhs"): "member",
    ("POST", "/sheikhs"): "admin",
    ("PUT", "/sheikhs/{sheikh_id}"): "admin",
    ("GET", "/sheikhs/{sheikh_id}/deletion-preview"): "admin",
    ("POST", "/sheikhs/{sheikh_id}/delete"): "admin",
    ("DELETE", "/sheikhs/{sheikh_id}"): "admin",
    ("GET", "/sheikhs/{sheikh_id}/students"): "admin",
    ("PUT", "/sheikhs/{sheikh_id}/students/reorder"): "admin",
    ("GET", "/students"): "admin",
    ("GET", "/students/{student_id}/profile"): "member",
    ("POST", "/students"): "admin",
    ("PUT", "/students/{student_id}"): "admin",
    ("DELETE", "/students/{student_id}"): "admin",
    ("POST", "/students/{student_id}/move-sheikh"): "admin",
    ("POST", "/students/{student_id}/warnings"): "admin",
    ("POST", "/students/{student_id}/warnings/send"): "admin",
    ("GET", "/students/{student_id}/warnings/preview"): "admin",
    ("PUT", "/warnings/{warning_id}"): "admin",
    ("DELETE", "/warnings/{warning_id}"): "admin",
    ("GET", "/warnings"): "admin",
    ("POST", "/warnings/send"): "admin",
    ("GET", "/students/{student_id}/excused-weekdays"): "admin",
    ("PUT", "/students/{student_id}/excused-weekdays"): "admin",
    ("GET", "/students/{student_id}/excused-periods"): "member",
    ("POST", "/students/{student_id}/excused-periods"): "admin",
    ("PUT", "/students/{student_id}/excused-periods/{period_id}"): "admin",
    ("POST", "/students/{student_id}/excused-periods/{period_id}/cancel"): "admin",
    ("POST", "/students/{student_id}/excused-periods/{period_id}/early-return"): "admin",
    ("POST", "/students/{student_id}/upload-pic"): "admin",
    ("GET", "/tahfiz/settings"): "admin",
    ("PUT", "/tahfiz/settings"): "admin",
    ("GET", "/circles"): "admin",
    ("POST", "/circles"): "admin",
    ("PUT", "/circles/{circle_id}"): "admin",
    ("DELETE", "/circles/{circle_id}"): "admin",
    ("GET", "/users"): "admin",
    ("POST", "/users"): "admin",
    ("PUT", "/users/{user_id}"): "admin",
    ("DELETE", "/users/{user_id}"): "admin",
    ("GET", "/export-db"): "super",
    ("GET", "/tahfiz/export-db"): "admin",
    ("GET", "/tahfiz/export"): "admin",
    ("GET", "/personal-plans"): "user",
    ("POST", "/personal-plans"): "user",
    ("GET", "/personal-plans/{plan_id}"): "user",
    ("PUT", "/personal-plans/{plan_id}"): "user",
    ("PATCH", "/personal-plans/{plan_id}"): "user",
    ("PATCH", "/personal-plans/{plan_id}/progress"): "user",
    ("DELETE", "/personal-plans/{plan_id}"): "user",
    ("GET", "/shared-plans/{token}"): "public",
    ("PATCH", "/shared-plans/{token}/progress"): "public",
    ("GET", "/platform/tahfiz"): "super",
    ("GET", "/platform/users"): "super",
    ("POST", "/platform/users/{user_id}/memberships"): "super",
    ("PUT", "/platform/users/{user_id}/memberships/{tahfiz_id}"): "super",
    ("DELETE", "/platform/users/{user_id}/memberships/{tahfiz_id}"): "super",
    ("POST", "/platform/tahfiz/{tahfiz_id}/approve"): "super",
    ("POST", "/platform/tahfiz/{tahfiz_id}/reject"): "super",
    ("POST", "/platform/tahfiz/{tahfiz_id}/suspend"): "super",
    ("POST", "/platform/tahfiz/{tahfiz_id}/reactivate"): "super",
    ("POST", "/platform/tahfiz/{tahfiz_id}/support-access"): "super",
    ("GET", "/students/{student_id}/quran-plans"): "member",
    ("PUT", "/students/{student_id}/quran-plans"): "admin",
    ("GET", "/sessions/{session_id}/progress"): "member",
    ("POST", "/sessions/{session_id}/progress/batch"): "member",
    ("GET", "/students/{student_id}/progress"): "member",
    ("POST", "/students/{student_id}/goals"): "member",
    ("PUT", "/students/{student_id}/goals/{goal_id}"): "member",
    ("GET", "/reports/quran-progress"): "member",
    ("GET", "/reports/dashboard-summary"): "member",
    ("GET", "/reports/circles"): "member",
    ("GET", "/reports/circle/{circle_id}/rate"): "member",
    ("GET", "/reports/circle/{circle_id}/student-stats"): "member",
    ("GET", "/reports/student/{student_id}/streak"): "member",
    ("GET", "/reports/attendance-grid"): "member",
    ("GET", "/saved-filters/"): "member",
    ("POST", "/saved-filters/"): "member",
    ("PUT", "/saved-filters/{filter_id}"): "member",
    ("DELETE", "/saved-filters/{filter_id}"): "member",
    ("GET", "/session-schedules"): "admin",
    ("POST", "/session-schedules"): "admin",
    ("PUT", "/session-schedules/{schedule_id}"): "admin",
    ("POST", "/session-schedules/{schedule_id}/skip"): "admin",
    ("DELETE", "/session-schedules/{schedule_id}"): "admin",
    ("GET", "/sessions/all"): "member",
    ("GET", "/sessions/past"): "member",
    ("GET", "/sessions/upcoming"): "member",
    ("POST", "/sessions/"): "admin",
    ("PUT", "/sessions/{session_id}"): "admin",
    ("GET", "/sessions/{session_id}/attendance"): "member",
    ("PUT", "/sessions/{session_id}/membership"): "admin",
    ("PUT", "/sessions/{session_id}/progress-tracking"): "admin",
    ("POST", "/sessions/{session_id}/confirm"): "admin",
    ("POST", "/sessions/{session_id}/reopen"): "admin",
    ("DELETE", "/sessions/{session_id}"): "admin",
    ("POST", "/sessions/{session_id}/archive"): "admin",
    ("POST", "/sessions/{session_id}/recover"): "admin",
    ("GET", "/student-registration/public/{token}"): "public",
    ("POST", "/student-registration/public/{token}"): "public",
    ("GET", "/student-registration/forms"): "admin",
    ("POST", "/student-registration/forms"): "admin",
    ("PUT", "/student-registration/forms/{form_id}"): "admin",
    ("GET", "/student-registration/notifications"): "admin",
    ("GET", "/student-registration/requests"): "admin",
    ("POST", "/student-registration/requests/{request_id}/reject"): "admin",
    ("POST", "/student-registration/requests/{request_id}/approve"): "admin",
    ("POST", "/subscriptions/months/generate"): "admin",
    ("GET", "/subscriptions/settings"): "finance",
    ("PUT", "/subscriptions/settings"): "admin",
    ("PUT", "/subscriptions/students/{student_id}/fee"): "admin",
    ("GET", "/subscriptions/students/{student_id}/current"): "finance",
    ("GET", "/subscriptions/months"): "finance",
    ("POST", "/subscriptions/months/bulk-mark-paid"): "admin",
    ("PATCH", "/subscriptions/months/bulk-correct-amount"): "admin",
    ("PATCH", "/subscriptions/months/{record_id}"): "admin",
    ("POST", "/subscriptions/months/{record_id}/mark-paid"): "admin",
    ("POST", "/subscriptions/months/{record_id}/mark-unpaid"): "admin",
    ("GET", "/subscriptions/months/{record_id}/receipt"): "finance",
    ("GET", "/subscriptions/export"): "finance",
    ("GET", "/sync/v1/bootstrap"): "member",
    ("GET", "/sync/v1/changes"): "member",
    ("POST", "/sync/v1/mutations"): "member",
    ("GET", "/trips"): "admin",
    ("GET", "/trips/students"): "admin",
    ("POST", "/trips"): "admin",
    ("GET", "/trips/{trip_id}"): "admin",
    ("POST", "/trips/{trip_id}/participants"): "admin",
    ("PATCH", "/trips/{trip_id}/participants/{participant_id}"): "admin",
    ("POST", "/trips/{trip_id}/rounds"): "admin",
    ("PATCH", "/trips/{trip_id}/rounds/{round_id}/checks/{participant_id}"): "admin",
    ("PATCH", "/trips/{trip_id}/status"): "admin",
    ("POST", "/trips/{trip_id}/groups"): "admin",
    ("POST", "/trips/{trip_id}/assign-group"): "admin",
}

# Old auditor access was a URL allowlist on top of the role guards.
LEGACY_AUDITOR_ALLOWLIST = {
    ("GET", "/auth/me"), ("POST", "/auth/logout"),
    ("GET", "/finance/settings"), ("GET", "/finance/overview"),
    ("GET", "/finance/expenses"), ("GET", "/finance/expenses/export"),
    ("GET", "/subscriptions/settings"), ("GET", "/subscriptions/months"),
    ("GET", "/subscriptions/export"), ("GET", "/subscriptions/months/{record_id}/receipt"),
}

# Deliberate behaviour changes, all for finance-only members (old auditors):
# the URL allowlist is gone, so they reach per-user and member-level endpoints
# that are per-user (plans, saved filters, feedback, own tahfiz requests), plus one finance read.
AUDITOR_GAINS = {
    ("POST", "/auth/tahfiz"), ("POST", "/auth/default-tahfiz"),
    ("POST", "/invitations/accept/{token}"),
    ("GET", "/personal-plans"), ("POST", "/personal-plans"), ("GET", "/personal-plans/{plan_id}"),
    ("PUT", "/personal-plans/{plan_id}"), ("PATCH", "/personal-plans/{plan_id}"),
    ("PATCH", "/personal-plans/{plan_id}/progress"), ("DELETE", "/personal-plans/{plan_id}"),
    ("POST", "/feedback"),
    ("GET", "/saved-filters/"), ("POST", "/saved-filters/"),
    ("PUT", "/saved-filters/{filter_id}"), ("DELETE", "/saved-filters/{filter_id}"),
    ("GET", "/subscriptions/students/{student_id}/current"),
}

# Tenant routes that intentionally only need membership (no permission).
MEMBER_LEVEL = {
    ("POST", "/feedback"), ("GET", "/roles/catalog"),
    ("GET", "/saved-filters/"), ("POST", "/saved-filters/"),
    ("PUT", "/saved-filters/{filter_id}"), ("DELETE", "/saved-filters/{filter_id}"),
}


def walk(dependant):
    for dependency in dependant.dependencies:
        yield dependency.call
        yield from walk(dependency)


def route_guard(route: APIRoute):
    """Returns (kind, requirements) where requirements is a list of (permissions, any_of)."""
    calls = list(walk(route.dependant))
    requirements = [
        (call.required_permissions, call.any_of)
        for call in calls
        if hasattr(call, "required_permissions")
    ]
    if get_tenant_context in calls:
        return "tenant", requirements
    if any(getattr(call, "__name__", "") == "require_super_admin" for call in calls):
        return "super", requirements
    if get_current_user_depends in calls:
        return "user", requirements
    return "public", requirements


def allows(requirements, permissions: frozenset[str]) -> bool:
    for keys, any_of in requirements:
        held = [key in permissions for key in keys]
        if not (any(held) if any_of else all(held)):
            return False
    return True


def legacy_allows(guard: str, role: str, key: tuple[str, str]) -> bool:
    if guard in ("public", "super"):
        return guard == "public"
    if role == "admin":
        return True
    if role == "sheikh":
        return guard in ("user", "member", "staff")
    return key in LEGACY_AUDITOR_ALLOWLIST


def api_routes():
    for route in app.routes:
        if isinstance(route, APIRoute):
            for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                yield (method, route.path), route


class PermissionParityTests(unittest.TestCase):
    def test_every_legacy_route_still_exists(self):
        current = {key for key, _ in api_routes()}
        self.assertEqual(set(LEGACY_GUARDS) - current, set())

    def test_every_tenant_route_is_permission_gated_or_explicitly_member_level(self):
        for key, route in api_routes():
            kind, requirements = route_guard(route)
            if kind == "tenant" and not requirements:
                self.assertIn(key, MEMBER_LEVEL, f"{key} has no permission requirement")
            if key in MEMBER_LEVEL:
                self.assertEqual(requirements, [], key)

    def test_requirements_only_reference_known_permissions(self):
        for key, route in api_routes():
            for permissions, _ in route_guard(route)[1]:
                self.assertTrue(set(permissions) <= ALL_PERMISSIONS, key)

    def test_built_in_roles_match_legacy_access(self):
        presets = {name: frozenset(perms) for name, (_, perms) in SYSTEM_ROLE_DEFAULTS.items()}
        for key, route in api_routes():
            if key not in LEGACY_GUARDS:
                continue
            kind, requirements = route_guard(route)
            if kind in ("public", "super"):
                self.assertEqual(kind, LEGACY_GUARDS[key] if LEGACY_GUARDS[key] in ("public", "super") else kind, key)
                continue
            for role, permissions in presets.items():
                expected = legacy_allows(LEGACY_GUARDS[key], role, key)
                if role == "auditor" and key in AUDITOR_GAINS:
                    self.assertFalse(expected, f"{key} is no longer a gain for auditors")
                    expected = True
                with self.subTest(route=key, role=role):
                    self.assertEqual(allows(requirements, permissions), expected)

    def test_admin_role_grants_everything_and_presets_are_normalized(self):
        _, admin_permissions = SYSTEM_ROLE_DEFAULTS["admin"]
        self.assertEqual(set(admin_permissions), set(ALL_PERMISSIONS))
        for _, permissions in SYSTEM_ROLE_DEFAULTS.values():
            self.assertEqual(normalize_permissions(permissions), sorted(permissions))

    def test_role_management_routes_require_staff_manage(self):
        for key, route in api_routes():
            if key[1].startswith("/roles") and key != ("GET", "/roles/catalog"):
                self.assertEqual(route_guard(route)[1], [(("staff.manage",), False)], key)


class CompetitionScoringTests(unittest.IsolatedAsyncioTestCase):
    async def test_viewers_without_score_permission_cannot_record_anyone(self):
        from app.models import Tahfiz, User, UserRole
        from app.routers.auth import TenantContext
        from app.routers.competitions import markable_participant_ids

        context = TenantContext(
            user=User(id=1, username="v", password_hash="x", role=UserRole.sheikh),
            tahfiz=Tahfiz(id=1, name="t"),
            role=UserRole.sheikh,
            permissions=frozenset({"competitions.view"}),
        )
        self.assertEqual(await markable_participant_ids(None, context, 1), set())
