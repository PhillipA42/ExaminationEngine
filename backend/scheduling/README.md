# Examination timetable scheduling

The scheduling app uses the existing `ExaminationPeriod`, `Examination`,
`UnitRegistration`, `Room`, and allocation models. Registered candidates are
loaded from the academic data already held by the ERP integration/local
development models; the solver does not create a second academic record source.

## Solver and constraints

Install the solver dependency from the repository root:

```powershell
.\venv\Scripts\python.exe -m pip install -r backend\requirements-scheduling.txt
```

The CP-SAT model selects one date/session for every examination, then assigns
one or more suitable active rooms. Examination duration is preserved exactly;
the exam must fit wholly inside a configured active session. When a period has
no active time-slot records, the development defaults are 09:00–12:00 and
14:00–17:00 on weekdays.

Hard constraints include period dates, weekday/session bounds, registered
candidate completeness, no overlapping examinations for shared candidates,
room capacity and classification, no overlapping use of a room, and existing
room reservations in other periods. The solver minimizes same-day examinations
for candidates shared between units, daily load spread, and the number of rooms
used. Soft objectives never relax a hard constraint. Candidate assignments are
persisted only after a feasible solver result and a successful database audit;
failed or infeasible runs leave the previous draft intact.

`required_room_type` on an examination is optional. When provided, its value
must match the location `Room.room_type` classification.

## Asynchronous generation

The Officer page and REST endpoint enqueue a database-backed job. Run a worker
alongside the Django web process from the backend directory:

```powershell
..\venv\Scripts\python.exe manage.py run_timetable_generation_worker
```

The worker claims jobs transactionally and updates each job to `QUEUED`,
`RUNNING`, `COMPLETED`, or `FAILED`. The UI polls the job-status endpoint and
shows the actual CP-SAT outcome, diagnostics, and allocation counts. To process
at most one queued job:

```powershell
..\venv\Scripts\python.exe manage.py run_timetable_generation_worker --once
```

## Solver outcomes and diagnostics

- `OPTIMAL`: a valid schedule was found and optimality was proven.
- `FEASIBLE`: a valid schedule was found before the time limit, without an
  optimality proof.
- `INFEASIBLE`: the hard constraints admit no complete schedule.
- `UNKNOWN`: feasibility could not be established within the solver limit.
- `MODEL_INVALID`: the solver rejected the generated model.

An infeasible result identifies examination duration/session or room-capacity
problems where these can be detected before solving; otherwise it recommends
reviewing the period length, sessions, room availability/classifications, and
approved restrictions. Hard constraints are not weakened automatically.

## Validation and tests

Publication runs the persisted timetable audit and is rejected if any
examination or candidate allocation is missing, a duration/session rule is
violated, a room is unsuitable or over capacity, or candidates/rooms conflict.
Published timetables are read-only through the draft scheduling endpoints.
Students' timetable queries are scoped to their own published allocations.

Each generation, explicit validation, successful manual adjustment, and
publication records a monotonically numbered `TimetableVersion`. Its immutable
JSON snapshot includes scheduled examinations, dates, times, rooms, and
candidate IDs, alongside the actor, solver/configuration, validation result,
and adjustment reason. The Officer planner shows recent events; the
period `versions` API returns snapshots for audit and comparison. Manual
adjustments require a reason and are validated server-side before the snapshot
is recorded.

Run the scheduling tests from the backend directory:

```powershell
..\venv\Scripts\python.exe manage.py test scheduling
```

If a test database already exists, Django can reuse it with `--keepdb`.
