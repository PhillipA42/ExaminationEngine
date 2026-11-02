import json
from collections import defaultdict

from django.contrib.auth import get_user_model
from django.db import transaction

from authentication.models import Role, UserRole
from academics.models import Course, Department, Lecturer, School, Student, Unit, UnitRegistration

User = get_user_model()


class ERPHierarchySyncService:
    """Synchronize the university/school/department hierarchy from ERP payloads."""

    def __init__(self, *, dry_run=False):
        self.dry_run = dry_run
        self.summary = {
            "schools": 0,
            "departments": 0,
            "courses": 0,
            "units": 0,
            "lecturers": 0,
            "students": 0,
            "unit_registrations": 0,
            "created": 0,
            "updated": 0,
            "warnings": [],
            "errors": [],
        }

    def sync(self, payload):
        if isinstance(payload, (str, bytes)):
            payload = json.loads(payload)

        if not payload:
            raise ValueError("ERP payload is empty.")

        school_payloads = self._extract_school_payloads(payload)
        if not school_payloads:
            raise ValueError("No school hierarchy found in ERP payload.")

        if self.dry_run:
            return self._preview_summary(school_payloads)

        with transaction.atomic():
            for school_record in school_payloads:
                self._sync_school(school_record)

        return self.summary

    def _preview_summary(self, school_payloads):
        summary = {
            "schools": len(school_payloads),
            "departments": 0,
            "courses": 0,
            "units": 0,
            "lecturers": 0,
            "students": 0,
            "unit_registrations": 0,
            "created": 0,
            "updated": 0,
            "warnings": [],
            "errors": [],
            "dry_run": True,
        }
        for school in school_payloads:
            summary["departments"] += len(school.get("departments") or [])
            for dept in school.get("departments") or []:
                summary["courses"] += len(dept.get("courses") or [])
                for course in dept.get("courses") or []:
                    summary["units"] += len(course.get("units") or [])
                summary["lecturers"] += len(dept.get("lecturers") or [])
                summary["students"] += len(dept.get("students") or []) + len(dept.get("student_records") or [])
        return summary

    def _extract_school_payloads(self, payload):
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            if isinstance(payload.get("schools"), list):
                return payload["schools"]
            if isinstance(payload.get("data"), dict) and isinstance(payload["data"].get("schools"), list):
                return payload["data"]["schools"]
            if isinstance(payload.get("university"), dict):
                university = payload["university"]
                if isinstance(university.get("schools"), list):
                    return university["schools"]
                if isinstance(university.get("departments"), list):
                    return [{"name": university.get("name"), "departments": university["departments"]}]
            if isinstance(payload.get("school"), list):
                return payload["school"]
        return []

    def _sync_school(self, school_data):
        school = self._upsert_school(school_data)
        self.summary["schools"] += 1

        departments = school_data.get("departments") or []
        for department_data in departments:
            department = self._upsert_department(school, department_data)
            self.summary["departments"] += 1

            course_payloads = department_data.get("courses") or []
            for course_data in course_payloads:
                course = self._upsert_course(department, course_data)
                self.summary["courses"] += 1

                for unit_data in course_data.get("units") or []:
                    self._upsert_unit(course, unit_data)
                    self.summary["units"] += 1

            for lecturer_data in department_data.get("lecturers") or []:
                self._sync_lecturer(department, lecturer_data)
                self.summary["lecturers"] += 1

            for student_data in department_data.get("students") or []:
                self._sync_student(school, department, student_data)
                self.summary["students"] += 1

            for student_data in (department_data.get("student_records") or []):
                self._sync_student(school, department, student_data)
                self.summary["students"] += 1

        for dean_data in school_data.get("deans") or []:
            self._sync_dean(school, dean_data)

        for lecturer_data in school_data.get("lecturers") or []:
            self._sync_lecturer(school.departments.first(), lecturer_data)

    def _upsert_school(self, data):
        school_id = self._first_value(data, ["erp_school_id", "school_id", "id", "schoolId", "school_code", "erp_id"])
        code = self._first_value(data, ["code", "school_code", "short_code"]) or (school_id or data.get("name", "")).replace(" ", "_").upper()[:20]
        name = (data.get("name") or data.get("school_name") or code or "Untitled School").strip()
        if not code or not name:
            self.summary["warnings"].append(f"School entry missing code/name: {data}")

        defaults = {"name": name, "description": data.get("description") or data.get("school_description") or "", "status": data.get("status") or "ACTIVE"}
        if school_id:
            defaults["erp_school_id"] = str(school_id)

        school, created = School.objects.get_or_create(code=code, defaults=defaults)
        if not created:
            for field, value in defaults.items():
                if value not in (None, "") and getattr(school, field) != value:
                    setattr(school, field, value)
            school.save(update_fields=list(defaults.keys()))
        else:
            self.summary["created"] += 1

        if school_id and school.erp_school_id != str(school_id):
            school.erp_school_id = str(school_id)
            school.save(update_fields=["erp_school_id"])
        return school

    def _upsert_department(self, school, data):
        department_id = self._first_value(data, ["erp_department_id", "department_id", "id", "departmentId", "erp_id"])
        code = self._first_value(data, ["code", "department_code", "short_code"]) or (department_id or data.get("name", "")).replace(" ", "_").upper()[:20]
        name = (data.get("name") or data.get("department_name") or code or "Untitled Department").strip()
        if not code or not name:
            self.summary["warnings"].append(f"Department entry missing code/name for school {school.name}: {data}")

        defaults = {"school": school, "name": name, "description": data.get("description") or data.get("department_description") or "", "status": data.get("status") or "ACTIVE"}
        if department_id:
            defaults["erp_department_id"] = str(department_id)

        department, created = Department.objects.get_or_create(school=school, code=code, defaults=defaults)
        if not created:
            for field, value in defaults.items():
                if field == "school":
                    continue
                if value not in (None, "") and getattr(department, field) != value:
                    setattr(department, field, value)
            department.save(update_fields=[field for field in defaults if field != "school"])
        else:
            self.summary["created"] += 1

        if department_id and department.erp_department_id != str(department_id):
            department.erp_department_id = str(department_id)
            department.save(update_fields=["erp_department_id"])
        return department

    def _upsert_course(self, department, data):
        course_id = self._first_value(data, ["erp_course_id", "course_id", "id", "courseId", "erp_id"])
        code = self._first_value(data, ["code", "course_code", "short_code"]) or (course_id or data.get("name", "")).replace(" ", "_").upper()[:20]
        name = (data.get("name") or data.get("course_name") or code or "Untitled Course").strip()
        if not code or not name:
            self.summary["warnings"].append(f"Course entry missing code/name for department {department.name}: {data}")

        defaults = {"department": department, "name": name, "level": data.get("level") or "UNDERGRADUATE", "duration": int(data.get("duration") or 4), "status": data.get("status") or "ACTIVE"}
        if course_id:
            defaults["erp_course_id"] = str(course_id)

        course, created = Course.objects.get_or_create(department=department, code=code, defaults=defaults)
        if not created:
            for field, value in defaults.items():
                if field == "department":
                    continue
                if value not in (None, "") and getattr(course, field) != value:
                    setattr(course, field, value)
            course.save(update_fields=[field for field in defaults if field != "department"])
        else:
            self.summary["created"] += 1

        if course_id and course.erp_course_id != str(course_id):
            course.erp_course_id = str(course_id)
            course.save(update_fields=["erp_course_id"])
        return course

    def _upsert_unit(self, course, data):
        unit_id = self._first_value(data, ["erp_unit_id", "unit_id", "id", "unitId", "erp_id"])
        code = self._first_value(data, ["code", "unit_code", "short_code"]) or (unit_id or data.get("name", "")).replace(" ", "_").upper()[:20]
        name = (data.get("name") or data.get("unit_name") or code or "Untitled Unit").strip()
        if not code or not name:
            self.summary["warnings"].append(f"Unit entry missing code/name for course {course.name}: {data}")

        defaults = {
            "course": course,
            "name": name,
            "credit_hours": data.get("credit_hours") or 3.00,
            "year_of_study": int(data.get("year_of_study") or 1),
            "semester": int(data.get("semester") or 1),
            "status": data.get("status") or "ACTIVE",
        }
        if unit_id:
            defaults["erp_unit_id"] = str(unit_id)

        unit, created = Unit.objects.get_or_create(course=course, code=code, defaults=defaults)
        if not created:
            for field, value in defaults.items():
                if field == "course":
                    continue
                if value not in (None, "") and getattr(unit, field) != value:
                    setattr(unit, field, value)
            unit.save(update_fields=[field for field in defaults if field != "course"])
        else:
            self.summary["created"] += 1

        if unit_id and unit.erp_unit_id != str(unit_id):
            unit.erp_unit_id = str(unit_id)
            unit.save(update_fields=["erp_unit_id"])
        return unit

    def _sync_lecturer(self, department, lecturer_data):
        if not lecturer_data:
            return None
        department = department or self._resolve_department_from_payload(lecturer_data)
        full_name = self._first_value(lecturer_data, ["full_name", "name", "teacher_name"]) or self._first_value(lecturer_data, ["first_name", "last_name"])
        first_name = lecturer_data.get("first_name") or (full_name.split()[0] if full_name else "")
        last_name = lecturer_data.get("last_name") or (" ".join(full_name.split()[1:]) if full_name and " " in full_name else "")
        staff_number = self._first_value(lecturer_data, ["staff_number", "employee_number", "staffNo", "staff_no"]) or self._first_value(lecturer_data, ["id", "user_id", "erp_staff_id"])
        username = lecturer_data.get("username") or lecturer_data.get("user_name") or (staff_number or (first_name + last_name)).lower().replace(" ", "_")
        email = lecturer_data.get("email") or f"{username}@kisiiuniversity.ac.ke"
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": email,
                "first_name": first_name or username,
                "last_name": last_name or "Lecturer",
            },
        )
        if email and user.email != email:
            user.email = email
        if first_name and user.first_name != first_name:
            user.first_name = first_name
        if last_name and user.last_name != last_name:
            user.last_name = last_name
        user.save(update_fields=["email", "first_name", "last_name"])

        if not user.user_roles.filter(role__name=Role.LECTURER).exists():
            role = Role.objects.get_or_create(name=Role.LECTURER)[0]
            UserRole.objects.get_or_create(user=user, role=role)

        lecturer_obj, lecturer_created = Lecturer.objects.get_or_create(
            user=user,
            defaults={
                "staff_number": staff_number or user.username,
                "department": department,
                "designation": lecturer_data.get("designation") or lecturer_data.get("role") or "Lecturer",
                "status": lecturer_data.get("status") or "ACTIVE",
                "erp_staff_id": str(self._first_value(lecturer_data, ["erp_staff_id", "staff_id"]) or staff_number or user.username),
            },
        )
        if not lecturer_created:
            lecturer_obj.staff_number = staff_number or lecturer_obj.staff_number or user.username
            lecturer_obj.department = department or lecturer_obj.department
            lecturer_obj.designation = lecturer_data.get("designation") or lecturer_obj.designation or "Lecturer"
            lecturer_obj.status = lecturer_data.get("status") or lecturer_obj.status
            lecturer_obj.erp_staff_id = str(self._first_value(lecturer_data, ["erp_staff_id", "staff_id"]) or lecturer_obj.erp_staff_id or lecturer_obj.staff_number)
            lecturer_obj.save()

        if lecturer_data.get("is_dean") or lecturer_data.get("role") == "DEAN":
            dean_role, _ = Role.objects.get_or_create(name=Role.DEAN)
            UserRole.objects.get_or_create(user=user, role=dean_role)
        if lecturer_data.get("is_cod") or lecturer_data.get("role") == "COD":
            cod_role, _ = Role.objects.get_or_create(name=Role.COD)
            UserRole.objects.get_or_create(user=user, role=cod_role)

        if created:
            self.summary["created"] += 1
        return lecturer_obj

    def _sync_student(self, school, department, student_data):
        if not student_data:
            return None

        student_id = self._first_value(student_data, ["erp_student_id", "student_id", "id", "studentId", "erp_id"])
        reg_number = self._first_value(student_data, ["registration_number", "student_number", "reg_no", "regNo"]) or self._first_value(student_data, ["registrationNumber", "studentNumber"])
        if not reg_number:
            self.summary["warnings"].append(f"Student is missing a registration number: {student_data}")
            reg_number = f"STUDENT-{student_id or self._hash_payload(student_data)}"

        course_code = self._first_value(student_data, ["course_code", "course", "programme_code", "degree_code"])
        course = None
        if course_code:
            course = Course.objects.filter(department=department, code__iexact=str(course_code)).first()
        if course is None and department.courses.exists():
            course = department.courses.first()

        user = self._ensure_user(student_data, prefix="student")
        if not user.user_roles.filter(role__name=Role.STUDENT).exists():
            student_role, _ = Role.objects.get_or_create(name=Role.STUDENT)
            UserRole.objects.get_or_create(user=user, role=student_role)

        student, created = Student.objects.get_or_create(
            registration_number=reg_number,
            defaults={
                "user": user,
                "erp_student_id": str(student_id or reg_number),
                "course": course or department.courses.first(),
                "department": department,
                "school": school,
                "year_of_study": int(student_data.get("year_of_study") or 1),
                "status": student_data.get("status") or "ACTIVE",
            },
        )
        if not created:
            student.user = user
            student.course = course or student.course or department.courses.first()
            student.department = department
            student.school = school
            student.year_of_study = int(student_data.get("year_of_study") or student.year_of_study or 1)
            student.status = student_data.get("status") or student.status
            if student_id:
                student.erp_student_id = str(student_id)
            student.save()

        if student_id and student.erp_student_id != str(student_id):
            student.erp_student_id = str(student_id)
            student.save(update_fields=["erp_student_id"])

        if created:
            self.summary["created"] += 1

        for unit_data in student_data.get("units") or []:
            unit = self._resolve_unit(unit_data, department, course)
            if not unit:
                continue
            academic_year = unit_data.get("academic_year") or student_data.get("academic_year") or "2026/2027"
            semester = int(unit_data.get("semester") or student_data.get("semester") or 1)
            _, created_registration = UnitRegistration.objects.get_or_create(
                student=student,
                unit=unit,
                academic_year=academic_year,
                semester=semester,
                defaults={"registration_status": unit_data.get("registration_status") or "REGISTERED"},
            )
            if created_registration:
                self.summary["unit_registrations"] += 1
                self.summary["created"] += 1

        return student

    def _sync_dean(self, school, dean_data):
        if not dean_data:
            return None
        department = Department.objects.filter(school=school).first()
        return self._sync_lecturer(department, {**dean_data, "is_dean": True, "role": "DEAN"})

    def _ensure_user(self, record, prefix="student"):
        username = self._first_value(record, ["username", "user_name"]) or record.get("email") or record.get("student_number") or f"{prefix}_{self._hash_payload(record)}"
        email = record.get("email") or f"{username}@kisiiuniversity.ac.ke"
        first_name = record.get("first_name") or record.get("given_name") or (record.get("name", "").split()[0] if record.get("name") else "")
        last_name = record.get("last_name") or record.get("surname") or (" ".join(record.get("name", "").split()[1:]) if record.get("name") and " " in record.get("name") else "")
        user, created = User.objects.get_or_create(username=username, defaults={"email": email, "first_name": first_name or username, "last_name": last_name or "User"})
        if email and user.email != email:
            user.email = email
        if first_name and user.first_name != first_name:
            user.first_name = first_name
        if last_name and user.last_name != last_name:
            user.last_name = last_name
        user.save(update_fields=["email", "first_name", "last_name"])
        return user

    def _resolve_unit(self, unit_data, department, course=None):
        code = self._first_value(unit_data, ["code", "unit_code", "short_code"]) or unit_data.get("name")
        if not code:
            return None
        if course is not None:
            return course.units.filter(code__iexact=str(code)).first() or course.units.filter(name__iexact=str(unit_data.get("name") or code)).first()
        return department.courses.filter(units__code__iexact=str(code)).first() if department.courses.exists() else None

    def _resolve_department_from_payload(self, record):
        return Department.objects.filter(name__iexact=str(record.get("department_name") or record.get("department") or "")).first() or Department.objects.filter(code__iexact=str(record.get("department_code") or "")).first()

    @staticmethod
    def _first_value(record, keys):
        for key in keys:
            value = record.get(key)
            if value not in (None, ""):
                return value
        return None

    @staticmethod
    def _hash_payload(record):
        return str(abs(hash(json.dumps(record, sort_keys=True, default=str))))
