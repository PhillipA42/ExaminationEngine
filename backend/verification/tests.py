from django.test import TestCase
from django.contrib.auth import get_user_model

from academics.models import Course, School, Student

from verification.models import VerificationCheck
from verification.services import VerificationRunner


class VerificationRunnerTests(TestCase):
    def test_empty_system_is_reported_without_mutating_exam_data(self):
        report = VerificationRunner().run()
        self.assertGreater(report.total_checks, 0)
        self.assertEqual(report.checks.count(), report.total_checks)
        self.assertTrue(VerificationCheck.objects.filter(report=report, category='DATABASE', code='CONNECTIVITY', status='PASS').exists())
        self.assertTrue(VerificationCheck.objects.filter(report=report, status='SKIPPED').exists())

    def test_school_level_programme_students_with_no_department_are_valid(self):
        school = School.objects.create(code='LAW', name='School of Law')
        course = Course.objects.create(code='LAW-P', name='Law programme', school=school,
                                       department=None, department_mapping_status='PENDING_VERIFICATION')
        user = get_user_model().objects.create_user(
            username='law-student', email='law-student@example.test', password='test-password'
        )
        Student.objects.create(
            user=user, course=course, school=school, department=None,
            registration_number='LAW/001', year_of_study=1,
        )

        runner = VerificationRunner()
        runner._structure()
        hierarchy = next(row for row in runner.results if row['code'] == 'STUDENT_HIERARCHY')
        self.assertEqual(hierarchy['status'], 'PASS')
