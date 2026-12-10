from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import Client, TestCase, override_settings
from rest_framework.test import APIClient

from academics.models import AcademicTerm, Course, Department, LecturerUnitAssignment, School, Unit, UnitRegistration
from authentication.models import Role, UserRole

User = get_user_model()


class DemoAccountCommandTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(code="DEMO-S", name="Demo School", is_synthetic=True)
        self.department = Department.objects.create(code="DEMO-D", name="Demo Department", school=self.school, is_synthetic=True)
        self.course = Course.objects.create(code="DEMO-C", name="Demo Programme", school=self.school,
                                            department=self.department, is_synthetic=True)
        AcademicTerm.objects.create(academic_year="2026/2027", semester=1, is_synthetic=True)
        for idx in range(1, 4):
            Unit.objects.create(code=f"D{idx}", name=f"Demo Unit {idx}", course=self.course,
                                semester=1, year_of_study=1, is_synthetic=True)

    @override_settings(DEBUG=True)
    def test_command_creates_repeatable_roles_and_shared_multirole_lecturer_accounts(self):
        call_command("create_demo_users", password="DemoPassword!2026", verbosity=0)
        call_command("create_demo_users", password="DemoPassword!2026", verbosity=0)
        self.assertEqual(User.objects.filter(email__endswith="@examinationengine.test", is_synthetic=True).count(), 18)
        self.assertEqual(UserRole.objects.filter(is_synthetic=True).count(), 22)
        cod = User.objects.get(username="lecturer.demo01")
        self.assertTrue(cod.check_password("DemoPassword!2026"))
        self.assertTrue(cod.is_lecturer)
        self.assertTrue(cod.is_cod)
        self.assertFalse(cod.is_dean)
        admin = User.objects.get(username="admin.demo")
        self.assertFalse(admin.is_cod)
        self.assertFalse(admin.is_dean)
        self.assertFalse(admin.is_exam_officer)
        self.assertEqual(LecturerUnitAssignment.objects.filter(is_synthetic=True).count(), 15)
        students = User.objects.filter(username__startswith="student.demo")
        self.assertEqual(students.count(), 10)
        self.assertEqual(UnitRegistration.objects.filter(student__user__in=students).count(), 19)

    @override_settings(DEBUG=False)
    def test_command_is_disabled_when_debug_is_false(self):
        with self.assertRaises(CommandError):
            call_command("create_demo_users", password="DemoPassword!2026", verbosity=0)


class DemoControlCentreAccessTests(TestCase):
    @override_settings(DEBUG=True)
    def test_control_centre_requires_staff_admin_and_development(self):
        user = User.objects.create_user(username="ordinary", email="ordinary@example.test", password="test-password")
        client = Client()
        client.force_login(user)
        self.assertEqual(client.get("/admin/demo/").status_code, 403)

        admin = User.objects.create_user(username="demo-admin", email="admin@example.test", password="test-password", is_staff=True)
        role = Role.objects.create(name="ADMIN")
        UserRole.objects.create(user=admin, role=role, is_synthetic=True, source_system="SYNTHETIC_DEMO")
        client.force_login(admin)
        self.assertEqual(client.get("/admin/demo/").status_code, 200)


class AcademicApiScopeTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(code="API-S", name="API School", is_synthetic=True)
        self.department = Department.objects.create(code="API-D", name="API Department", school=self.school, is_synthetic=True)
        self.course = Course.objects.create(code="API-C", name="API Programme", school=self.school,
                                            department=self.department, is_synthetic=True)
        AcademicTerm.objects.create(academic_year="2026/2027", semester=1, is_synthetic=True)
        Unit.objects.create(code="API-U", name="API Unit", course=self.course, semester=1,
                            year_of_study=1, is_synthetic=True)

    @override_settings(DEBUG=True)
    def test_student_api_only_lists_own_student_and_cannot_write_academic_source(self):
        call_command("create_demo_users", password="DemoPassword!2026", verbosity=0)
        own = User.objects.get(username="student.demo01").student_profile
        other = User.objects.get(username="student.demo02").student_profile
        client = APIClient()
        client.force_login(own.user)

        response = client.get("/api/academics/students/")
        self.assertEqual(response.status_code, 200)
        rows = response.data.get("results", response.data) if hasattr(response.data, "get") else response.data
        self.assertEqual([row["id"] for row in rows], [own.id])
        self.assertEqual(client.get(f"/api/academics/students/{other.id}/").status_code, 404)
        self.assertEqual(client.patch(f"/api/academics/students/{own.id}/", {"status": "SUSPENDED"}).status_code, 403)

    @override_settings(DEBUG=False)
    def test_control_centre_is_disabled_outside_development(self):
        admin = User.objects.create_user(username="demo-admin", email="admin@example.test", password="test-password", is_staff=True)
        role = Role.objects.create(name="ADMIN")
        UserRole.objects.create(user=admin, role=role)
        client = Client()
        client.force_login(admin)
        self.assertEqual(client.get("/admin/demo/").status_code, 403)
