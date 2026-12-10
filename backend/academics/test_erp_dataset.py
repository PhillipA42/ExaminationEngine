from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase

from academics.erp_dataset import catalogue_programmes, load_catalogue, qualification_level
from academics.models import Course, Lecturer, Student, Unit, UnitRegistration, StudentMark
from authentication.models import User


class KisiiCatalogueTests(SimpleTestCase):
    def test_supplied_catalogue_counts_and_names_are_preserved(self):
        catalogue = load_catalogue()
        self.assertEqual(len(catalogue['schools']), 8)
        self.assertEqual(sum(len(s['departments']) for s in catalogue['schools']), 41)
        self.assertEqual(sum(1 for _ in catalogue_programmes(catalogue)), 217)
        names = {school['name'] for school in catalogue['schools']}
        self.assertIn('SCHOOL OF INFORMATION SCIENCE & TECHNOLOGY', names)
        self.assertIn('Department of Economics', {d['name'] for s in catalogue['schools'] for d in s['departments']})
        law = next(s for s in catalogue['schools'] if s['name'] == 'SCHOOL OF LAW')
        self.assertEqual(len(law['departments']), 4)
        self.assertEqual(len(law['school_programmes']), 10)
        self.assertTrue(all(p['department_mapping_status'] == 'PENDING_VERIFICATION' for p in law['school_programmes']))

    def test_options_and_qualification_levels_are_structured(self):
        catalogue = load_catalogue()
        programmes = [p for _, _, p, _ in catalogue_programmes(catalogue)]
        biology = next(p for p in programmes if p['catalogue_label'] == 'BSc in Biology (Botany or Zoology option)')
        mathematics = next(p for p in programmes if p['catalogue_label'] == 'BSc in Mathematics (Pure, Applied and Statistics)')
        bed_arts = next(p for p in programmes if p['catalogue_label'].startswith('BEd (Arts)'))
        self.assertEqual(biology['options'], ['Botany', 'Zoology'])
        self.assertEqual(mathematics['options'], ['Pure Mathematics', 'Applied Mathematics', 'Statistics'])
        self.assertEqual(bed_arts['options'], ['English', 'Literature', 'Mathematics', 'Geography', 'History', 'Business', 'Kiswahili', 'Religion'])
        self.assertEqual(qualification_level('PhD in Fisheries'), 'DOCTORATE')
        self.assertEqual(qualification_level('Diploma in Fisheries and Aquaculture'), 'DIPLOMA')

    def test_dry_run_reports_without_database_access(self):
        output = StringIO()
        call_command('seed_erp_data', students=2500, lecturers=200, seed=42, dry_run=True, stdout=output)
        self.assertIn('8 schools, 41 departments, 217 programmes', output.getvalue())
        self.assertIn('no database records were changed', output.getvalue())


class SyntheticDatasetCommandTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_erp_data', students=1, lecturers=1, seed=7, verbosity=0)

    def test_programmes_and_units_are_synthetic_and_law_mappings_remain_pending(self):
        self.assertEqual(Course.objects.filter(is_synthetic=True).count(), 217)
        self.assertGreater(Unit.objects.filter(is_synthetic=True).count(), 1000)
        self.assertEqual(Lecturer.objects.filter(is_synthetic=True).count(), 1)
        law = Course.objects.filter(is_synthetic=True, school__name='SCHOOL OF LAW')
        self.assertEqual(law.count(), 10)
        self.assertTrue(all(course.department_id is None and course.department_mapping_status == 'PENDING_VERIFICATION' for course in law))
        bed_arts = Course.objects.get(name='BEd (Arts)', is_synthetic=True)
        self.assertIn('Kiswahili', bed_arts.programme_options)

    def test_repeat_seed_with_same_configuration_creates_no_duplicates(self):
        before = (Course.objects.filter(is_synthetic=True).count(), Unit.objects.filter(is_synthetic=True).count(),
                  Student.objects.filter(is_synthetic=True).count(), UnitRegistration.objects.filter(is_synthetic=True).count(),
                  StudentMark.objects.filter(is_synthetic=True).count())
        call_command('seed_erp_data', students=1, lecturers=1, seed=7, verbosity=0)
        after = (Course.objects.filter(is_synthetic=True).count(), Unit.objects.filter(is_synthetic=True).count(),
                 Student.objects.filter(is_synthetic=True).count(), UnitRegistration.objects.filter(is_synthetic=True).count(),
                 StudentMark.objects.filter(is_synthetic=True).count())
        self.assertEqual(after, before)

    def test_reset_refuses_to_remove_synthetic_parents_used_by_unmarked_records(self):
        course = Course.objects.filter(is_synthetic=True).first()
        user = User.objects.create_user(username='manual_student', email='manual@example.test', password='not-a-real-secret')
        Student.objects.create(
            user=user, registration_number='MANUAL-001', course=course,
            department=course.department, school=course.school,
        )
        with self.assertRaises(CommandError):
            call_command('seed_erp_data', students=0, lecturers=0, seed=7,
                         reset_synthetic=True, confirm_reset_synthetic=True, verbosity=0)
        self.assertTrue(Course.objects.filter(pk=course.pk, is_synthetic=True).exists())
        self.assertTrue(Student.objects.filter(registration_number='MANUAL-001', is_synthetic=False).exists())

    def test_validation_command_reports_catalogue_and_relationships(self):
        output = StringIO()
        call_command('validate_erp_data', stdout=output)
        self.assertIn('217', output.getvalue())
        self.assertIn('Department mapping pending', output.getvalue())
        self.assertIn('ERP dataset validation passed', output.getvalue())
