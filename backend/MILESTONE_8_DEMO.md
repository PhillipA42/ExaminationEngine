# Milestone 8 demonstration environment

## Status and audit summary

The initial code audit is in [`../MILESTONE_8_AUDIT.md`](../MILESTONE_8_AUDIT.md). The repository already contains the academic ERP catalogue, student and invigilator portals, result workflows for lecturers/CODs/Deans, an Examination Officer workspace, timetable generation and validation, allocation, notifications, attendance/booklet capture, malpractice, reconciliation, and a verification runner.

New in this milestone slice:

- `create_demo_users` creates repeatable synthetic user identities linked to the existing synthetic school, department, programme, units, term, and registrations. It refuses to edit accounts or role links that it did not create.
- Two lecturer identities each have LECTURER + COD roles, and two others each have LECTURER + DEAN. All five lecturers receive synthetic teaching assignments. Invigilator duties remain lecturer duties.
- COD and Dean result dashboards now require a scoped lecturer profile. Superuser fallbacks no longer return every department's or school's submissions. ADMIN does not implicitly acquire COD, Dean, or Examination Officer role properties.
- Login routes COD, Dean, Examination Officer, student, lecturer, and demo administrator identities to their corresponding landing pages.
- `/admin/demo/` shows live database counts, demo identities and recent audit events. It is restricted to a staff account with the ADMIN role and returns 403 outside `DEBUG=True`. Its POST verification control invokes the existing `VerificationRunner` and uses CSRF protection.
- Django debug and secret-key settings are environment-controlled. With `DEBUG=False`, `DJANGO_SECRET_KEY` is required and allowed hosts come from `DJANGO_ALLOWED_HOSTS`.
- Generic academic REST endpoints now scope student/lecturer/profile records by the caller's ownership or academic role; source-record writes require an authorized system administrator.

## Demonstration accounts

The command creates 10 students, five lecturer profiles, two Examination Officers, and one System Administrator. Each account uses a unique `@examinationengine.test` email; all are synthetic. It uses the shared development password from `DEMO_ACCOUNT_PASSWORD`, or the local fallback `DemoOnly!2026`; override it at command time with `--password`. These credentials are strictly for local development and must never be used or exposed in production. Passwords are stored only as Django password hashes.

| Category | Login identifiers | Scope/fixture |
|---|---|---|
| Students | `student.demo01` … `student.demo10` | Same mapped synthetic programme; records are private per login. Student 10 has no registration for the ineligible case; student 9 has a deferred unit attempt. |
| Lecturer + COD | `lecturer.demo01`, `lecturer.demo02` | Same synthetic department; each has one lecturer profile and both roles. |
| Lecturer + Dean | `lecturer.demo03`, `lecturer.demo04` | Same synthetic school; each has one lecturer profile and both roles. |
| Lecturer | `lecturer.demo05` | Standard lecturer identity. |
| Examination Officers | `officer.demo01`, `officer.demo02` | Examination Officer role; no academic profile. |
| System Administrator | `admin.demo` | Django staff + ADMIN role; not automatically an academic approval role. |

The command does not create examinations, schedules, allocations, rooms, duties, attendance or malpractice cases. Those must be created through existing workflows; a deterministic scenario command and scenario-only reset are still outstanding.

## Role and portal map

| Role | Landing page | Scope in this implementation |
|---|---|---|
| Student | `/student/` | Existing student pages use the authenticated student's profile; timetable/allocation and notification ownership have existing tests. |
| Lecturer | `/results/lecturer/` | Existing lecturer results and `/invigilator/` duty pages. Assignment-level API access still needs a full endpoint audit. |
| COD | `/results/cod/` | Requires a lecturer profile with a department; result dashboards and review records are department-scoped. |
| Dean | `/results/dean/` | Requires a lecturer profile with a school; result dashboards and reviews are school-scoped. |
| Examination Officer | `/officer/` | Existing officer workspace manages examination operations. |
| System Administrator | `/admin/demo/` | Development-only counts and verification; ordinary system administration remains separate. |

COD/Dean accounts may open their lecturer responsibilities directly at `/results/lecturer/` or `/invigilator/`. Their shared identity is not duplicated.

## PowerShell setup and run order

Run from the repository root. Set local development settings in the current shell; add equivalent values to your ignored root `.env` if desired. Do not copy the demo password or development secret to a deployed environment.

```powershell
$env:DEBUG = "True"
$env:DEMO_ACCOUNT_PASSWORD = "DemoOnly!2026"

.\.venv\Scripts\python.exe backend\manage.py check
.\.venv\Scripts\python.exe backend\manage.py showmigrations
.\.venv\Scripts\python.exe backend\manage.py migrate
.\.venv\Scripts\python.exe backend\manage.py seed_erp_data --students 2500 --lecturers 200 --seed 42
.\.venv\Scripts\python.exe backend\manage.py validate_erp_data
.\.venv\Scripts\python.exe backend\manage.py create_demo_users
.\.venv\Scripts\python.exe backend\manage.py test authentication.test_demo_environment academics.test_erp_dataset
.\.venv\Scripts\python.exe backend\manage.py runserver
```

Open `http://127.0.0.1:8000/login/`. Sign in with one of the login identifiers above and the configured `DEMO_ACCOUNT_PASSWORD`. The existing password field accepts the username. Use `/admin/demo/` after signing in as `admin.demo` to inspect live counts or run verification.

For a production-style configuration, use `DEBUG=False`, set a strong unique `DJANGO_SECRET_KEY`, and set comma-separated `DJANGO_ALLOWED_HOSTS`. Demo-account generation and the control centre are disabled when `DEBUG=False`.

## Suggested demonstration path supported by current workflows

1. Run `validate_erp_data`; inspect supplied catalogue coverage and explicit pending mappings.
2. Sign in as a student and inspect profile, unit registration, eligibility and timetable pages.
3. Sign in as a lecturer and inspect assigned responsibilities or existing invigilation duties.
4. Sign in as COD and Dean to show their respective scoped result review dashboards.
5. Sign in as an Examination Officer, select/create a period and examinations, generate and validate a timetable, review it, then publish through the existing workflow.
6. Return to the student login to confirm published timetable visibility.
7. Use the invigilator portal for an assigned duty, check-in, attendance/booklet recording and malpractice workflow.
8. Run reconciliation for a completed examination and inspect anomalies and audit history in the officer workspace.
9. Sign in as demo administrator and run system verification; review its persisted report.

Steps 5–8 require the operator to configure real linked examination records and rooms through the existing workflows. There is not yet a one-command scripted lifecycle, deterministic scenario catalogue, or scenario-specific destructive reset.

## Verification results and limitations

- New demo environment and API scope tests: **5 passed** on isolated in-memory SQLite after the change.
- Existing academic results/student workflow tests: **30 passed**.
- Authentication, demo/API scope, scheduling, and invigilation tests: **51 passed**.
- Verification tests (including unmapped school-level programme validation): **2 passed**; synthetic ERP dataset tests: **7 passed**.
- Django system checks, compile check, migration consistency (`makemigrations --check --dry-run`), and `git diff --check` passed. Migration consistency was evaluated on the isolated SQLite test settings; no PostgreSQL migration was applied.
- The initial command test exposed a test-runner `DEBUG=False` default; tests now explicitly set the intended development setting. The command itself correctly refuses to run outside development.
- These are focused suites, not a complete run of every repository test module.
- PostgreSQL migration and end-to-end lifecycle were not run from this environment; PostgreSQL was not reachable here. Run the commands above against the project's PostgreSQL database to verify actual deployment state.
- Complete REST API scope audit, cross-portal security matrix, COD/Dean academic overview dashboards, deterministic scenarios (including the 650-candidate fixture), scenario-only reset, all requested notification triggers, and full end-to-end integration tests remain incomplete. Do not treat these as accepted/verified features yet.
- SMS/email delivery is not claimed; local notifications and the project's existing configured delivery mechanisms should be checked against actual provider configuration.
