"""Development-only administrator view for live demo data and health checks."""
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from academics.models import (
    AcademicTerm, Course, Department, Lecturer, Notification, ResultWorkflowAudit,
    School, Student, Unit, UnitRegistration,
)
from invigilators.models import ExamAttendance, InvigilationAudit, InvigilatorDuty
from malpractice.models import MalpracticeAudit, MalpracticeCase
from scheduling.models import (
    Examination, ExaminationPeriod, StudentExamAllocation,
)
from verification.models import SystemVerificationReport


def demo_admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(request, *args, **kwargs):
        if not settings.DEBUG:
            return HttpResponseForbidden("The demonstration control centre is disabled outside development.")
        if not (request.user.is_staff and "ADMIN" in request.user.role_names):
            return HttpResponseForbidden("Development administrator access is required.")
        return view(request, *args, **kwargs)
    return wrapped


@demo_admin_required
def demo_control_centre(request):
    from authentication.models import User
    from academics.models import ReconciliationAnomaly, ReconciliationReport

    counts = {
        "Schools": School.objects.count(),
        "Departments": Department.objects.count(),
        "Programmes": Course.objects.count(),
        "Units": Unit.objects.count(),
        "Students": Student.objects.count(),
        "Lecturers": Lecturer.objects.count(),
        "Unit registrations": UnitRegistration.objects.count(),
        "Academic terms": AcademicTerm.objects.count(),
        "Examination periods": ExaminationPeriod.objects.count(),
        "Examinations": Examination.objects.count(),
        "Candidate allocations": StudentExamAllocation.objects.count(),
        "Invigilation duties": InvigilatorDuty.objects.count(),
        "Attendance records": ExamAttendance.objects.count(),
        "Malpractice cases": MalpracticeCase.objects.count(),
        "Reconciliation reports": ReconciliationReport.objects.count(),
        "Unresolved anomalies": ReconciliationAnomaly.objects.filter(is_resolved=False).count(),
        "Notifications": Notification.objects.count(),
        "User accounts": User.objects.count(),
    }
    accounts = User.objects.filter(is_synthetic=True, email__endswith="@examinationengine.test").prefetch_related(
        "user_roles__role", "lecturer_profile__department", "lecturer_profile__school",
        "student_profile__department", "student_profile__school",
    ).order_by("username")
    latest_verification = SystemVerificationReport.objects.order_by("-started_at").first()
    audit_events = []
    for event in InvigilationAudit.objects.select_related("actor__user").order_by("-created_at")[:8]:
        audit_events.append((event.created_at, "Invigilation", event.actor.user.get_full_name() if event.actor else "System", event.action))
    for event in ResultWorkflowAudit.objects.select_related("actor", "submission__unit").order_by("-timestamp")[:8]:
        audit_events.append((event.timestamp, "Results", event.actor.get_full_name() if event.actor else "System", f"{event.action}: {event.submission.unit.code}"))
    for event in MalpracticeAudit.objects.select_related("actor__user", "case").order_by("-created_at")[:8]:
        audit_events.append((event.created_at, "Malpractice", event.actor.user.get_full_name() if event.actor else "System", f"{event.action}: {event.case.case_number}"))
    audit_events.sort(key=lambda row: row[0], reverse=True)
    return render(request, "admin/demo_control_centre.html", {
        "counts": counts,
        "accounts": accounts,
        "latest_verification": latest_verification,
        "audit_events": audit_events[:15],
    })


@demo_admin_required
@require_POST
def run_demo_verification(request):
    from verification.services import VerificationRunner
    report = VerificationRunner(user=request.user).run()
    if report.status == "FAILED":
        messages.error(request, f"Verification {report.reference} found {report.failed_checks} failed checks.")
    else:
        messages.success(request, f"Verification {report.reference}: {report.passed_checks} passed, {report.warnings} warnings.")
    return redirect("demo_control_centre")
