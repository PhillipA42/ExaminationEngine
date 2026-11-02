"""CP-SAT model for examination times and multi-room allocations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from ortools.sat.python import cp_model


@dataclass(frozen=True)
class CandidateSlot:
    exam_date: date
    start_time: time
    end_time: time
    absolute_start: int

    @property
    def duration_minutes(self) -> int:
        start = datetime.combine(self.exam_date, self.start_time)
        end = datetime.combine(self.exam_date, self.end_time)
        return int((end - start).total_seconds() // 60)


class ConstraintTimetableSolver:
    """Solve date, duration, room, and student-conflict constraints together."""

    def __init__(self, time_limit_seconds: float = 10):
        if time_limit_seconds <= 0:
            raise ValueError("Solver time limit must be greater than zero.")
        self.time_limit_seconds = time_limit_seconds

    def solve(
        self,
        examinations: list[Any],
        students_by_exam: dict[int, list[int]],
        rooms: list[Any],
        available_dates: list[date],
        time_slots: list[tuple[time, time]],
        room_reservations: list[tuple[int, date, time, time]] | None = None,
        student_reservations: list[tuple[int, date, time, time]] | None = None,
    ) -> dict[str, Any]:
        model = cp_model.CpModel()
        room_reservations = room_reservations or []
        student_reservations = student_reservations or []
        room_by_id = {room.id: room for room in rooms if room.status == "ACTIVE"}
        candidates: dict[int, list[CandidateSlot]] = {}
        compatible_rooms: dict[int, list[Any]] = {}

        for examination in examinations:
            required_room_type = getattr(examination, "required_room_type", "")
            compatible_rooms[examination.id] = [
                room for room in room_by_id.values()
                if not required_room_type or room.room_type == required_room_type
            ]
            exam_candidates = []
            seen = set()
            for exam_date in available_dates:
                for session_start, session_end in time_slots:
                    start_dt = datetime.combine(exam_date, session_start)
                    end_dt = start_dt + timedelta(minutes=examination.duration_minutes)
                    if end_dt.time() > session_end or end_dt.date() != exam_date:
                        continue
                    slot = (exam_date, session_start, end_dt.time())
                    if slot in seen:
                        continue
                    seen.add(slot)
                    exam_candidates.append(CandidateSlot(
                        exam_date=exam_date,
                        start_time=session_start,
                        end_time=end_dt.time(),
                        absolute_start=exam_date.toordinal() * 1440 + session_start.hour * 60 + session_start.minute,
                    ))
            candidates[examination.id] = exam_candidates

            cohort_size = len(students_by_exam.get(examination.id, []))
            total_capacity = sum(room.capacity for room in compatible_rooms[examination.id])
            if cohort_size > total_capacity:
                return self._failure(
                    "INFEASIBLE",
                    f"{examination.unit.code} has {cohort_size} candidates, but suitable active rooms "
                    f"provide only {total_capacity} seats.",
                    examinations,
                )
            if not exam_candidates:
                return self._failure(
                    "INFEASIBLE",
                    f"{examination.unit.code} requires {examination.duration_minutes} minutes, "
                    "but no available session can contain the full examination.",
                    examinations,
                )

        assignments: dict[tuple[int, int], Any] = {}
        rooms_used: dict[tuple[int, int, int], Any] = {}
        room_intervals: dict[int, list[Any]] = {room_id: [] for room_id in room_by_id}

        for examination in examinations:
            exam_id = examination.id
            student_count = len(students_by_exam.get(exam_id, []))
            choices = []
            for candidate_index, slot in enumerate(candidates[exam_id]):
                assignment = model.NewBoolVar(f"exam_{exam_id}_slot_{candidate_index}")
                assignments[(exam_id, candidate_index)] = assignment
                choices.append(assignment)
                room_choices = []
                for room in compatible_rooms[exam_id]:
                    room_assignment = model.NewBoolVar(
                        f"exam_{exam_id}_slot_{candidate_index}_room_{room.id}"
                    )
                    rooms_used[(exam_id, candidate_index, room.id)] = room_assignment
                    model.Add(room_assignment <= assignment)
                    room_choices.append((room, room_assignment))
                    interval = model.NewOptionalFixedSizeIntervalVar(
                        slot.absolute_start,
                        slot.duration_minutes,
                        room_assignment,
                        f"room_{room.id}_exam_{exam_id}_slot_{candidate_index}",
                    )
                    room_intervals[room.id].append(interval)
                model.Add(
                    sum(room.capacity * room_assignment for room, room_assignment in room_choices)
                    >= student_count * assignment
                )
            model.AddExactlyOne(choices)

        reservations_by_student: dict[int, list[tuple[date, time, time]]] = {}
        for student_id, reserved_date, reserved_start, reserved_end in student_reservations:
            reservations_by_student.setdefault(student_id, []).append(
                (reserved_date, reserved_start, reserved_end)
            )
        for examination in examinations:
            exam_id = examination.id
            reserved_periods = [
                reserved
                for student_id in students_by_exam.get(exam_id, [])
                for reserved in reservations_by_student.get(student_id, [])
            ]
            if not reserved_periods:
                continue
            for candidate_index, slot in enumerate(candidates[exam_id]):
                if any(
                    slot.exam_date == reserved_date
                    and slot.start_time < reserved_end
                    and reserved_start < slot.end_time
                    for reserved_date, reserved_start, reserved_end in reserved_periods
                ):
                    model.Add(assignments[(exam_id, candidate_index)] == 0)

        shared_students: dict[tuple[int, int], int] = {}
        for index, first in enumerate(examinations):
            first_students = set(students_by_exam.get(first.id, []))
            for second in examinations[index + 1:]:
                overlap = len(first_students.intersection(students_by_exam.get(second.id, [])))
                if not overlap:
                    continue
                shared_students[(first.id, second.id)] = overlap
                for first_index, first_slot in enumerate(candidates[first.id]):
                    for second_index, second_slot in enumerate(candidates[second.id]):
                        if self._overlaps(first_slot, second_slot):
                            model.Add(
                                assignments[(first.id, first_index)]
                                + assignments[(second.id, second_index)] <= 1
                            )

        for room_id, reserved_date, reserved_start, reserved_end in room_reservations:
            if room_id not in room_intervals or reserved_end <= reserved_start:
                continue
            start = reserved_date.toordinal() * 1440 + reserved_start.hour * 60 + reserved_start.minute
            duration = int((
                datetime.combine(reserved_date, reserved_end)
                - datetime.combine(reserved_date, reserved_start)
            ).total_seconds() // 60)
            room_intervals[room_id].append(
                model.NewFixedSizeIntervalVar(start, duration, f"existing_room_{room_id}_{start}")
            )

        for intervals in room_intervals.values():
            if intervals:
                model.AddNoOverlap(intervals)

        objective_terms = []
        for (exam_id, candidate_index, _room_id), room_assignment in rooms_used.items():
            objective_terms.append(10 * room_assignment)

        dates_with_candidates = sorted({
            slot.exam_date
            for exam_slots in candidates.values()
            for slot in exam_slots
        })
        for first_id, second_id in shared_students:
            for exam_date in dates_with_candidates:
                first_day_choices = [
                    assignments[(first_id, i)]
                    for i, slot in enumerate(candidates[first_id])
                    if slot.exam_date == exam_date
                ]
                second_day_choices = [
                    assignments[(second_id, i)]
                    for i, slot in enumerate(candidates[second_id])
                    if slot.exam_date == exam_date
                ]
                if not first_day_choices or not second_day_choices:
                    continue
                first_day = sum(first_day_choices)
                second_day = sum(second_day_choices)
                same_day = model.NewBoolVar(f"shared_day_{first_id}_{second_id}_{exam_date}")
                model.Add(same_day <= first_day)
                model.Add(same_day <= second_day)
                model.Add(same_day >= first_day + second_day - 1)
                objective_terms.append(100 * shared_students[(first_id, second_id)] * same_day)

        if dates_with_candidates:
            daily_loads = []
            for exam_date in dates_with_candidates:
                daily_load = model.NewIntVar(0, len(examinations), f"daily_load_{exam_date}")
                model.Add(
                    daily_load == sum(
                        assignments[(exam_id, candidate_index)]
                        for exam_id, exam_slots in candidates.items()
                        for candidate_index, slot in enumerate(exam_slots)
                        if slot.exam_date == exam_date
                    )
                )
                daily_loads.append(daily_load)
            max_daily_load = model.NewIntVar(0, len(examinations), "max_daily_load")
            min_daily_load = model.NewIntVar(0, len(examinations), "min_daily_load")
            model.AddMaxEquality(max_daily_load, daily_loads)
            model.AddMinEquality(min_daily_load, daily_loads)
            objective_terms.append(2 * (max_daily_load - min_daily_load))

        model.Minimize(sum(objective_terms))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = self.time_limit_seconds
        solver.parameters.num_search_workers = 4
        status = solver.Solve(model)
        status_names = {
            cp_model.OPTIMAL: "OPTIMAL",
            cp_model.FEASIBLE: "FEASIBLE",
            cp_model.INFEASIBLE: "INFEASIBLE",
            cp_model.UNKNOWN: "UNKNOWN",
            cp_model.MODEL_INVALID: "MODEL_INVALID",
        }
        status_name = status_names.get(status, "UNKNOWN")
        result = {
            "solver_status": status_name,
            "solver_wall_time_seconds": solver.WallTime(),
            "branches": solver.NumBranches(),
            "conflicts": solver.NumConflicts(),
            "scheduled": {},
            "objective_value": None,
            "best_objective_bound": None,
            "diagnostic": None,
        }
        if status_name not in {"OPTIMAL", "FEASIBLE"}:
            diagnostic = solver.ResponseStats() if status_name == "MODEL_INVALID" else (
                "The configured hard constraints do not admit a complete timetable."
                if status_name == "INFEASIBLE"
                else "The solver reached its time limit without establishing feasibility."
            )
            result.update({
                "diagnostic": diagnostic,
                "unscheduled_examination_ids": [exam.id for exam in examinations],
            })
            return result

        result["objective_value"] = solver.ObjectiveValue()
        result["best_objective_bound"] = solver.BestObjectiveBound()
        for examination in examinations:
            exam_id = examination.id
            for candidate_index, slot in enumerate(candidates[exam_id]):
                if not solver.BooleanValue(assignments[(exam_id, candidate_index)]):
                    continue
                selected_rooms = [
                    room_by_id[room_id]
                    for candidate_exam_id, selected_index, room_id in rooms_used
                    if candidate_exam_id == exam_id
                    and selected_index == candidate_index
                    and solver.BooleanValue(rooms_used[(exam_id, selected_index, room_id)])
                ]
                result["scheduled"][exam_id] = {
                    "exam_date": slot.exam_date,
                    "start_time": slot.start_time,
                    "end_time": slot.end_time,
                    "rooms": selected_rooms,
                }
                break
        return result

    @staticmethod
    def _overlaps(first: CandidateSlot, second: CandidateSlot) -> bool:
        return (
            first.exam_date == second.exam_date
            and first.start_time < second.end_time
            and second.start_time < first.end_time
        )

    @staticmethod
    def _failure(status: str, diagnostic: str, examinations: list[Any]) -> dict[str, Any]:
        return {
            "solver_status": status,
            "solver_wall_time_seconds": 0.0,
            "branches": 0,
            "conflicts": 0,
            "scheduled": {},
            "objective_value": None,
            "best_objective_bound": None,
            "diagnostic": diagnostic,
            "unscheduled_examination_ids": [exam.id for exam in examinations],
        }
