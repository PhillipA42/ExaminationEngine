from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework.views import APIView

from .models import (
    ExaminationPeriod, Examination, ExamSchedule,
    ExamRoomAllocation, StudentExamAllocation, ExamTimeSlot, TimetableGenerationJob
)
from .serializers import (
    ExaminationPeriodSerializer, ExaminationSerializer, ExamScheduleSerializer,
    ExamRoomAllocationSerializer, StudentExamAllocationSerializer, ExamTimeSlotSerializer
)
from .services import ExamConstraintChecker
from .jobs import enqueue_generation
from .versioning import record_timetable_version


class IsExamOfficerOrAdmin(permissions.BasePermission):
    """
    Only active Examination Officer assignments can make academic timetable decisions.
    """
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        user_roles = set(request.user.user_roles.filter(status='ACTIVE').values_list('role__name', flat=True)) if hasattr(request.user, 'user_roles') else set()
        return 'EXAM_OFFICER' in user_roles


class ExaminationPeriodViewSet(viewsets.ModelViewSet):
    queryset = ExaminationPeriod.objects.all().order_by('-created_at')
    serializer_class = ExaminationPeriodSerializer

    def get_permissions(self):
        return [IsExamOfficerOrAdmin()]

    def update(self, request, *args, **kwargs):
        if self.get_object().status == 'PUBLISHED':
            return Response(
                {'error': 'Published examination periods can only be changed through an authorized change workflow.'},
                status=status.HTTP_409_CONFLICT,
            )
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        if self.get_object().status == 'PUBLISHED':
            return Response(
                {'error': 'Published examination periods cannot be deleted.'},
                status=status.HTTP_409_CONFLICT,
            )
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=['post'], url_path='generate-timetable')
    def generate_timetable(self, request, pk=None):
        period = self.get_object()
        try:
            job, created = enqueue_generation(period, request.user)
        except DjangoValidationError as error:
            return Response(
                {"error": error.messages},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            {
                "job_id": job.id,
                "status": job.status,
                "created": created,
                "status_url": request.build_absolute_uri(
                    reverse('timetable_generation_job_status', kwargs={'job_id': job.id})
                ),
            },
            status=status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK,
        )

    @action(detail=True, methods=['post'], url_path='validate-timetable')
    def validate_timetable(self, request, pk=None):
        """
        Non-destructive constraint audit: Checks all student clashes, room clashes,
        and capacity limits across the entire period.
        """
        period = self.get_object()
        report = ExamConstraintChecker.validate_period_entire_timetable(period)
        record_timetable_version(
            period=period,
            event_type='VALIDATED',
            actor=request.user,
            validation_result=report.to_dict(),
        )
        return Response(report.to_dict(), status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='versions')
    def versions(self, request, pk=None):
        period = self.get_object()
        versions = period.timetable_versions.select_related('actor')[:50]
        return Response([
            {
                'version_number': version.version_number,
                'event_type': version.event_type,
                'actor': version.actor.get_username() if version.actor else None,
                'reason': version.reason,
                'solver_status': version.solver_status,
                'configuration': version.configuration,
                'validation_result': version.validation_result,
                'schedule_snapshot': version.schedule_snapshot,
                'created_at': version.created_at,
            }
            for version in versions
        ])

    @action(detail=True, methods=['post'], url_path='publish-timetable')
    def publish_timetable(self, request, pk=None):
        """
        Publication Endpoint: Validates that 0 hard constraints are violated before publishing.
        """
        period = self.get_object()
        success, report = ExamConstraintChecker.publish_timetable(period, request.user)

        if success:
            return Response({
                "message": f"Timetable for {period.name} has been verified and officially published.",
                "report": report.to_dict()
            }, status=status.HTTP_200_OK)
        else:
            return Response({
                "error": "Cannot publish timetable: Hard constraint conflicts detected.",
                "report": report.to_dict()
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['get'], url_path='master-timetable')
    def master_timetable(self, request, pk=None):
        """
        Returns full structured master timetable for the period.
        Supports filtering by school_id, department_id, date, room_id.
        """
        period = self.get_object()
        schedules = ExamSchedule.objects.filter(examination__period=period).select_related(
            'examination__unit__course__department__school',
            'examination__period'
        ).prefetch_related('examination__room_allocations__room')

        # Filters
        date_param = request.query_params.get('date')
        if date_param:
            schedules = schedules.filter(exam_date=date_param)

        dept_id = request.query_params.get('department_id')
        if dept_id:
            schedules = schedules.filter(examination__unit__course__department_id=dept_id)

        school_id = request.query_params.get('school_id')
        if school_id:
            schedules = schedules.filter(examination__unit__course__department__school_id=school_id)

        items = []
        for s in schedules:
            exam = s.examination
            rooms = [
                {
                    'room_id': ra.room.id,
                    'room_name': ra.room.name,
                    'allocated_capacity': ra.allocated_capacity
                }
                for ra in exam.room_allocations.all()
            ]
            items.append({
                'examination_id': exam.id,
                'unit_code': exam.unit.code,
                'unit_name': exam.unit.name,
                'course': exam.unit.course.name,
                'department': exam.unit.course.department.name,
                'school': exam.unit.course.department.school.name,
                'exam_date': str(s.exam_date),
                'start_time': str(s.start_time),
                'end_time': str(s.end_time),
                'status': s.status,
                'rooms': rooms,
                'total_allocated_students': exam.allocated_students_count,
                'total_registered_students': exam.registered_students_count
            })

        return Response({
            'period_id': period.id,
            'period_name': period.name,
            'academic_year': period.academic_year,
            'semester': period.semester,
            'is_published': period.is_published,
            'schedules': items
        })

    @action(detail=True, methods=['get', 'post'], url_path='time-slots')
    def time_slots(self, request, pk=None):
        period = self.get_object()
        if request.method == 'GET':
            slots = period.time_slots.all()
            serializer = ExamTimeSlotSerializer(slots, many=True)
            return Response(serializer.data)
        elif request.method == 'POST':
            if period.status == 'PUBLISHED':
                return Response(
                    {'error': 'Time slots cannot be changed in a published period.'},
                    status=status.HTTP_409_CONFLICT,
                )
            serializer = ExamTimeSlotSerializer(data=request.data)
            if serializer.is_valid():
                serializer.save(period=period)
                return Response(serializer.data, status=status.HTTP_201_CREATED)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class ExaminationViewSet(viewsets.ModelViewSet):
    queryset = Examination.objects.all().select_related('unit', 'period')
    serializer_class = ExaminationSerializer

    def get_permissions(self):
        return [IsExamOfficerOrAdmin()]

    def perform_destroy(self, instance):
        if instance.period.status == 'PUBLISHED':
            from rest_framework.exceptions import ValidationError

            raise ValidationError("Examinations cannot be deleted from a published period.")
        instance.delete()

    @action(detail=True, methods=['get'], url_path='registered-students')
    def registered_students(self, request, pk=None):
        examination = self.get_object()
        from academics.models import UnitRegistration
        regs = UnitRegistration.objects.filter(
            unit=examination.unit,
            academic_year=examination.period.academic_year,
            semester=examination.period.semester,
            registration_status='REGISTERED'
        ).select_related('student__user')

        students_data = [
            {
                'student_id': r.student.id,
                'registration_number': r.student.registration_number,
                'full_name': r.student.user.get_full_name() or r.student.user.username,
                'email': r.student.user.email
            }
            for r in regs
        ]
        return Response({
            'examination_id': examination.id,
            'unit_code': examination.unit.code,
            'registered_count': len(students_data),
            'students': students_data
        })


class ExamScheduleViewSet(viewsets.ModelViewSet):
    queryset = ExamSchedule.objects.all().select_related('examination__unit', 'examination__period')
    serializer_class = ExamScheduleSerializer

    permission_classes = [IsExamOfficerOrAdmin]

    @transaction.atomic
    def perform_create(self, serializer):
        schedule = serializer.save()
        self._record_draft_change(
            schedule.examination.period,
            {
                'operation': 'SCHEDULE_CREATED',
                'examination_id': schedule.examination_id,
            },
        )

    @transaction.atomic
    def perform_update(self, serializer):
        schedule = serializer.save()
        self._record_draft_change(
            schedule.examination.period,
            {
                'operation': 'SCHEDULE_UPDATED',
                'examination_id': schedule.examination_id,
            },
        )

    @transaction.atomic
    def perform_destroy(self, instance):
        if instance.examination.period.status == 'PUBLISHED':
            from rest_framework.exceptions import ValidationError

            raise ValidationError("Published examination schedules cannot be deleted.")
        period = instance.examination.period
        examination_id = instance.examination_id
        instance.delete()
        self._record_draft_change(
            period,
            {'operation': 'SCHEDULE_DELETED', 'examination_id': examination_id},
        )

    def _record_draft_change(self, period, configuration):
        report = ExamConstraintChecker.validate_period_entire_timetable(period)
        reason = self.request.data.get('reason')
        record_timetable_version(
            period=period,
            event_type='ADJUSTED',
            actor=self.request.user,
            reason=reason.strip() if isinstance(reason, str) and reason.strip()
            else 'Draft schedule changed through the authorized API.',
            configuration=configuration,
            validation_result=report.to_dict(),
        )


class ExamRoomAllocationViewSet(viewsets.ModelViewSet):
    queryset = ExamRoomAllocation.objects.all().select_related('examination', 'room')
    serializer_class = ExamRoomAllocationSerializer

    permission_classes = [IsExamOfficerOrAdmin]

    @transaction.atomic
    def perform_create(self, serializer):
        allocation = serializer.save()
        self._record_draft_change(
            allocation.examination.period,
            {
                'operation': 'ROOM_ALLOCATION_CREATED',
                'examination_id': allocation.examination_id,
                'room_id': allocation.room_id,
            },
        )

    @transaction.atomic
    def perform_update(self, serializer):
        allocation = serializer.save()
        self._record_draft_change(
            allocation.examination.period,
            {
                'operation': 'ROOM_ALLOCATION_UPDATED',
                'examination_id': allocation.examination_id,
                'room_id': allocation.room_id,
            },
        )

    @transaction.atomic
    def perform_destroy(self, instance):
        if instance.examination.period.status == 'PUBLISHED':
            from rest_framework.exceptions import ValidationError

            raise ValidationError("Published examination room allocations cannot be deleted.")
        period = instance.examination.period
        details = {
            'operation': 'ROOM_ALLOCATION_DELETED',
            'examination_id': instance.examination_id,
            'room_id': instance.room_id,
        }
        instance.delete()
        self._record_draft_change(period, details)

    def _record_draft_change(self, period, configuration):
        report = ExamConstraintChecker.validate_period_entire_timetable(period)
        reason = self.request.data.get('reason')
        record_timetable_version(
            period=period,
            event_type='ADJUSTED',
            actor=self.request.user,
            reason=reason.strip() if isinstance(reason, str) and reason.strip()
            else 'Draft room allocation changed through the authorized API.',
            configuration=configuration,
            validation_result=report.to_dict(),
        )


class StudentTimetableViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Personalized Student Timetable Endpoint:
    Filters schedule by logged-in student's registered units and allocations.
    """
    serializer_class = StudentExamAllocationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if hasattr(user, 'student_profile'):
            return StudentExamAllocation.objects.filter(
                student=user.student_profile,
                examination__period__status='PUBLISHED',
                examination__schedule__status='PUBLISHED',
            ).select_related(
                'examination__unit__course',
                'examination__period',
                'room__building',
                'examination__schedule'
            )
        return StudentExamAllocation.objects.none()


class TimetableGenerationJobStatusView(APIView):
    permission_classes = [IsExamOfficerOrAdmin]

    def get(self, request, job_id):
        job = get_object_or_404(
            TimetableGenerationJob.objects.select_related('period'),
            id=job_id,
        )
        return Response({
            'job_id': job.id,
            'period_id': job.period_id,
            'period_name': job.period.name,
            'status': job.status,
            'result': job.result,
            'error': job.error,
            'created_at': job.created_at,
            'started_at': job.started_at,
            'completed_at': job.completed_at,
        })