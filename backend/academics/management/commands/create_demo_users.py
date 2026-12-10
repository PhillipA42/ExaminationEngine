"""Create a repeatable, development-only set of cross-portal demonstration users."""
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academics.models import (
    AcademicTerm, Course, Lecturer, LecturerUnitAssignment, Student,
    Unit, UnitRegistration,
)
from authentication.models import Role, UserRole

User = get_user_model()
SOURCE = "SYNTHETIC_DEMO"


class Command(BaseCommand):
    help = "Create repeatable demo logins linked to synthetic academic records (DEBUG only)."

    def add_arguments(self, parser):
        parser.add_argument("--password", default=os.getenv("DEMO_ACCOUNT_PASSWORD", "DemoOnly!2026"))

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo accounts are disabled unless Django DEBUG=True.")
        password = options["password"]
        if len(password) < 12:
            raise CommandError("The shared local demo password must be at least 12 characters.")
        if not Course.objects.filter(is_synthetic=True, department__isnull=False).exists() or not AcademicTerm.objects.filter(is_synthetic=True).exists() or not Unit.objects.filter(is_synthetic=True).exists():
            self.stdout.write("No synthetic catalogue found; creating the academic catalogue first.")
            call_command("seed_erp_data", students=0, lecturers=0, verbosity=0)
        self._check_prerequisites()
        with transaction.atomic():
            self._create_accounts(password)
        self.stdout.write(self.style.SUCCESS("Development demonstration accounts are ready."))
        self.stdout.write("All accounts use the password supplied with --password (or DEMO_ACCOUNT_PASSWORD).")
        self.stdout.write("Student portal: /student/  Lecturer: /results/lecturer/  COD: /results/cod/")
        self.stdout.write("Dean: /results/dean/  Examination Officer: /officer/  Admin demo: /admin/demo/")

    def _check_prerequisites(self):
        course = Course.objects.filter(is_synthetic=True, department__isnull=False).order_by("id").first()
        term = AcademicTerm.objects.filter(is_synthetic=True).order_by("academic_year", "semester").last()
        if not course or not term:
            raise CommandError("Synthetic mapped programmes and academic terms are required; run seed_erp_data first.")
        if not course.units.filter(is_synthetic=True, year_of_study=1, semester=term.semester).exists():
            if not course.units.filter(is_synthetic=True).exists():
                raise CommandError("Synthetic units are missing; run seed_erp_data first.")

    def _user(self, username, first_name, last_name, password, *, staff=False):
        email = f"{username}@examinationengine.test"
        user = User.objects.filter(username=username).first()
        if user is None:
            collision = User.objects.filter(email=email).first()
            if collision:
                user = collision
            else:
                user = User(username=username, email=email)
        if user.pk and (not user.is_synthetic or user.source_system != SOURCE):
            raise CommandError(f"Refusing to change account not created by this demo command: {user.username!r}.")
        user.username, user.email = username, email
        user.first_name, user.last_name = first_name, last_name
        user.is_synthetic, user.source_system, user.sync_status = True, SOURCE, "LOCAL"
        user.erp_user_id = f"DEMO-USER-{username.upper().replace('.', '-') }"
        user.is_active = True
        user.is_staff = staff
        user.set_password(password)
        user.save()
        return user

    def _role(self, name):
        role, _ = Role.objects.get_or_create(name=name)
        return role

    def _assign_roles(self, user, *names):
        for name in names:
            role, _ = Role.objects.get_or_create(name=name)
            link = UserRole.objects.filter(user=user, role=role).first()
            if link and (not link.is_synthetic or link.source_system != SOURCE):
                raise CommandError(f"Refusing to change non-demo role assignment for {user.username!r}.")
            if link is None:
                UserRole.objects.create(user=user, role=role, is_synthetic=True, source_system=SOURCE, status="ACTIVE")

    def _create_accounts(self, password):
        term = AcademicTerm.objects.filter(is_synthetic=True).order_by("academic_year", "semester").last()
        course = Course.objects.filter(is_synthetic=True, department__isnull=False).order_by("id").first()
        school, department = course.school, course.department
        units = list(Unit.objects.filter(
            course=course, is_synthetic=True, semester=term.semester,
        ).order_by("year_of_study", "id")[:5])
        if not units:
            units = list(course.units.filter(is_synthetic=True).order_by("id")[:5])
        if not units:
            raise CommandError("The selected synthetic programme has no units.")

        for index in range(1, 11):
            username = f"student.demo{index:02d}"
            user = self._user(username, ["Amani", "Nia", "Brian", "Faith", "Jabari"][index % 5],
                              ["Moraa", "Otieno", "Wambui", "Omondi", "Kiptoo"][index % 5], password)
            self._assign_roles(user, "STUDENT")
            defaults = dict(
                user=user, course=course, department=department, school=school,
                registration_number=f"DEMO/2026/{index:04d}", year_of_study=1,
                admission_cohort="2026/2027", study_mode="FULL_TIME",
                current_academic_year=term.academic_year, current_semester=term.semester,
                status="ACTIVE", is_synthetic=True, source_system=SOURCE, sync_status="LOCAL",
                erp_student_id=f"DEMO-STUDENT-{index:04d}",
            )
            student, created = Student.objects.get_or_create(user=user, defaults=defaults)
            if not created:
                if not student.is_synthetic or student.source_system != SOURCE:
                    raise CommandError(f"Refusing to alter non-synthetic student {student.registration_number}.")
                for key, value in defaults.items():
                    if key != "user":
                        setattr(student, key, value)
                student.save()
            # Student 10 is intentionally unregistered for the ineligible scenario.
            if index != 10:
                for unit in units[:2]:
                    UnitRegistration.objects.update_or_create(
                        student=student, unit=unit, academic_year=term.academic_year,
                        semester=term.semester,
                        defaults={"academic_term": term, "registration_status": "REGISTERED",
                                  "is_synthetic": True, "source_system": SOURCE,
                                  "sync_status": "LOCAL",
                                  "erp_registration_id": f"DEMO-REG-{index:04d}-{unit.id}"},
                    )
            # Student 9 has a separately visible deferred unit attempt.
            if index == 9 and len(units) > 2:
                UnitRegistration.objects.update_or_create(
                    student=student, unit=units[2], academic_year=term.academic_year,
                    semester=term.semester,
                    defaults={"academic_term": term, "registration_status": "DEFERRED",
                              "is_synthetic": True, "source_system": SOURCE,
                              "sync_status": "LOCAL",
                              "erp_registration_id": f"DEMO-REG-{index:04d}-{units[2].id}"},
                )

        role_plan = [
            ("lecturer.demo01", "COD"), ("lecturer.demo02", "COD"),
            ("lecturer.demo03", "DEAN"), ("lecturer.demo04", "DEAN"),
            ("lecturer.demo05", "LECTURER"),
        ]
        for index, (username, management_role) in enumerate(role_plan, 1):
            user = self._user(username, ["Samson", "Linet", "Peter", "Rose", "Yusuf"][index - 1],
                              ["Kariuki", "Naliaka", "Were", "Nyambura", "Korir"][index - 1], password)
            self._assign_roles(user, "LECTURER", management_role)
            lecturer_defaults = dict(
                staff_number=f"DEMO-STAFF-{index:03d}", school=school, department=department,
                designation="Lecturer", status="ACTIVE", is_synthetic=True,
                source_system=SOURCE, sync_status="LOCAL", erp_staff_id=f"DEMO-LECTURER-{index:03d}",
            )
            lecturer, created = Lecturer.objects.get_or_create(user=user, defaults=lecturer_defaults)
            if not created:
                if not lecturer.is_synthetic or lecturer.source_system != SOURCE:
                    raise CommandError(f"Refusing to alter non-synthetic lecturer {lecturer.staff_number}.")
                for key, value in lecturer_defaults.items():
                    setattr(lecturer, key, value)
                lecturer.save()
            for unit in units[:3]:
                assignment, created = LecturerUnitAssignment.objects.get_or_create(
                    lecturer=lecturer, unit=unit, academic_term=term,
                    defaults={
                        "assignment_type": "LECTURING", "is_synthetic": True,
                        "source_system": SOURCE, "sync_status": "LOCAL",
                        "erp_assignment_id": f"DEMO-TA-{index:03d}-{unit.id}",
                    },
                )
                if not created and (not assignment.is_synthetic or assignment.source_system != SOURCE):
                    raise CommandError(f"Refusing to change non-demo teaching assignment for {lecturer.user.username!r}.")

        for index in range(1, 3):
            officer = self._user(f"officer.demo{index:02d}", "Exam", f"Officer {index}", password)
            self._assign_roles(officer, "EXAM_OFFICER")
        admin = self._user("admin.demo", "Demo", "Administrator", password, staff=True)
        self._assign_roles(admin, "ADMIN")
