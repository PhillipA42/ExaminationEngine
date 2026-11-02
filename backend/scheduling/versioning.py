"""Immutable timetable snapshots and version audit events."""

from django.db import transaction
from django.db.models import Max

from .models import (
    ExamSchedule,
    ExaminationPeriod,
    TimetableVersion,
)


def record_timetable_version(
    period: ExaminationPeriod,
    event_type: str,
    actor=None,
    reason: str = '',
    solver_status: str = '',
    configuration: dict | None = None,
    validation_result: dict | None = None,
) -> TimetableVersion:
    """Record an immutable schedule snapshot and the event that caused it."""
    with transaction.atomic():
        ExaminationPeriod.objects.select_for_update().get(pk=period.pk)
        next_version = (
            TimetableVersion.objects.filter(period=period).aggregate(
                max_version=Max('version_number')
            )['max_version'] or 0
        ) + 1
        schedules = ExamSchedule.objects.filter(
            examination__period=period
        ).select_related(
            'examination__unit'
        ).prefetch_related(
            'examination__room_allocations',
            'examination__student_allocations',
        ).order_by('exam_date', 'start_time', 'examination_id')
        snapshot = []
        for schedule in schedules:
            examination = schedule.examination
            room_allocations = list(examination.room_allocations.all())
            student_ids_by_room = {}
            for allocation in examination.student_allocations.all():
                student_ids_by_room.setdefault(allocation.room_id, []).append(
                    allocation.student_id
                )
            snapshot.append({
                'examination_id': examination.id,
                'unit_id': examination.unit_id,
                'unit_code': examination.unit.code,
                'exam_date': schedule.exam_date.isoformat(),
                'start_time': schedule.start_time.isoformat(),
                'end_time': schedule.end_time.isoformat(),
                'duration_minutes': examination.duration_minutes,
                'schedule_status': schedule.status,
                'rooms': [
                    {
                        'room_id': allocation.room_id,
                        'allocated_candidate_count': allocation.allocated_capacity,
                        'student_ids': sorted(student_ids_by_room.get(allocation.room_id, [])),
                    }
                    for allocation in room_allocations
                ],
            })
        return TimetableVersion.objects.create(
            period=period,
            version_number=next_version,
            event_type=event_type,
            actor=actor,
            reason=reason,
            solver_status=solver_status,
            configuration=configuration or {},
            validation_result=validation_result or {},
            schedule_snapshot=snapshot,
        )
