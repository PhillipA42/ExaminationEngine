from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    ExaminationPeriodViewSet, ExaminationViewSet, ExamScheduleViewSet,
    ExamRoomAllocationViewSet, StudentTimetableViewSet, TimetableGenerationJobStatusView
)

router = DefaultRouter()
router.register(r'periods', ExaminationPeriodViewSet)
router.register(r'examinations', ExaminationViewSet)
router.register(r'schedules', ExamScheduleViewSet)
router.register(r'room-allocations', ExamRoomAllocationViewSet)
router.register(r'my-timetable', StudentTimetableViewSet, basename='my-timetable')

urlpatterns = [
    path(
        'generation-jobs/<int:job_id>/',
        TimetableGenerationJobStatusView.as_view(),
        name='timetable_generation_job_status',
    ),
    path('', include(router.urls)),
]