from rest_framework import viewsets, permissions
from rest_framework.exceptions import PermissionDenied
from django.db.models import Q
from .models import School, Department, Course, Unit, Lecturer, Student, UnitRegistration
from .serializers import (
    SchoolSerializer, DepartmentSerializer, CourseSerializer,
    UnitSerializer, LecturerSerializer, StudentSerializer, UnitRegistrationSerializer
)

def _has_role(user, name):
    return user.is_authenticated and name in user.role_names


def _is_system_admin(user):
    return user.is_authenticated and (user.is_superuser or (user.is_staff and _has_role(user, "ADMIN")))


class AcademicRecordPermission(permissions.BasePermission):
    """Academic source rows are readable by authenticated roles and writable only by admins."""
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and
                    (request.method in permissions.SAFE_METHODS or _is_system_admin(request.user)))


class ScopedAcademicViewSet(viewsets.ModelViewSet):
    permission_classes = [AcademicRecordPermission]

    def admin_only(self):
        if not _is_system_admin(self.request.user):
            raise PermissionDenied("Only an authorized system administrator can change academic source records.")

    def perform_create(self, serializer):
        self.admin_only()
        serializer.save()

    def perform_update(self, serializer):
        self.admin_only()
        serializer.save()

    def perform_destroy(self, instance):
        self.admin_only()
        instance.delete()


class SchoolViewSet(ScopedAcademicViewSet):
    queryset = School.objects.all()
    serializer_class = SchoolSerializer

    def get_queryset(self):
        user = self.request.user
        if _is_system_admin(user) or _has_role(user, "EXAM_OFFICER"):
            return School.objects.all()
        if hasattr(user, "student_profile"):
            return School.objects.filter(pk=user.student_profile.school_id)
        lecturer = getattr(user, "lecturer_profile", None)
        if lecturer:
            school_id = lecturer.school_id or (lecturer.department.school_id if lecturer.department_id else None)
            return School.objects.filter(pk=school_id) if school_id else School.objects.none()
        return School.objects.none()

class DepartmentViewSet(ScopedAcademicViewSet):
    queryset = Department.objects.all()
    serializer_class = DepartmentSerializer
    def get_queryset(self):
        user = self.request.user
        if _is_system_admin(user) or _has_role(user, "EXAM_OFFICER"):
            return Department.objects.all()
        if hasattr(user, "student_profile"):
            return Department.objects.filter(pk=user.student_profile.department_id) if user.student_profile.department_id else Department.objects.none()
        lecturer = getattr(user, "lecturer_profile", None)
        if lecturer:
            if _has_role(user, "DEAN"):
                school_id = lecturer.school_id or (lecturer.department.school_id if lecturer.department_id else None)
                return Department.objects.filter(school_id=school_id) if school_id else Department.objects.none()
            return Department.objects.filter(pk=lecturer.department_id) if lecturer.department_id else Department.objects.none()
        return Department.objects.none()

class CourseViewSet(ScopedAcademicViewSet):
    queryset = Course.objects.all()
    serializer_class = CourseSerializer
    def get_queryset(self):
        user = self.request.user
        if _is_system_admin(user) or _has_role(user, "EXAM_OFFICER"):
            return Course.objects.all()
        if hasattr(user, "student_profile"):
            return Course.objects.filter(pk=user.student_profile.course_id)
        lecturer = getattr(user, "lecturer_profile", None)
        if lecturer:
            if _has_role(user, "DEAN"):
                school_id = lecturer.school_id or (lecturer.department.school_id if lecturer.department_id else None)
                return Course.objects.filter(school_id=school_id) if school_id else Course.objects.none()
            if _has_role(user, "COD"):
                return Course.objects.filter(department_id=lecturer.department_id) if lecturer.department_id else Course.objects.none()
            unit_ids = lecturer.unit_assignments.values_list("unit_id", flat=True)
            return Course.objects.filter(units__in=unit_ids).distinct()
        return Course.objects.none()

class UnitViewSet(ScopedAcademicViewSet):
    queryset = Unit.objects.all()
    serializer_class = UnitSerializer
    def get_queryset(self):
        user = self.request.user
        if _is_system_admin(user) or _has_role(user, "EXAM_OFFICER"):
            return Unit.objects.all()
        if hasattr(user, "student_profile"):
            return Unit.objects.filter(course_id=user.student_profile.course_id)
        lecturer = getattr(user, "lecturer_profile", None)
        if lecturer:
            if _has_role(user, "DEAN"):
                school_id = lecturer.school_id or (lecturer.department.school_id if lecturer.department_id else None)
                return Unit.objects.filter(course__school_id=school_id) if school_id else Unit.objects.none()
            if _has_role(user, "COD"):
                return Unit.objects.filter(course__department_id=lecturer.department_id) if lecturer.department_id else Unit.objects.none()
            return Unit.objects.filter(Q(lecturer_assignments__lecturer=lecturer) | Q(examinations__invigilator_duties__lecturer=lecturer)).distinct()
        return Unit.objects.none()

class LecturerViewSet(ScopedAcademicViewSet):
    queryset = Lecturer.objects.all()
    serializer_class = LecturerSerializer
    def get_queryset(self):
        user = self.request.user
        if _is_system_admin(user) or _has_role(user, "EXAM_OFFICER"):
            return Lecturer.objects.all()
        lecturer = getattr(user, "lecturer_profile", None)
        if lecturer:
            if _has_role(user, "DEAN"):
                school_id = lecturer.school_id or (lecturer.department.school_id if lecturer.department_id else None)
                return Lecturer.objects.filter(school_id=school_id) if school_id else Lecturer.objects.none()
            if _has_role(user, "COD"):
                return Lecturer.objects.filter(department_id=lecturer.department_id) if lecturer.department_id else Lecturer.objects.none()
            return Lecturer.objects.filter(pk=lecturer.pk)
        return Lecturer.objects.none()

class StudentViewSet(ScopedAcademicViewSet):
    queryset = Student.objects.all()
    serializer_class = StudentSerializer
    def get_queryset(self):
        user = self.request.user
        if _is_system_admin(user) or _has_role(user, "EXAM_OFFICER"):
            return Student.objects.all()
        if hasattr(user, "student_profile"):
            return Student.objects.filter(pk=user.student_profile.pk)
        lecturer = getattr(user, "lecturer_profile", None)
        if lecturer:
            if _has_role(user, "DEAN"):
                school_id = lecturer.school_id or (lecturer.department.school_id if lecturer.department_id else None)
                return Student.objects.filter(school_id=school_id) if school_id else Student.objects.none()
            if _has_role(user, "COD"):
                return Student.objects.filter(department_id=lecturer.department_id) if lecturer.department_id else Student.objects.none()
            assigned_units = lecturer.unit_assignments.values_list("unit_id", flat=True)
            return Student.objects.filter(unit_registrations__unit_id__in=assigned_units).distinct()
        return Student.objects.none()

class UnitRegistrationViewSet(ScopedAcademicViewSet):
    queryset = UnitRegistration.objects.all()
    serializer_class = UnitRegistrationSerializer

    def get_queryset(self):
        """
        Optionally restricts unit registrations by filtering against 
        a `student_id` query parameter in the URL.
        """
        user = self.request.user
        if _is_system_admin(user) or _has_role(user, "EXAM_OFFICER"):
            queryset = UnitRegistration.objects.all()
        elif hasattr(user, "student_profile"):
            queryset = UnitRegistration.objects.filter(student_id=user.student_profile.pk)
        else:
            lecturer = getattr(user, "lecturer_profile", None)
            if not lecturer:
                return UnitRegistration.objects.none()
            if _has_role(user, "DEAN"):
                school_id = lecturer.school_id or (lecturer.department.school_id if lecturer.department_id else None)
                queryset = UnitRegistration.objects.filter(student__school_id=school_id) if school_id else UnitRegistration.objects.none()
            elif _has_role(user, "COD"):
                queryset = UnitRegistration.objects.filter(student__department_id=lecturer.department_id) if lecturer.department_id else UnitRegistration.objects.none()
            else:
                assigned = lecturer.unit_assignments.values_list("unit_id", flat=True)
                queryset = UnitRegistration.objects.filter(unit_id__in=assigned)
        student_id = self.request.query_params.get("student_id")
        if student_id is not None:
            queryset = queryset.filter(student_id=student_id)
        return queryset
