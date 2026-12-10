"""Validate ERP-linked academic structures and print catalogue/data coverage."""
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Exists, F, OuterRef, Q

from academics.erp_dataset import catalogue_programmes, load_catalogue
from academics.models import AcademicTerm, Course, Department, Lecturer, LecturerUnitAssignment, Student, StudentMark, Unit, UnitRegistration, School
from authentication.models import User
from scheduling.models import Examination, ExaminationPeriod


class Command(BaseCommand):
    help = 'Validate synthetic/ERP academic relationships and report catalogue completeness.'

    def handle(self, *args, **options):
        catalogue = load_catalogue()
        errors, warnings = [], []
        school_by_name = {s.name: s for s in School.objects.all()}
        missing_schools = [s['name'] for s in catalogue['schools'] if s['name'] not in school_by_name]
        if missing_schools:
            errors.append(f'Missing supplied schools: {", ".join(missing_schools)}')

        missing_departments = []
        no_programme_departments = []
        expected_programme_count = 0
        missing_programmes = []
        pending_programmes = []
        for school_spec in catalogue['schools']:
            school = school_by_name.get(school_spec['name'])
            for dept_spec in school_spec['departments']:
                if not dept_spec['programmes']:
                    no_programme_departments.append((school_spec['name'], dept_spec['name']))
                department = Department.objects.filter(school=school, name=dept_spec['name']).first() if school else None
                if department is None:
                    missing_departments.append((school_spec['name'], dept_spec['name']))
                for programme in dept_spec['programmes']:
                    expected_programme_count += 1
                    found = Course.objects.filter(school=school, department=department, name=programme['name']).exists() if school and department else False
                    if not found:
                        missing_programmes.append((school_spec['name'], dept_spec['name'], programme['name']))
            for programme in school_spec['school_programmes']:
                expected_programme_count += 1
                pending_programmes.append((school_spec['name'], programme['name']))
                found = Course.objects.filter(school=school, department__isnull=True, name=programme['name'],
                                              department_mapping_status='PENDING_VERIFICATION').exists() if school else False
                if not found:
                    missing_programmes.append((school_spec['name'], 'PENDING_VERIFICATION', programme['name']))

        if missing_departments:
            errors.append(f'{len(missing_departments)} supplied departments are missing.')
        if missing_programmes:
            errors.append(f'{len(missing_programmes)} supplied programme records or school-level mappings are missing.')
        if no_programme_departments:
            warnings.append(f'{len(no_programme_departments)} departments have no programme details in the supplied catalogue.')
        if pending_programmes:
            warnings.append(f'{len(pending_programmes)} school-level programmes remain pending departmental verification.')

        # Structural and cross-record consistency checks.
        bad_courses = Course.objects.filter(school__isnull=False, department__isnull=False).exclude(department__school_id=F('school_id')).count()
        bad_students = Student.objects.filter(course__school__isnull=False).exclude(school_id=F('course__school_id')).count()
        bad_student_departments = Student.objects.filter(
            Q(course__department__isnull=False, department__isnull=True) |
            Q(course__department__isnull=True, department__isnull=False) |
            (Q(course__department__isnull=False, department__isnull=False) & ~Q(department_id=F('course__department_id')))
        ).count()
        bad_lecturers = Lecturer.objects.filter(school__isnull=False, department__isnull=False).exclude(department__school_id=F('school_id')).count()
        bad_registrations = UnitRegistration.objects.exclude(student__course_id=F('unit__course_id')).count()
        bad_terms = UnitRegistration.objects.filter(academic_term__isnull=False).filter(
            ~Q(academic_term__academic_year=F('academic_year')) |
            ~Q(academic_term__semester=F('semester'))
        ).count()
        bad_assignments = LecturerUnitAssignment.objects.filter(unit__course__school_id__isnull=False).exclude(
            lecturer__school_id=F('unit__course__school_id')
        ).count()
        bad_mapped_teaching = LecturerUnitAssignment.objects.filter(is_synthetic=True, unit__course__department__isnull=False).exclude(
            lecturer__department_id=F('unit__course__department_id')
        ).count()
        bad_school_level_teaching = LecturerUnitAssignment.objects.filter(
            is_synthetic=True, unit__course__department__isnull=True, lecturer__department__isnull=False
        ).count()
        bad_marks = StudentMark.objects.filter(
            Q(coursework_mark__lt=0) | Q(coursework_mark__gt=40) |
            Q(exam_mark__lt=0) | Q(exam_mark__gt=70) | Q(total_mark__gt=100) |
            ~Q(total_mark=F('coursework_mark') + F('exam_mark'))
        ).count()
        valid_registration = UnitRegistration.objects.filter(
            student_id=OuterRef('student_id'), unit_id=OuterRef('examination__unit_id'),
            academic_year=OuterRef('examination__period__academic_year'),
            semester=OuterRef('examination__period__semester'), registration_status='REGISTERED',
        )
        marks_without_registration = StudentMark.objects.annotate(
            has_registration=Exists(valid_registration),
        ).filter(has_registration=False).count()
        checks = [
            ('programmes assigned to a different school than their department', bad_courses),
            ('students assigned to a different school than their programme', bad_students),
            ('students assigned to a different department than their programme', bad_student_departments),
            ('lecturers assigned to a different school than their department', bad_lecturers),
            ('registrations where student programme and unit programme differ', bad_registrations),
            ('registrations with an academic term/year mismatch', bad_terms),
            ('teaching assignments where lecturer and unit schools differ', bad_assignments),
            ('mapped synthetic teaching assignments with a different lecturer department', bad_mapped_teaching),
            ('school-level synthetic programme units assigned to a department lecturer', bad_school_level_teaching),
            ('results outside the current application mark bounds', bad_marks),
            ('results without a matching registered unit in the examination period', marks_without_registration),
        ]
        for label, count in checks:
            if count:
                errors.append(f'{count} {label}.')

        missing_ids = {
            'schools': School.objects.filter(is_synthetic=True).filter(Q(erp_school_id__isnull=True) | Q(erp_school_id='')).count(),
            'departments': Department.objects.filter(is_synthetic=True).filter(Q(erp_department_id__isnull=True) | Q(erp_department_id='')).count(),
            'programmes': Course.objects.filter(is_synthetic=True).filter(Q(erp_course_id__isnull=True) | Q(erp_course_id='')).count(),
            'units': Unit.objects.filter(is_synthetic=True).filter(Q(erp_unit_id__isnull=True) | Q(erp_unit_id='')).count(),
            'students': Student.objects.filter(is_synthetic=True).filter(Q(erp_student_id__isnull=True) | Q(erp_student_id='')).count(),
            'lecturers': Lecturer.objects.filter(is_synthetic=True).filter(Q(erp_staff_id__isnull=True) | Q(erp_staff_id='')).count(),
            'registrations': UnitRegistration.objects.filter(is_synthetic=True).filter(Q(erp_registration_id__isnull=True) | Q(erp_registration_id='')).count(),
            'results': StudentMark.objects.filter(is_synthetic=True).filter(Q(erp_result_id__isnull=True) | Q(erp_result_id='')).count(),
            'academic terms': AcademicTerm.objects.filter(is_synthetic=True).filter(Q(erp_term_id__isnull=True) | Q(erp_term_id='')).count(),
            'exam periods': ExaminationPeriod.objects.filter(is_synthetic=True).filter(Q(erp_period_id__isnull=True) | Q(erp_period_id='')).count(),
            'examinations': Examination.objects.filter(is_synthetic=True).filter(Q(erp_examination_id__isnull=True) | Q(erp_examination_id='')).count(),
            'users': User.objects.filter(is_synthetic=True).filter(Q(erp_user_id__isnull=True) | Q(erp_user_id='')).count(),
        }
        for model_name, count in missing_ids.items():
            if count:
                errors.append(f'{count} synthetic {model_name} are missing stable ERP identifiers.')

        external_id_fields = [
            (School, 'erp_school_id'), (Department, 'erp_department_id'), (Course, 'erp_course_id'),
            (Unit, 'erp_unit_id'), (Student, 'erp_student_id'), (Lecturer, 'erp_staff_id'),
            (UnitRegistration, 'erp_registration_id'), (StudentMark, 'erp_result_id'),
            (AcademicTerm, 'erp_term_id'), (ExaminationPeriod, 'erp_period_id'),
            (Examination, 'erp_examination_id'), (User, 'erp_user_id'),
            (LecturerUnitAssignment, 'erp_assignment_id'),
        ]
        for model, field in external_id_fields:
            duplicate_count = model.objects.exclude(**{f'{field}__isnull': True}).exclude(**{field: ''}).values(field).annotate(
                total=Count('pk'),
            ).filter(total__gt=1).count()
            if duplicate_count:
                errors.append(f'{duplicate_count} duplicate {model._meta.verbose_name} external identifiers.')

        self.stdout.write(self.style.HTTP_INFO('Kisii academic catalogue and dataset report'))
        self.stdout.write(f"Catalogue source: {catalogue['source']}; generated curricula, identities, codes and dates are synthetic development values.")
        self.stdout.write(f"Schools: {School.objects.count()} total ({School.objects.filter(is_synthetic=True).count()} synthetic); supplied: {len(catalogue['schools'])}.")
        self.stdout.write(f"Departments: {Department.objects.count()} total ({Department.objects.filter(is_synthetic=True).count()} synthetic); supplied: {sum(len(s['departments']) for s in catalogue['schools'])}.")
        self.stdout.write(f"Programmes: {Course.objects.count()} total ({Course.objects.filter(is_synthetic=True).count()} synthetic); supplied: {expected_programme_count}.")
        self.stdout.write(f"Units: {Unit.objects.count()} total ({Unit.objects.filter(is_synthetic=True).count()} synthetic).")
        self.stdout.write(f"Students: {Student.objects.count()} total ({Student.objects.filter(is_synthetic=True).count()} synthetic).")
        self.stdout.write(f"Lecturers: {Lecturer.objects.count()} total ({Lecturer.objects.filter(is_synthetic=True).count()} synthetic).")
        self.stdout.write(f"Unit registrations: {UnitRegistration.objects.count()} total ({UnitRegistration.objects.filter(is_synthetic=True).count()} synthetic).")
        self.stdout.write(f"Results: {StudentMark.objects.count()} total ({StudentMark.objects.filter(is_synthetic=True).count()} synthetic).")
        self.stdout.write(f"Academic terms: {AcademicTerm.objects.count()} total; examination periods: {ExaminationPeriod.objects.count()}, examinations: {Examination.objects.count()}.")

        self.stdout.write('\nProgrammes by supplied school:')
        for school_spec in catalogue['schools']:
            school = school_by_name.get(school_spec['name'])
            count = Course.objects.filter(school=school).count() if school else 0
            self.stdout.write(f"  {school_spec['name']}: {count} programmes")
        self.stdout.write('\nProgrammes by qualification level:')
        for row in Course.objects.values('qualification_level').annotate(total=Count('id')).order_by('qualification_level'):
            self.stdout.write(f"  {row['qualification_level'] or 'UNSPECIFIED'}: {row['total']}")

        self.stdout.write('\nProgramme unit/student coverage:')
        for course in Course.objects.select_related('school', 'department').order_by('school__name', 'department__name', 'name'):
            department = course.department.name if course.department_id else 'PENDING DEPARTMENT MAPPING'
            unit_count = course.units.count()
            student_count = course.students.count()
            self.stdout.write(f"  {course.school.name if course.school_id else 'UNMAPPED'} / {department} / {course.name}: {unit_count} units, {student_count} students [{course.source_system}]")

        self.stdout.write('\nStudents by current academic year and semester:')
        for row in Student.objects.values('current_academic_year', 'current_semester').annotate(total=Count('id')).order_by('current_academic_year', 'current_semester'):
            self.stdout.write(f"  {row['current_academic_year'] or 'UNSPECIFIED'} S{row['current_semester'] or '-'}: {row['total']}")
        self.stdout.write('\nLecturers by school and department:')
        for row in Lecturer.objects.values('school__name', 'department__name').annotate(total=Count('id')).order_by('school__name', 'department__name'):
            self.stdout.write(f"  {row['school__name'] or 'UNMAPPED'} / {row['department__name'] or 'SCHOOL LEVEL'}: {row['total']}")

        self.stdout.write('\nCatalogue completeness:')
        for school_name, department_name in no_programme_departments:
            self.stdout.write(f"  No supplied programme details: {school_name} / {department_name}")
        for school_name, programme_name in pending_programmes:
            self.stdout.write(f"  Department mapping pending: {school_name} / {programme_name}")
        supplied_pairs = {
            (school_spec['name'], department_spec['name'])
            for school_spec in catalogue['schools'] for department_spec in school_spec['departments']
        }
        for department in Department.objects.select_related('school').order_by('school__name', 'name'):
            pair = (department.school.name, department.name)
            if pair not in supplied_pairs:
                self.stdout.write(f"  Existing department preserved outside latest supplied catalogue: {pair[0]} / {pair[1]}")
        # Keep known legacy demo naming differences visible rather than silently equating them.
        legacy_names = [
            ('SCHOOL OF INFORMATION SCIENCE & TECHNOLOGY', 'School of Information Science and Technology'),
            ('Department of Computing Science', 'Department of Computer Science'),
            ('BSc in Computer Science', 'BSc Computer Science'),
        ]
        for supplied, legacy in legacy_names:
            if supplied != legacy and (supplied in [s['name'] for s in catalogue['schools']] or Course.objects.filter(name=legacy).exists()):
                self.stdout.write(f'  Naming difference requiring institutional confirmation: {legacy} ↔ {supplied}')

        for warning in warnings:
            self.stdout.write(self.style.WARNING('WARNING: ' + warning))
        for error in errors:
            self.stdout.write(self.style.ERROR('ERROR: ' + error))
        if errors:
            raise CommandError(f'ERP dataset validation failed with {len(errors)} issue(s).')
        self.stdout.write(self.style.SUCCESS('ERP dataset validation passed.'))
