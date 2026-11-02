from django.test import TestCase

from academics.erp_integration import ERPHierarchySyncService
from academics.models import Course, Department, Lecturer, School, Student, Unit
from authentication.models import Role


class ERPHierarchySyncServiceTests(TestCase):
    def test_syncs_university_hierarchy_without_missing_records(self):
        payload = {
            "university": {
                "name": "Kisii University",
                "schools": [
                    {
                        "erp_school_id": "SCH-001",
                        "code": "SIST",
                        "name": "School of Information Science and Technology",
                        "deans": [{
                            "username": "dean_sist",
                            "email": "dean.sist@kisiiuniversity.ac.ke",
                            "first_name": "Mary",
                            "last_name": "Njeri",
                            "role": "DEAN",
                        }],
                        "departments": [
                            {
                                "erp_department_id": "DEP-001",
                                "code": "CS",
                                "name": "Department of Computer Science",
                                "courses": [
                                    {
                                        "erp_course_id": "CRS-001",
                                        "code": "BSCCS",
                                        "name": "BSc Computer Science",
                                        "units": [
                                            {"erp_unit_id": "UNIT-001", "code": "CSC401", "name": "Software Architecture & Design"},
                                            {"erp_unit_id": "UNIT-002", "code": "CSC402", "name": "Database Administration"},
                                        ],
                                    }
                                ],
                                "lecturers": [
                                    {
                                        "erp_staff_id": "EMP-001",
                                        "username": "dr_turing",
                                        "email": "dr.turing@kisiiuniversity.ac.ke",
                                        "first_name": "Alan",
                                        "last_name": "Turing",
                                        "designation": "Senior Lecturer",
                                        "is_cod": True,
                                    }
                                ],
                                "students": [
                                    {
                                        "erp_student_id": "STD-001",
                                        "registration_number": "CS/2024/0001",
                                        "username": "std_0001",
                                        "email": "student.0001@kisiiuniversity.ac.ke",
                                        "first_name": "Jane",
                                        "last_name": "Mwangi",
                                        "course_code": "BSCCS",
                                        "units": [
                                            {"code": "CSC401", "academic_year": "2024/2025", "semester": 1},
                                            {"code": "CSC402", "academic_year": "2024/2025", "semester": 1},
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        }

        result = ERPHierarchySyncService().sync(payload)

        self.assertEqual(result["schools"], 1)
        self.assertEqual(result["departments"], 1)
        self.assertEqual(result["courses"], 1)
        self.assertEqual(result["units"], 2)
        self.assertEqual(result["lecturers"], 1)
        self.assertEqual(result["students"], 1)

        self.assertTrue(School.objects.filter(code="SIST").exists())
        self.assertTrue(Department.objects.filter(code="CS").exists())
        self.assertTrue(Course.objects.filter(code="BSCCS").exists())
        self.assertTrue(Unit.objects.filter(code="CSC401").exists())
        self.assertTrue(Lecturer.objects.filter(staff_number="EMP-001").exists())
        self.assertTrue(Student.objects.filter(registration_number="CS/2024/0001").exists())
        self.assertEqual(Unit.objects.filter(course__code="BSCCS").count(), 2)
        self.assertGreaterEqual(len(result.get("warnings", [])), 0)

        cod_role = Role.objects.get(name=Role.COD)
        dean_role = Role.objects.get(name=Role.DEAN)
        self.assertTrue(Lecturer.objects.filter(user__user_roles__role=cod_role).exists())
        self.assertTrue(Lecturer.objects.filter(user__user_roles__role=dean_role).exists())
