# Milestone 8 system audit and implementation plan

Audit performed before Milestone 8 implementation. This report describes the code currently present in this checkout; a live PostgreSQL-backed operational run was not available during this audit.

## A. Existing functionality

- **Django and database:** Django project configuration, PostgreSQL backend, environment-file loading, DRF, JWT and session authentication are configured in `backend/config/settings.py`. The configured local development settings currently hard-code `DEBUG=True`, wildcard hosts, and an insecure fallback secret, so production safety is not established.
- **Academic records:** `academics` models schools, departments, programmes (`Course`), units, students, lecturers, registrations, terms, teaching assignments, marks, result submissions, eligibility, notifications, and reconciliation records. The previous milestone added a supplied catalogue and idempotent synthetic ERP seeder/validator. School-level Law programmes are explicitly unmapped.
- **Identity and roles:** A custom Django user, role catalog, user-role links, login page, token endpoint, profile endpoint and role-derived properties exist. A Student or Lecturer profile is also used as identity context; lecturer duties are the invigilator identity. Login routes students, officers and lecturers, but no dedicated admin portal is routed.
- **Student portal:** Profile, units/history, eligibility, timetable, exam pass, attendance, results, notifications, help and venue pages exist. The related tests cover ownership of timetable/allocation/notifications and student pages.
- **Lecturer and invigilator:** Lecturer results/mark entry and invigilation dashboards, duty roster, check-in, attendance, booklet serials, session close and malpractice reporting exist. Services validate an assigned duty and examination window; no student QR attendance flow exists.
- **COD and Dean:** Result dashboards and approval workflows exist and use the lecturer profile for department/school scope. Result approval workflow and cross-scope cases are covered by tests.
- **Examination Officer:** Officer dashboard/workspace supports periods, examinations, rooms, sessions, reconciliation, case/anomaly review, exports and verification. Scheduling web and REST endpoints create/validate schedules, allocate rooms/candidates, version timetable drafts, and publish only after validation.
- **Scheduling:** A constraint checker and generation solver handle period boundaries, student and room clashes, capacity, registration/eligibility, room suitability and multi-room allocation. Tests cover multi-room generation, infeasible plans, clashes, authorization, student timetable isolation and publication gating.
- **Operations and assurance:** Invigilation audit/session data, booklet tracking, malpractice cases/evidence/audit, reconciliation report/anomalies, result workflow audit, notifications/delivery status and a non-destructive system verification runner are modeled. Management commands exist for ERP data, reminders, reconciliation, hierarchy sync, timetable worker and system verification.
- **UI:** Existing templates use the project Bootstrap base and static styles. There is no admin Demo Control Centre template or route.

## B. Incomplete functionality

- There is no dedicated deterministic generator for login-ready demo accounts. The ERP seeder deliberately creates accounts with unusable passwords. It has no authenticated six-category account roster, scenarios, or demo-only credentials documentation.
- Result dashboards provide lecturer/COD/Dean review pages, but there are no comparable school-wide academic overview pages for COD and Dean, nor a dedicated administrator integration dashboard.
- Existing notification infrastructure supports persisted in-app records and console/configured delivery pathways, but actual end-to-end delivery for every milestone action has not been verified. SMS/email delivery cannot be claimed without configured providers.
- Reconciliation checks a meaningful registration/allocation/attendance/booklet/results chain, while completeness of every requested anomaly class and case resolution across the portal requires additional scenario-backed verification.
- Existing verification checks structural and workflow invariants; they do not yet verify every cross-portal visibility requirement or demo-account role mapping.
- There is no complete scripted lifecycle tying seeded academic records to an officer-created, reviewed, published timetable and then to day-of-exam operations.
- There are no explicit reset controls for demonstration scenarios; the ERP seeder's destructive reset applies to the whole synthetic ERP dataset and is not an acceptable scenario-only reset.

## C. Integration gaps and risks found

- `unified_login` routes any lecturer profile to the invigilator dashboard and does not route COD/Dean users to their role dashboards.
- The COD/Dean results dashboards contain superuser fallback branches that can select the first department/school or all submissions. This is a scope risk, even though ordinary COD/Dean detail queries are scoped.
- COD/Dean roles are separate `UserRole` records; a shared lecturer profile supports multi-role identity, but there is no automated demo setup that creates and verifies those combinations.
- Generic academic DRF `ModelViewSet`s initially exposed broad authenticated querysets; the Milestone 8 implementation now scopes academic record querysets and restricts source writes to system administrators. Location and operational APIs still need endpoint-by-endpoint scope review.
- Existing examination management, scheduling, invigilation, malpractice and reconciliation records are separate connected components, but an end-to-end seeded lifecycle and all required notification triggers are not demonstrated by a single reusable scenario command.
- `VerificationRunner._structure` checks `Student.department` against `Course.department` using joins that need explicit null handling for unmapped programmes; dataset-specific validation already handles unmapped state more carefully.
- The supplied brief names specific 650-candidate room capacities and test anomalies; these should be test fixtures and must not be inserted into ordinary ERP catalogue records as if they were institutional facts.

## D. Genuinely missing capabilities

- Development-only, repeatable demo identities with multi-role lecturer identities and explicit synthetic provenance.
- Six-role authorization/scope validation report and cross-portal integration checks.
- Development-only Demo Control Centre, backed by live database counts and protected scenario/validation actions.
- Deterministic connected scenario setup for normal/ineligible/clash/multi-room/multi-role/invigilation/malpractice/missing-result cases and scenario-only safe reset.
- Integration tests proving role scope and actual cross-portal record flow for the new scenarios.
- Step-by-step operator and PowerShell documentation for accounts, portal routes, scenario setup, validation, and limitations.

## E. Controlled implementation plan

1. Preserve this audit and map each deliverable to existing models/services before changing code.
2. Add an idempotent, development-only `create_demo_users` command that links users to existing synthetic academic records and refuses production use or collisions with non-synthetic accounts.
3. Close confirmed COD/Dean scope leaks and add tests for each scoped query; audit DRF endpoints separately rather than blanket-changing API behavior.
4. Add a reusable cross-portal verification service/command and deterministic scenario generation using existing examination, allocation, invigilation, malpractice and reconciliation services.
5. Add a development-only System Administrator Demo Control Centre with actual ORM counts and CSRF-protected actions; no frontend-only controls.
6. Add scenario-only reset guarded by provenance and cascade checks; retain the existing ERP catalogue and all unmarked records.
7. Run focused new tests and relevant existing test suites, recording backend/database used and every failure. Do not claim external notification delivery or PostgreSQL lifecycle verification unless observed.
8. Document exact Windows PowerShell commands, portal paths, demo credentials handling, expected scenario outcomes, security boundaries and remaining gaps.

This audit is a snapshot. Items will be marked verified only after the corresponding tests or workflow exercise run successfully.
