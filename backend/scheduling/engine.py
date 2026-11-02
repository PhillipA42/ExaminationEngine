import logging
import time as time_module
from datetime import timedelta, time, date
from typing import List, Dict, Any, Optional, Tuple
from collections import defaultdict

from django.db import transaction
from django.db.models import F
from academics.models import UnitRegistration
from locations.models import Room
from .models import (
    ExaminationPeriod, Examination, ExamSchedule,
    ExamRoomAllocation, StudentExamAllocation, ExamTimeSlot
)
from .services import ExamConstraintChecker, ConflictReport
from .eligibility import load_eligible_candidates
from .versioning import record_timetable_version

logger = logging.getLogger(__name__)


class TimetableSchedulerEngine:
    """
    Constraint-based timetable and room allocation engine.
    
    Hard Constraints (Guaranteed & Non-Violable):
    1. Student Clash: No student has two overlapping exams.
    2. Room Clash: No room is double-booked for overlapping exams.
    3. Room Capacity: Students in room <= room capacity; total capacity >= cohort size.
    4. Valid Registration: Students allocated must have active UnitRegistration.
    5. Period Bounds: Dates strictly between period start_date and end_date.
    6. Valid Time Slots: start_time < end_time.
    7. Active Rooms: Only active rooms are utilized.
    8. Duplicate Prevention: Exactly one seat allocation per student per exam.
    
    Soft Constraints (Optimized by CP-SAT):
    1. Student Fatigue Reduction: Minimizing 2 exams for a student on the same day.
    2. Period Load Balancing: Distributing exams evenly across available days.
    3. Room Fragmentation Minimization: Preferring fewer, well-fitting rooms over many small rooms.
    """

    def __init__(
        self,
        period_id: int,
        time_slots: Optional[List[Tuple[time, time]]] = None,
        generated_by=None,
    ):
        self.period = ExaminationPeriod.objects.get(id=period_id)
        self.generated_by = generated_by
        self.examinations = list(
            Examination.objects.filter(period=self.period).select_related(
                'unit__course__department__school'
            ).order_by('id')
        )
        self.active_rooms = list(
            Room.objects.filter(status='ACTIVE').select_related(
                'building__campus', 'floor'
            ).order_by('-capacity', 'id')
        )
        
        # Load time slots: from parameter, or period DB configurations, or default fallback
        if time_slots:
            self.time_slots = time_slots
        else:
            db_slots = list(self.period.time_slots.filter(is_active=True).order_by('start_time'))
            if db_slots:
                self.time_slots = [(s.start_time, s.end_time) for s in db_slots]
            else:
                self.time_slots = [
                    (time(9, 0), time(12, 0)),
                    (time(14, 0), time(17, 0))
                ]

        self.available_dates = self._generate_available_dates()
        self.conflict_report = ConflictReport()

    def _generate_available_dates(self) -> List[date]:
        """Generates weekdays (Mon-Fri) within the examination period window."""
        dates = []
        current = self.period.start_date
        while current <= self.period.end_date:
            if current.weekday() < 5:  # Monday through Friday
                dates.append(current)
            current += timedelta(days=1)
        return dates

    def generate_timetable(self) -> bool:
        """
        Main entry point for timetable generation.
        Returns True on success, False on failure (with structured ConflictReport recorded).
        """
        result = self.execute_scheduling()
        return result['success']

    def execute_scheduling(self) -> Dict[str, Any]:
        """Solve first, then atomically replace this period's draft allocations."""
        started_at = time_module.monotonic()
        self.conflict_report = ConflictReport()

        if self.period.status == 'PUBLISHED':
            self.conflict_report.add_violation(
                constraint_type='PUBLISHED_TIMETABLE_IMMUTABLE',
                severity='HARD',
                message=(
                    f"{self.period.name} is published. Create a new examination period or "
                    "authorize a separately audited timetable change."
                )
            )
            return self._result(False, 'REJECTED', 0, started_at)

        if not self.examinations:
            logger.info(f"No examinations found in period {self.period.name}.")
            return self._result(True, 'OPTIMAL', 0, started_at)

        if not self.available_dates:
            self.conflict_report.add_violation(
                constraint_type='PERIOD_DATE_OUT_OF_BOUNDS',
                severity='HARD',
                message=f"No valid weekdays exist between {self.period.start_date} and {self.period.end_date}."
            )
            return self._result(False, 'INFEASIBLE', 0, started_at)

        exam_students = {exam.id: [] for exam in self.examinations}
        unit_exam_map: Dict[int, List[int]] = defaultdict(list)
        for examination in self.examinations:
            unit_exam_map[examination.unit_id].append(examination.id)
        registrations = UnitRegistration.objects.filter(
            unit_id__in=unit_exam_map,
            academic_year=self.period.academic_year,
            semester=self.period.semester,
            registration_status='REGISTERED',
        ).order_by('unit_id', 'student_id').values_list('unit_id', 'student_id')
        for unit_id, student_id in registrations:
            for exam_id in unit_exam_map[unit_id]:
                exam_students[exam_id].append(student_id)
        registered_students_by_exam = exam_students
        exam_students, excluded_counts = load_eligible_candidates(
            self.period,
            self.examinations,
            registered_students_by_exam,
        )

        reservations = list(
            ExamSchedule.objects.filter(
                examination__room_allocations__room__in=self.active_rooms,
            ).exclude(
                examination__period=self.period,
            ).values_list(
                'examination__room_allocations__room_id',
                'exam_date',
                'start_time',
                'end_time',
            ).distinct()
        )
        candidate_ids = {
            student_id
            for student_ids in exam_students.values()
            for student_id in student_ids
        }
        student_reservations = list(
            UnitRegistration.objects.filter(
                student_id__in=candidate_ids,
                registration_status='REGISTERED',
                academic_year=F('unit__examinations__period__academic_year'),
                semester=F('unit__examinations__period__semester'),
                unit__examinations__schedule__isnull=False,
            ).exclude(
                unit__examinations__period=self.period,
            ).values_list(
                'student_id',
                'unit__examinations__schedule__exam_date',
                'unit__examinations__schedule__start_time',
                'unit__examinations__schedule__end_time',
            ).distinct()
        )
        try:
            from .solver import ConstraintTimetableSolver
        except ModuleNotFoundError as error:
            if error.name != 'ortools':
                raise
            self.conflict_report.add_violation(
                constraint_type='SOLVER_DEPENDENCY_MISSING',
                severity='HARD',
                message=(
                    "Google OR-Tools is not installed. Install backend requirements with "
                    "`python -m pip install -r backend/requirements-scheduling.txt`."
                ),
            )
            return self._result(False, 'MODEL_INVALID', 0, started_at)

        solver = ConstraintTimetableSolver()
        solver_result = solver.solve(
            examinations=self.examinations,
            students_by_exam=exam_students,
            rooms=self.active_rooms,
            available_dates=self.available_dates,
            time_slots=self.time_slots,
            room_reservations=reservations,
            student_reservations=student_reservations,
        )
        solver_status = solver_result['solver_status']
        if solver_status not in {'OPTIMAL', 'FEASIBLE'}:
            constraint_type = {
                'INFEASIBLE': 'SCHEDULING_INFEASIBLE',
                'UNKNOWN': 'SOLVER_TIMEOUT',
                'MODEL_INVALID': 'SOLVER_MODEL_INVALID',
            }.get(solver_status, 'SCHEDULING_REJECTED')
            self.conflict_report.add_violation(
                constraint_type=constraint_type,
                severity='HARD',
                message=solver_result.get('diagnostic') or f"Solver returned {solver_status}.",
                details={
                    'solver_status': solver_status,
                    'unscheduled_examination_ids': solver_result.get(
                        'unscheduled_examination_ids', []
                    ),
                    'recommendations': [
                        'Extend the examination period or add examination sessions.',
                        'Review room availability and classifications.',
                        'Review approved restrictions that may be unnecessarily narrow.',
                    ],
                },
            )
            return self._result(False, solver_status, 0, started_at, solver_result)

        try:
            with transaction.atomic():
                ExamSchedule.objects.filter(examination__period=self.period).delete()
                ExamRoomAllocation.objects.filter(examination__period=self.period).delete()
                StudentExamAllocation.objects.filter(examination__period=self.period).delete()

                schedules = []
                room_allocations = []
                student_allocations = []
                used_room_ids = set()
                scheduled_dates = set()
                for examination in self.examinations:
                    placement = solver_result['scheduled'][examination.id]
                    schedules.append(ExamSchedule(
                        examination=examination,
                        exam_date=placement['exam_date'],
                        start_time=placement['start_time'],
                        end_time=placement['end_time'],
                        status='SCHEDULED',
                    ))
                    scheduled_dates.add(placement['exam_date'])

                    remaining_students = sorted(exam_students[examination.id])
                    for room in sorted(placement['rooms'], key=lambda item: (-item.capacity, item.id)):
                        allocated_count = min(room.capacity, len(remaining_students))
                        if allocated_count == 0:
                            continue
                        room_allocations.append(ExamRoomAllocation(
                            examination=examination,
                            room=room,
                            allocated_capacity=allocated_count,
                        ))
                        used_room_ids.add(room.id)
                        assigned_students = remaining_students[:allocated_count]
                        remaining_students = remaining_students[allocated_count:]
                        student_allocations.extend(
                            StudentExamAllocation(
                                examination=examination,
                                student_id=student_id,
                                room=room,
                                seat_number='Pending On-Site',
                                status='ALLOCATED',
                            )
                            for student_id in assigned_students
                        )
                    if remaining_students:
                        raise RuntimeError(
                            f"Solver room capacity did not cover all candidates for {examination.unit.code}."
                        )

                ExamSchedule.objects.bulk_create(schedules)
                ExamRoomAllocation.objects.bulk_create(room_allocations)
                StudentExamAllocation.objects.bulk_create(student_allocations, batch_size=1000)
                Examination.objects.filter(period=self.period).update(status='SCHEDULED')
                self.period.status = 'DRAFT'
                self.period.save(update_fields=['status'])

                audit_report = ExamConstraintChecker.validate_period_entire_timetable(self.period)
                if not audit_report.is_valid:
                    raise _GeneratedTimetableInvalid(audit_report)
                for examination in self.examinations:
                    excluded_count = excluded_counts[examination.id]
                    if excluded_count:
                        audit_report.add_violation(
                            constraint_type='INELIGIBLE_CANDIDATES_EXCLUDED',
                            severity='SOFT',
                            message=(
                                f"{excluded_count} registered candidate(s) for {examination.unit.code} "
                                "were excluded by the current examination eligibility evaluation."
                            ),
                            details={
                                'examination_id': examination.id,
                                'excluded_candidate_count': excluded_count,
                            },
                        )
                version = record_timetable_version(
                    period=self.period,
                    event_type='GENERATED',
                    actor=self.generated_by,
                    solver_status=solver_status,
                    configuration={
                        'period_start_date': self.period.start_date.isoformat(),
                        'period_end_date': self.period.end_date.isoformat(),
                        'available_dates': [day.isoformat() for day in self.available_dates],
                        'time_slots': [
                            {'start_time': start.isoformat(), 'end_time': end.isoformat()}
                            for start, end in self.time_slots
                        ],
                        'room_ids': [room.id for room in self.active_rooms],
                    },
                    validation_result=audit_report.to_dict(),
                )
        except _GeneratedTimetableInvalid as error:
            self.conflict_report = error.report
            return self._result(False, solver_status, 0, started_at, solver_result)

        logger.info(
            "Generated %s examinations for %s with CP-SAT status %s.",
            len(self.examinations),
            self.period.name,
            solver_status,
        )
        self.conflict_report = audit_report
        result = self._result(
            True,
            solver_status,
            len(self.examinations),
            started_at,
            solver_result,
        )
        result.update({
            'days_utilized': len(scheduled_dates),
            'total_rooms_used': len(used_room_ids),
            'students_allocated': len(student_allocations),
            'version_number': version.version_number,
        })
        return result

    def _result(
        self,
        success: bool,
        solver_status: str,
        scheduled_count: int,
        started_at: float,
        solver_result: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        solver_result = solver_result or {}
        return {
            'success': success,
            'solver_status': solver_status,
            'report': self.conflict_report,
            'scheduled_count': scheduled_count,
            'total_examinations': len(self.examinations),
            'unscheduled_count': len(self.examinations) - scheduled_count,
            'unscheduled_examination_ids': solver_result.get(
                'unscheduled_examination_ids', []
            ),
            'days_utilized': 0,
            'total_rooms_used': 0,
            'students_allocated': 0,
            'solver_wall_time_seconds': solver_result.get('solver_wall_time_seconds', 0.0),
            'solver_branches': solver_result.get('branches', 0),
            'solver_conflicts': solver_result.get('conflicts', 0),
            'objective_value': solver_result.get('objective_value'),
            'best_objective_bound': solver_result.get('best_objective_bound'),
            'generation_duration_seconds': time_module.monotonic() - started_at,
            'diagnostic': solver_result.get('diagnostic'),
        }


class _GeneratedTimetableInvalid(Exception):
    def __init__(self, report: ConflictReport):
        self.report = report