"""Create a repeatable, explicitly synthetic Kisii academic dataset."""
import random
from collections import Counter, defaultdict
from datetime import date

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academics.erp_dataset import (
    catalogue_programmes, load_catalogue, legacy_course_level, programme_duration,
    qualification_level, stable_id, unit_titles,
)
from academics.models import (
    AcademicTerm, Course, Department, Lecturer, LecturerUnitAssignment, ResultSubmission,
    School, Student, StudentMark, Unit, UnitRegistration,
)
from authentication.models import Role, UserRole
from scheduling.models import Examination, ExaminationPeriod

User = get_user_model()
SOURCE = 'SYNTHETIC_DEV'
CURRENT_YEAR = '2026/2027'

FIRST_NAMES = [
    'Amani', 'Asha', 'Baraka', 'Brian', 'Chebet', 'Daniel', 'Faith', 'Farida',
    'Hassan', 'Irene', 'Jabari', 'James', 'Kamau', 'Linet', 'Miriam', 'Naomi',
    'Nia', 'Njeri', 'Otieno', 'Peter', 'Rose', 'Samson', 'Talia', 'Wanjiku',
    'Yusuf', 'Zawadi', 'Abdi', 'Alice', 'Collins', 'Diana', 'Eunice', 'Kevin',
]
LAST_NAMES = [
    'Achieng', 'Adhiambo', 'Barasa', 'Chepkoech', 'Gitau', 'Juma', 'Kamau',
    'Kiptoo', 'Moraa', 'Muthoni', 'Mwangi', 'Naliaka', 'Nduta', 'Ochieng',
    'Odhiambo', 'Omondi', 'Onyango', 'Rotich', 'Wambui', 'Wekesa', 'Were',
    'Wanjala', 'Kariuki', 'Mutua', 'Nyambura', 'Kilonzo', 'Korir', 'Kipchoge',
]
RANKS = ['Assistant Lecturer', 'Lecturer', 'Senior Lecturer', 'Associate Professor', 'Professor']


def _school_code(index):
    return ['KU-AGRNM', 'KU-ARTSS', 'KU-BUSE', 'KU-EDUHRD', 'KU-HEALTH', 'KU-ISAT', 'KU-LAW', 'KU-PAS'][index]


def _term_dates(academic_year, semester):
    start_year = int(academic_year.split('/')[0])
    if semester == 1:
        return date(start_year, 9, 1), date(start_year, 12, 20)
    end_year = start_year + 1
    return date(end_year, 1, 15), date(end_year, 4, 30)


def _ensure_record(model, lookup, defaults, counters, label):
    """Create/update our own synthetic row; reuse but never alter an unmarked row."""
    obj = model.objects.filter(**lookup).first()
    if obj is None:
        obj = model.objects.create(**lookup, **defaults)
        counters[f'{label}_created'] += 1
        return obj, True
    if not getattr(obj, 'is_synthetic', False):
        counters[f'{label}_preserved'] += 1
        return obj, False
    changed = False
    for key, value in defaults.items():
        if getattr(obj, key) != value:
            setattr(obj, key, value)
            changed = True
    if changed:
        obj.save()
        counters[f'{label}_updated'] += 1
    return obj, True


def _check_reset_safety(obj, seen, blockers):
    """Refuse a reset if deletion would cascade to any unmarked/ordinary record."""
    identity = (obj._meta.label_lower, obj.pk)
    if identity in seen:
        return
    seen.add(identity)
    for relation in obj._meta.related_objects:
        if relation.many_to_many:
            continue
        accessor = relation.get_accessor_name()
        try:
            related = getattr(obj, accessor)
        except (AttributeError, relation.related_model.DoesNotExist):
            continue
        queryset = related.all() if hasattr(related, 'all') else relation.related_model.objects.filter(**{relation.field.name: obj})
        if not hasattr(relation.related_model, 'is_synthetic'):
            if queryset.exists():
                blockers.add(relation.related_model._meta.label)
            continue
        ordinary = queryset.filter(is_synthetic=False)
        if ordinary.exists():
            blockers.add(relation.related_model._meta.label)
        for child in queryset.filter(is_synthetic=True).iterator():
            _check_reset_safety(child, seen, blockers)


def _reset_synthetic(counters):
    models = [
        StudentMark, ResultSubmission, UnitRegistration, LecturerUnitAssignment,
        Examination, ExaminationPeriod, Student, Lecturer, Unit, Course,
        Department, School, AcademicTerm, UserRole, User,
    ]
    roots = []
    for model in models:
        if hasattr(model, 'is_synthetic'):
            roots.extend(model.objects.filter(is_synthetic=True).iterator())
    seen, blockers = set(), set()
    for obj in roots:
        _check_reset_safety(obj, seen, blockers)
    if blockers:
        raise CommandError(
            'Synthetic reset stopped before deleting anything because these unmarked related records '
            f'would be affected: {", ".join(sorted(blockers))}. Resolve or detach them through the normal workflow first.'
        )
    deleted = 0
    for model in models:
        if hasattr(model, 'is_synthetic'):
            count, _ = model.objects.filter(is_synthetic=True).delete()
            deleted += count
    counters['synthetic_rows_reset'] += deleted


class Command(BaseCommand):
    help = 'Seed a repeatable synthetic Kisii academic catalogue, students, lecturers, registrations, and results.'

    def add_arguments(self, parser):
        parser.add_argument('--students', type=int, default=2500)
        parser.add_argument('--lecturers', type=int, default=200)
        parser.add_argument('--seed', type=int, default=42)
        parser.add_argument('--academic-years', default='2024/2025,2025/2026,2026/2027', help='Comma-separated synthetic years; include at least three consecutive years.')
        parser.add_argument('--current-academic-year', default=CURRENT_YEAR)
        parser.add_argument('--current-semester', type=int, default=1)
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--reset-synthetic', action='store_true')
        parser.add_argument('--confirm-reset-synthetic', action='store_true', help='Required safeguard for --reset-synthetic.')

    def handle(self, *args, **options):
        student_count, lecturer_count = options['students'], options['lecturers']
        if student_count < 0 or lecturer_count < 0:
            raise CommandError('--students and --lecturers must be non-negative.')
        academic_years = [value.strip() for value in options['academic_years'].split(',') if value.strip()]
        if len(academic_years) < 3 or len(set(academic_years)) != len(academic_years):
            raise CommandError('--academic-years must contain at least three distinct years.')
        try:
            year_starts = [int(value.split('/')[0]) for value in academic_years]
            valid_format = all(value == f'{start}/{start + 1}' for value, start in zip(academic_years, year_starts))
        except (ValueError, IndexError):
            valid_format = False
            year_starts = []
        if not valid_format or sorted(year_starts) != year_starts or any(b - a != 1 for a, b in zip(year_starts, year_starts[1:])):
            raise CommandError('--academic-years must be consecutive values such as 2024/2025,2025/2026,2026/2027.')
        if options['current_academic_year'] != academic_years[-1] or options['current_semester'] not in (1, 2):
            raise CommandError('The current academic year must be the latest supplied year and current semester must be 1 or 2.')
        options['academic_years'] = ','.join(academic_years)
        if options['reset_synthetic'] and not options['confirm_reset_synthetic']:
            raise CommandError('--reset-synthetic is destructive and requires --confirm-reset-synthetic.')
        catalogue = load_catalogue()
        programme_specs = list(catalogue_programmes(catalogue))
        department_count = sum(len(s['departments']) for s in catalogue['schools'])
        if options['dry_run']:
            self.stdout.write(self.style.WARNING('DRY RUN: no database records were changed.'))
            self.stdout.write(f"Catalogue: {len(catalogue['schools'])} schools, {department_count} departments, {len(programme_specs)} programmes.")
            self.stdout.write(f"Requested synthetic data: {student_count} students, {lecturer_count} lecturers; seed={options['seed']}.")
            self.stdout.write(f"Academic terms: {', '.join(academic_years)}, semesters 1–2; current snapshot {options['current_academic_year']} S{options['current_semester']}.")
            self.stdout.write('Estimated units: programmes × 5 units per semester/year of synthetic duration.')
            self.stdout.write('Estimated registrations: up to five units per student in one selected academic term.')
            self.stdout.write('Synthetic historical marks are generated only for a subset of historical registrations.')
            return

        with transaction.atomic():
            self._seed(options, catalogue, programme_specs)

    def _seed(self, options, catalogue, programme_specs):
        student_count, lecturer_count = options['students'], options['lecturers']
        counters = Counter()
        rng = random.Random(options['seed'])
        if options['reset_synthetic']:
            _reset_synthetic(counters)

        school_records = {}
        department_records = {}
        programme_records = []
        for school_index, school_spec in enumerate(catalogue['schools'], start=1):
            school_ext = stable_id('SCHOOL', school_spec['name'])
            school = School.objects.filter(erp_school_id=school_ext).first()
            if school is None:
                school = School.objects.filter(name=school_spec['name']).first()
            defaults = {'code': _school_code(school_index - 1), 'name': school_spec['name'],
                        'description': 'Supplied catalogue structure; synthetic local ERP representation.',
                        'source_system': SOURCE, 'is_synthetic': True, 'sync_status': 'LOCAL'}
            if school is None:
                school = School.objects.create(erp_school_id=school_ext, **defaults)
                counters['school_created'] += 1
                managed = True
            elif school.is_synthetic:
                for key, value in defaults.items():
                    setattr(school, key, value)
                school.erp_school_id = school_ext
                school.save()
                counters['school_updated'] += 1
                managed = True
            else:
                counters['school_preserved'] += 1
                managed = False
            if not managed and school.name != school_spec['name']:
                counters['school_skipped'] += 1
                continue
            school_records[school_spec['name']] = school

            for department_index, department_spec in enumerate(school_spec['departments'], start=1):
                dept_name = department_spec['name']
                dept_ext = stable_id('DEPT', school_spec['name'], dept_name)
                department = Department.objects.filter(erp_department_id=dept_ext).first()
                if department is None:
                    department = Department.objects.filter(school=school, name=dept_name).first()
                defaults = {
                    'school': school,
                    'code': f'D{school_index:02d}{department_index:02d}',
                    'name': dept_name,
                    'description': department_spec.get('catalogue_status', 'PROGRAMMES_SUPPLIED'),
                    'source_system': SOURCE, 'is_synthetic': True, 'sync_status': 'LOCAL',
                }
                if department is None:
                    department = Department.objects.create(erp_department_id=dept_ext, **defaults)
                    counters['department_created'] += 1
                elif department.is_synthetic:
                    for key, value in defaults.items():
                        setattr(department, key, value)
                    department.erp_department_id = dept_ext
                    department.save()
                    counters['department_updated'] += 1
                else:
                    counters['department_preserved'] += 1
                department_records[(school_spec['name'], dept_name)] = department

            school_programmes = list(school_spec['school_programmes'])
            for department_spec in school_spec['departments']:
                department_index = next(i for i, d in enumerate(school_spec['departments'], start=1) if d['name'] == department_spec['name'])
                for programme_index, programme_spec in enumerate(department_spec['programmes'], start=1):
                    level = qualification_level(programme_spec['name'])
                    ext = stable_id('PROGRAMME', school_spec['name'], department_spec['name'], programme_spec['catalogue_label'])
                    department = department_records[(school_spec['name'], department_spec['name'])]
                    course = Course.objects.filter(erp_course_id=ext).first()
                    if course is None:
                        course = Course.objects.filter(school=school, department=department, name=programme_spec['name']).first()
                    defaults = {
                        'school': school, 'department': department,
                        'code': f'SYN{school_index:02d}{department_index:02d}P{programme_index:03d}',
                        'name': programme_spec['name'], 'catalogue_label': programme_spec['catalogue_label'],
                        'level': legacy_course_level(level), 'qualification_level': level,
                        'duration': programme_duration(level), 'duration_is_synthetic': True,
                        'programme_options': programme_spec['options'], 'study_modes': [],
                        'department_mapping_status': 'MAPPED', 'status': 'ACTIVE',
                        'source_system': SOURCE, 'is_synthetic': True, 'sync_status': 'LOCAL',
                    }
                    if course is None:
                        course = Course.objects.create(erp_course_id=ext, **defaults)
                        counters['programme_created'] += 1
                        can_seed_units = True
                    elif course.is_synthetic:
                        for key, value in defaults.items():
                            setattr(course, key, value)
                        course.erp_course_id = ext
                        course.save()
                        counters['programme_updated'] += 1
                        can_seed_units = True
                    else:
                        counters['programme_preserved'] += 1
                        can_seed_units = False
                    programme_records.append((school_spec, department_spec, programme_spec, course, level, can_seed_units))

            for programme_index, programme_spec in enumerate(school_programmes, start=1):
                level = qualification_level(programme_spec['name'])
                ext = stable_id('PROGRAMME', school_spec['name'], 'SCHOOL_LEVEL', programme_spec['catalogue_label'])
                course = Course.objects.filter(erp_course_id=ext).first()
                if course is None:
                    course = Course.objects.filter(school=school, department__isnull=True, name=programme_spec['name']).first()
                defaults = {
                    'school': school, 'department': None,
                    'code': f'SYN{school_index:02d}00P{programme_index:03d}',
                    'name': programme_spec['name'], 'catalogue_label': programme_spec['catalogue_label'],
                    'level': legacy_course_level(level), 'qualification_level': level,
                    'duration': programme_duration(level), 'duration_is_synthetic': True,
                    'programme_options': programme_spec['options'], 'study_modes': [],
                    'department_mapping_status': programme_spec['department_mapping_status'],
                    'status': 'ACTIVE', 'source_system': SOURCE, 'is_synthetic': True, 'sync_status': 'LOCAL',
                }
                if course is None:
                    course = Course.objects.create(erp_course_id=ext, **defaults)
                    counters['programme_created'] += 1
                    can_seed_units = True
                elif course.is_synthetic:
                    for key, value in defaults.items():
                        setattr(course, key, value)
                    course.erp_course_id = ext
                    course.save()
                    counters['programme_updated'] += 1
                    can_seed_units = True
                else:
                    counters['programme_preserved'] += 1
                    can_seed_units = False
                programme_records.append((school_spec, None, programme_spec, course, level, can_seed_units))

        # Build deliberately synthetic curricula. Codes and ERP IDs are stable across runs.
        for school_spec, department_spec, programme_spec, course, level, can_seed_units in programme_records:
            if not can_seed_units:
                continue
            duration = course.duration or programme_duration(level)
            for year in range(1, duration + 1):
                for semester in (1, 2):
                    titles = unit_titles(course.name, level, year, semester)
                    for unit_index, title in enumerate(titles, start=1):
                        unit_ext = stable_id('UNIT', course.erp_course_id, year, semester, unit_index)
                        defaults = {
                            'course': course,
                            'code': f'{course.code}Y{year:02d}S{semester}U{unit_index:02d}',
                            'name': title,
                            'credit_hours': 3.00 if level in {'UNDERGRADUATE_DEGREE', 'MASTERS'} else 2.00,
                            'year_of_study': year,
                            'semester': semester,
                            'is_core': unit_index < 5,
                            'curriculum_note': 'Synthetic development curriculum; not an official Kisii University curriculum.',
                            'status': 'ACTIVE', 'source_system': SOURCE, 'is_synthetic': True, 'sync_status': 'LOCAL',
                        }
                        unit, created = _ensure_record(Unit, {'erp_unit_id': unit_ext}, defaults, counters, 'unit')
                        if not created and not unit.is_synthetic:
                            counters['unit_preserved'] += 1

        # Synthetic academic terms span three academic years; dates are test fixtures only.
        term_specs = [(year, semester) for year in options['academic_years'].split(',') for semester in (1, 2)]
        current_term = (options['current_academic_year'], options['current_semester'])
        terms = {}
        for academic_year, semester in term_specs:
            starts_on, ends_on = _term_dates(academic_year, semester)
            ext = stable_id('TERM', academic_year, semester)
            existing = AcademicTerm.objects.filter(erp_term_id=ext).first()
            if existing is None:
                existing = AcademicTerm.objects.filter(academic_year=academic_year, semester=semester).first()
            defaults = {
                'academic_year': academic_year, 'semester': semester,
                'starts_on': starts_on, 'ends_on': ends_on,
                'status': 'CURRENT' if (academic_year, semester) == current_term else 'PLANNED' if (academic_year, semester) > current_term else 'HISTORICAL',
                'source_system': SOURCE, 'is_synthetic': True, 'sync_status': 'LOCAL',
            }
            if existing is None:
                term = AcademicTerm.objects.create(erp_term_id=ext, **defaults)
                counters['term_created'] += 1
            elif existing.is_synthetic:
                for key, value in defaults.items():
                    setattr(existing, key, value)
                existing.erp_term_id = ext
                existing.save()
                term = existing
                counters['term_updated'] += 1
            else:
                term = existing
                counters['term_preserved'] += 1
            terms[(academic_year, semester)] = term

        # Synthetic staff are assigned within their school/department; unmapped Law staff remain school-level.
        departments = [d for d in department_records.values()]
        dept_programme_weights = Counter()
        for school_spec, dept_spec, programme_spec, course, level, can_seed in programme_records:
            if dept_spec:
                dept_programme_weights[department_records[(school_spec['name'], dept_spec['name'])].pk] += 1
        lecturer_role, _ = Role.objects.get_or_create(name=Role.LECTURER, defaults={'description': 'Lecturer / Invigilator'})
        lecturer_records = []
        lecturer_contexts = [(department.school, department) for department in departments]
        school_level_contexts = [
            (school_records[school_spec['name']], None)
            for school_spec in catalogue['schools'] if school_spec['school_programmes']
        ]
        lecturer_contexts.extend(school_level_contexts)
        context_weights = [
            max(1, dept_programme_weights.get(department.pk, 0)) if department else
            max(1, len(next(s for s in catalogue['schools'] if school_records[s['name']].pk == school.pk)['school_programmes']))
            for school, department in lecturer_contexts
        ]
        for index in range(1, lecturer_count + 1):
            if lecturer_contexts:
                if index <= len(lecturer_contexts):
                    school, department = lecturer_contexts[index - 1]
                else:
                    school, department = rng.choices(lecturer_contexts, weights=context_weights, k=1)[0]
            else:
                school, department = rng.choice(list(school_records.values())), None
            username = f'synlecturer{index:05d}'
            user_ext = stable_id('USER', 'LECTURER', index)
            user = User.objects.filter(erp_user_id=user_ext).first()
            if user is None:
                user = User.objects.filter(username=username).first()
            if user is None:
                user = User(username=username, email=f'{username}@example.test', first_name=rng.choice(FIRST_NAMES),
                            last_name=rng.choice(LAST_NAMES), is_active=True, erp_user_id=user_ext,
                            source_system=SOURCE, is_synthetic=True, sync_status='LOCAL')
                user.set_unusable_password()
                user.save()
                counters['lecturer_user_created'] += 1
            elif not user.is_synthetic:
                counters['lecturer_preserved'] += 1
                continue
            profile_ext = stable_id('STAFF', index)
            profile = Lecturer.objects.filter(erp_staff_id=profile_ext).first()
            if profile is None:
                profile = Lecturer.objects.filter(user=user).first()
            defaults = {
                'user': user, 'school': school, 'department': department,
                'staff_number': f'SYN-STAFF-{index:06d}',
                'designation': RANKS[(index - 1) % len(RANKS)], 'status': 'ACTIVE',
                'source_system': SOURCE, 'is_synthetic': True, 'sync_status': 'LOCAL',
            }
            if profile is None:
                profile = Lecturer.objects.create(erp_staff_id=profile_ext, **defaults)
                counters['lecturer_created'] += 1
            elif profile.is_synthetic:
                for key, value in defaults.items():
                    setattr(profile, key, value)
                profile.erp_staff_id = profile_ext
                profile.save()
                counters['lecturer_updated'] += 1
            else:
                counters['lecturer_preserved'] += 1
                continue
            UserRole.objects.get_or_create(user=user, role=lecturer_role, defaults={'is_synthetic': True, 'source_system': SOURCE})
            lecturer_records.append(profile)

        # Give every programme at least one sample student when the requested size permits.
        seedable_programmes = [p for p in programme_records if p[5] and p[3].is_synthetic]
        if student_count and not seedable_programmes:
            raise CommandError('No synthetic programmes are available for student seeding.')
        allocations = []
        if student_count >= len(seedable_programmes):
            allocations.extend(seedable_programmes)
            weights = []
            for record in seedable_programmes:
                level = record[4]
                weights.append({'UNDERGRADUATE_DEGREE': 10, 'DIPLOMA': 5, 'CERTIFICATE': 2,
                                'MASTERS': 3, 'POSTGRADUATE_DIPLOMA': 2, 'DOCTORATE': 1}[level])
            allocations.extend(rng.choices(seedable_programmes, weights=weights, k=student_count - len(allocations)))
        else:
            allocations = seedable_programmes[:student_count]
        # Deterministic shuffling spreads catalogue programmes across synthetic ID ranges.
        rng.shuffle(allocations)

        registration_specs = []
        registrations_by_term_unit = defaultdict(list)
        study_terms = [term for term in term_specs if term <= current_term]
        term_weights = [15] * max(0, len(study_terms) - 1) + [10]
        for index, record in enumerate(allocations, start=1):
            school_spec, department_spec, programme_spec, course, level, _ = record
            if course.school_id is None:
                counters['student_skipped_missing_school'] += 1
                continue
            academic_year, semester = rng.choices(study_terms, weights=term_weights, k=1)[0]
            term = terms[(academic_year, semester)]
            year_of_study = rng.randint(1, max(1, course.duration or 1))
            cohort_start = int(academic_year.split('/')[0]) - year_of_study + 1
            cohort = f'{cohort_start}/{cohort_start + 1}'
            username = f'synstudent{index:06d}'
            user_ext = stable_id('USER', 'STUDENT', index)
            user = User.objects.filter(erp_user_id=user_ext).first()
            if user is None:
                user = User.objects.filter(username=username).first()
            if user is None:
                user = User(username=username, email=f'{username}@example.test', first_name=rng.choice(FIRST_NAMES),
                            last_name=rng.choice(LAST_NAMES), is_active=True, erp_user_id=user_ext,
                            source_system=SOURCE, is_synthetic=True, sync_status='LOCAL')
                user.set_unusable_password()
                user.save()
                counters['student_user_created'] += 1
            elif not user.is_synthetic:
                counters['student_skipped_username_collision'] += 1
                continue
            student_ext = stable_id('STUDENT', index)
            reg_number = f'SYN-{cohort_start}-{index:06d}'
            student = Student.objects.filter(erp_student_id=student_ext).first()
            if student is None:
                student = Student.objects.filter(user=user).first()
            status = 'DEFERRED' if index % 61 == 0 else 'INACTIVE' if index % 127 == 0 else 'ACTIVE'
            defaults = {
                'user': user, 'registration_number': reg_number, 'course': course,
                'department': course.department, 'school': course.school,
                'year_of_study': year_of_study, 'admission_cohort': cohort,
                'study_mode': 'FULL_TIME' if index % 5 else 'PART_TIME',
                'current_academic_year': academic_year, 'current_semester': semester,
                'status': status, 'source_system': SOURCE, 'is_synthetic': True, 'sync_status': 'LOCAL',
            }
            if student is None:
                student = Student.objects.create(erp_student_id=student_ext, **defaults)
                counters['student_created'] += 1
            elif student.is_synthetic:
                for key, value in defaults.items():
                    setattr(student, key, value)
                student.erp_student_id = student_ext
                student.save()
                counters['student_updated'] += 1
            else:
                counters['student_skipped_existing_profile'] += 1
                continue
            UserRole.objects.get_or_create(user=user, role=Role.objects.get_or_create(name=Role.STUDENT)[0],
                                           defaults={'is_synthetic': True, 'source_system': SOURCE})
            candidates = list(Unit.objects.filter(course=course, year_of_study=year_of_study, semester=semester, is_synthetic=True).order_by('code')[:5])
            for unit in candidates:
                registration_ext = stable_id('REG', student_ext, unit.erp_unit_id, academic_year, semester)
                registration_status = 'REGISTERED' if status == 'ACTIVE' else 'DEFERRED' if status == 'DEFERRED' else 'WITHDRAWN'
                registration_specs.append((student, unit, term, academic_year, semester, registration_ext, registration_status))

        existing_registration_keys = set(UnitRegistration.objects.filter(
            student_id__in={r[0].pk for r in registration_specs},
            unit_id__in={r[1].pk for r in registration_specs},
            academic_year__in={r[3] for r in registration_specs},
        ).values_list('student_id', 'unit_id', 'academic_year', 'semester')) if registration_specs else set()
        new_registrations = []
        for student, unit, term, academic_year, semester, ext, registration_status in registration_specs:
            key = (student.pk, unit.pk, academic_year, semester)
            if key in existing_registration_keys:
                continue
            new_registrations.append(UnitRegistration(
                student=student, unit=unit, academic_term=term, academic_year=academic_year,
                semester=semester, registration_status=registration_status, erp_registration_id=ext,
                source_system=SOURCE, is_synthetic=True, sync_status='LOCAL',
            ))
            existing_registration_keys.add(key)
        if new_registrations:
            UnitRegistration.objects.bulk_create(new_registrations, batch_size=1000)
        counters['registration_created'] += len(new_registrations)

        synthetic_registrations = list(UnitRegistration.objects.filter(is_synthetic=True, registration_status='REGISTERED',
                                                                         student__is_synthetic=True, unit__is_synthetic=True).select_related(
            'student', 'unit', 'academic_term', 'unit__course', 'unit__course__school', 'unit__course__department'))
        term_periods = {}
        for key, term in terms.items():
            academic_year, semester = key
            starts_on, ends_on = _term_dates(academic_year, semester)
            ext = stable_id('EXAM-PERIOD', academic_year, semester)
            period, created = _ensure_record(ExaminationPeriod, {'erp_period_id': ext}, {
                'name': f'Synthetic development examinations {academic_year} Semester {semester}',
                'academic_year': academic_year, 'semester': semester,
                'start_date': starts_on, 'end_date': ends_on,
                'status': 'DRAFT' if (academic_year, semester) >= current_term else 'ARCHIVED',
                'source_system': SOURCE, 'is_synthetic': True,
            }, counters, 'exam_period')
            term_periods[key] = period if period.is_synthetic else None

        needed_pairs = sorted({(r.academic_year, r.semester, r.unit_id) for r in synthetic_registrations})
        units_by_id = {registration.unit_id: registration.unit for registration in synthetic_registrations}
        examinations = {}
        for academic_year, semester, unit_id in needed_pairs:
            period = term_periods[(academic_year, semester)]
            if period is None:
                continue
            unit = units_by_id[unit_id]
            ext = stable_id('EXAM', period.erp_period_id or period.pk, unit.erp_unit_id)
            exam, created = _ensure_record(Examination, {'erp_examination_id': ext}, {
                'period': period, 'unit': unit, 'examination_type': 'FINAL',
                'duration_minutes': 180, 'status': 'PENDING' if (academic_year, semester) >= current_term else 'COMPLETED',
                'source_system': SOURCE, 'is_synthetic': True,
            }, counters, 'examination')
            examinations[(academic_year, semester, unit_id)] = exam if exam.is_synthetic else None

        lecturers_by_dept = defaultdict(list)
        lecturers_by_school = defaultdict(list)
        for lecturer in lecturer_records:
            lecturers_by_school[lecturer.school_id].append(lecturer)
            if lecturer.department_id:
                lecturers_by_dept[lecturer.department_id].append(lecturer)
        assignment_map = {}
        for academic_year, semester, unit_id in needed_pairs:
            term = terms[(academic_year, semester)]
            unit = units_by_id[unit_id]
            course = unit.course
            if course.department_id:
                pool = lecturers_by_dept.get(course.department_id, [])
            else:
                # Keep school-level programme teaching staff unmapped at department level too.
                pool = [lecturer for lecturer in lecturers_by_school.get(course.school_id, []) if lecturer.department_id is None]
            if not pool:
                continue
            lecturer = pool[(unit_id + semester) % len(pool)]
            ext = stable_id('TEACHING', lecturer.erp_staff_id, unit.erp_unit_id, academic_year, semester)
            assignment, created = _ensure_record(LecturerUnitAssignment, {
                'lecturer': lecturer, 'unit': unit, 'academic_term': term,
            }, {'assignment_type': 'LECTURING', 'erp_assignment_id': ext, 'source_system': SOURCE,
                'is_synthetic': True, 'sync_status': 'LOCAL'}, counters, 'assignment')
            assignment_map[(academic_year, semester, unit_id)] = assignment

        # Historical sample marks use a clearly synthetic 30/70 assessment split and stay unpublished.
        result_submission_map = {}
        mark_rows = []
        for registration in synthetic_registrations:
            if (registration.academic_year, registration.semester) >= current_term:
                continue
            deterministic = random.Random(f"{options['seed']}:{registration.erp_registration_id}")
            if deterministic.random() >= 0.85:
                continue
            key = (registration.academic_year, registration.semester, registration.unit_id)
            exam = examinations.get(key)
            assignment = assignment_map.get(key)
            if not exam:
                continue
            submission = None
            if assignment:
                submission_key = (exam.pk, assignment.lecturer_id)
                submission = result_submission_map.get(submission_key)
                if submission is None:
                    sub_ext = stable_id('RESULT-SUBMISSION', exam.erp_examination_id, assignment.lecturer.erp_staff_id)
                    submission, created = _ensure_record(ResultSubmission, {
                        'examination': exam, 'lecturer': assignment.lecturer,
                    }, {
                        'unit': registration.unit, 'academic_year': registration.academic_year,
                        'semester': registration.semester, 'department': registration.unit.course.department,
                        'school': registration.unit.course.school,
                        'status': 'SUBMITTED' if deterministic.random() > .1 else 'DRAFT',
                        'source_system': SOURCE, 'is_synthetic': True,
                    }, counters, 'result_submission')
                    if not submission.is_synthetic:
                        submission = None
                    result_submission_map[submission_key] = submission
            result_ext = stable_id('RESULT', registration.erp_registration_id)
            if StudentMark.objects.filter(student=registration.student, examination=exam).exists():
                continue
            coursework = deterministic.randint(0, 30)
            exam_mark = deterministic.randint(0, 70)
            total = coursework + exam_mark
            grade = 'A' if total >= 70 else 'B' if total >= 60 else 'C' if total >= 50 else 'D' if total >= 40 else 'E'
            mark_rows.append(StudentMark(
                student=registration.student, examination=exam,
                coursework_mark=coursework, exam_mark=exam_mark, total_mark=total, grade=grade,
                submitted_by=assignment.lecturer if assignment else None, submission=submission,
                status=submission.status if submission else 'SUBMITTED',
                erp_result_id=result_ext, grading_scheme='SYNTHETIC_30_70_DEVELOPMENT',
                source_system=SOURCE, is_synthetic=True, sync_status='LOCAL',
            ))
        if mark_rows:
            StudentMark.objects.bulk_create(mark_rows, batch_size=1000)
        counters['result_created'] += len(mark_rows)

        self.stdout.write(self.style.SUCCESS('Synthetic Kisii ERP development dataset is ready.'))
        for label in (
            'school', 'department', 'programme', 'unit', 'term', 'student_user', 'student',
            'lecturer_user', 'lecturer', 'registration', 'exam_period', 'examination',
            'assignment', 'result_submission', 'result', 'synthetic_rows_reset',
        ):
            if counters[label + '_created'] or counters[label + '_updated'] or counters[label + '_preserved']:
                self.stdout.write(f"{label.replace('_', ' ').title()}: {counters[label + '_created']} created, {counters[label + '_updated']} updated, {counters[label + '_preserved']} preserved")
        if counters['synthetic_rows_reset']:
            self.stdout.write(f"Synthetic rows safely reset: {counters['synthetic_rows_reset']}")
        self.stdout.write(f"Synthetic registrations: {UnitRegistration.objects.filter(is_synthetic=True).count()}")
        self.stdout.write(f"Synthetic results: {StudentMark.objects.filter(is_synthetic=True).count()}")
        self.stdout.write('Synthetic student and lecturer login accounts have unusable passwords; assign credentials through an authorized workflow.')
