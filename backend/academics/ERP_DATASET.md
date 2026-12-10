# Synthetic Kisii academic dataset

This dataset is for local development and testing only. It does not contain or claim to represent real student, lecturer, registration, curriculum, marks, or result records. The supplied school, department, programme names, and their stated mappings are preserved in `data/kisii_catalogue.json`.

## Existing application assessment

The project already models schools, departments, programmes (`Course`), units, students, lecturers, registrations, marks, results workflow, eligibility, examination periods, examinations, and timetable allocation. The implementation extends those models with source/synthetic metadata and programme options. It adds academic terms and lecturer-to-unit teaching assignments. It does not add a second academic record system.

Before this dataset, `Course.department` was required, so school-level Law programmes could not remain unmapped. Courses now also hold their school directly and may have a null department. Student and lecturer department links can be null for those school-level records. Existing `erp_*_id` columns serve as stable external identifiers; new academic data is marked `SYNTHETIC_DEV` and `is_synthetic=True`.

## Supplied catalogue mapping

The catalogue contains 8 schools, 41 supplied departments, and 217 supplied programmes. The department and programme labels are stored exactly as provided. Existing records outside the supplied list are retained; the seeder does not delete or relabel them.

Ten School of Law programmes remain at school level with `department_mapping_status=PENDING_VERIFICATION`. The four Law departments are present but have no programmes assigned. Department of Curriculum, Instruction and Media is also retained without an invented programme list. Existing legacy names such as `School of Information Science and Technology`, `Department of Computer Science`, and `BSc Computer Science` are reported as naming differences instead of being silently merged with the supplied `SCHOOL OF INFORMATION SCIENCE & TECHNOLOGY`, `Department of Computing Science`, and `BSc in Computer Science`.

Programme options are structured for BEd (Arts), BSc in Biology, and BSc in Mathematics while retaining the supplied catalogue labels. Qualification level is normalized to Certificate, Diploma, Postgraduate Diploma, Undergraduate Degree, Master's, or Doctorate. Durations are synthetic estimates and flagged as such.

## Generated academic records

The seeder creates five synthetic units per programme/year/semester. Names are subject-specific test curriculum titles, not approved institutional curricula. Students are assigned unevenly across programmes, one selected academic term, and up to five units from the matching programme year and semester. Student names, admission numbers, staff IDs, programme/unit codes, and ERP IDs are generated and explicitly synthetic.

The default seed creates 2,500 students and 200 lecturers. It covers three consecutive academic years and both semesters. The default snapshot is 2026/2027 Semester 1; term dates and periods are synthetic test fixtures. Most registrations are active, with a small number marked deferred or withdrawn. Historical registered units receive draft/submitted marks for an approximately 85% subset; the current and planned terms remain unmarked. The synthetic example uses a 30/70 CAT/exam split, and grades follow the application's existing grade calculation. No synthetic results are published and no clearance policy is invented.

Generated student and lecturer accounts have unusable passwords. Use an authorized account workflow to set credentials; do not use them as login accounts.

## Commands

From the repository root in Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe backend\manage.py migrate
.\.venv\Scripts\python.exe backend\manage.py seed_erp_data --students 2500 --lecturers 200 --seed 42 --academic-years "2024/2025,2025/2026,2026/2027" --current-academic-year 2026/2027 --current-semester 1
.\.venv\Scripts\python.exe backend\manage.py validate_erp_data
```

Preview the requested configuration without connecting to or changing the database:

```powershell
.\.venv\Scripts\python.exe backend\manage.py seed_erp_data --dry-run
```

The seeder is repeatable for the same seed and options. It updates only records it previously marked synthetic. Existing unmarked/ERP-owned records are reused only where their exact relationship matches, otherwise preserved. Reset is disabled unless both flags are supplied, and it aborts before deleting anything if unmarked related data could be affected:

```powershell
.\.venv\Scripts\python.exe backend\manage.py seed_erp_data --reset-synthetic --confirm-reset-synthetic
```

`validate_erp_data` prints dataset totals, programme coverage by school/department/qualification, units and students by programme, students by academic term, lecturers by school/department, registrations, results, unresolved catalogue mappings, and relationship/identifier checks. It exits nonzero if it finds an invalid or incomplete catalogue/data relationship. Unmapped Law programmes and departments with no supplied programme details are reported as warnings.

## Source and policy boundaries

The catalogue names and explicitly stated school/department relationships are supplied information. Programme duration estimates, unit curricula, synthetic codes, study modes, cohort dates, term dates, generated identities, the 30/70 assessment split, and generated grades are development fixtures only. ERP synchronization must treat the ERP as authoritative and must not replace locally generated records without an authorized reconciliation process.
