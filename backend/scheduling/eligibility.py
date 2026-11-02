"""Batch-load period and examination eligibility for registered candidates."""

from collections import defaultdict

from django.db.models import Q
from django.utils import timezone


def load_eligible_candidates(period, examinations, registered_by_exam):
    """Return eligible candidate IDs by exam and counts excluded by eligibility."""
    from academics.models import (
        EligibilityEvaluation,
        EligibilityOverride,
        EligibilityRule,
        StudentClearance,
    )
    from academics.eligibility_services import EligibilityService

    all_student_ids = {
        student_id
        for student_ids in registered_by_exam.values()
        for student_id in student_ids
    }
    if not all_student_ids:
        return {exam.id: [] for exam in examinations}, {exam.id: 0 for exam in examinations}

    now = timezone.now()
    period_evaluations = dict(
        EligibilityEvaluation.objects.filter(
            examination_period=period,
            student_id__in=all_student_ids,
        ).values_list('student_id', 'is_eligible')
    )
    baseline_eligibility = {
        student_id: is_eligible
        for student_id, is_eligible in period_evaluations.items()
    }
    unevaluated_ids = all_student_ids - baseline_eligibility.keys()
    enabled_rules = list(EligibilityRule.objects.filter(is_enabled=True))

    period_overrides = {}
    if all_student_ids:
        overrides = EligibilityOverride.objects.filter(
            examination_period=period,
            examination__isnull=True,
            student_id__in=all_student_ids,
            is_active=True,
        ).filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=now)
        ).order_by('student_id', '-authorized_at')
        for override in overrides:
            period_overrides.setdefault(override.student_id, override.new_status)

    if not enabled_rules:
        default_eligible = True
        clearance_by_student = {}
    else:
        clearance_by_student = defaultdict(dict)
        needs_clearance = unevaluated_ids - period_overrides.keys()
        if needs_clearance:
            clearances = StudentClearance.objects.filter(
                student_id__in=needs_clearance,
                academic_year=str(period.academic_year),
                semester=period.semester,
            ).values_list('student_id', 'clearance_type', 'status')
            for student_id, clearance_type, status in clearances:
                clearance_by_student[student_id][clearance_type] = status
        default_eligible = False

    for student_id in unevaluated_ids:
        if student_id in period_overrides:
            baseline_eligibility[student_id] = period_overrides[student_id] in {
                'ELIGIBLE',
                'CONDITIONALLY_ELIGIBLE',
            }
            continue
        if not enabled_rules:
            baseline_eligibility[student_id] = default_eligible
            continue

        clearance_map = clearance_by_student[student_id]
        mandatory_failed = any(
            rule.is_mandatory
            and clearance_map.get(
                EligibilityService._RULE_TO_CLEARANCE.get(rule.code),
                'PENDING',
            ) not in {'CLEARED', 'EXEMPTED'}
            for rule in enabled_rules
        )
        baseline_eligibility[student_id] = not mandatory_failed
    for student_id, override_status in period_overrides.items():
        baseline_eligibility[student_id] = override_status in {
            'ELIGIBLE',
            'CONDITIONALLY_ELIGIBLE',
        }

    examination_overrides = {}
    examination_ids = [exam.id for exam in examinations]
    overrides = EligibilityOverride.objects.filter(
        examination_period=period,
        examination_id__in=examination_ids,
        student_id__in=all_student_ids,
        is_active=True,
    ).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now)
    ).order_by('examination_id', 'student_id', '-authorized_at')
    for override in overrides:
        examination_overrides.setdefault(
            (override.examination_id, override.student_id),
            override.new_status,
        )

    eligible_by_exam = {}
    excluded_counts = {}
    for examination in examinations:
        eligible = []
        registered = registered_by_exam.get(examination.id, [])
        for student_id in registered:
            override_status = examination_overrides.get((examination.id, student_id))
            is_eligible = (
                override_status in {'ELIGIBLE', 'CONDITIONALLY_ELIGIBLE'}
                if override_status is not None
                else baseline_eligibility[student_id]
            )
            if is_eligible:
                eligible.append(student_id)
        eligible_by_exam[examination.id] = eligible
        excluded_counts[examination.id] = len(registered) - len(eligible)

    return eligible_by_exam, excluded_counts
