from django.db import models
from django.conf import settings
from academics.models import Unit, Student
from locations.models import Room

class ExaminationPeriod(models.Model):
    name = models.CharField(max_length=255) # e.g., "2026/2027 Semester 1 Main Exams"
    academic_year = models.CharField(max_length=20) # e.g., "2026/2027"
    semester = models.IntegerField(default=1)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=20, default='DRAFT') # DRAFT, GENERATING, PUBLISHED, ARCHIVED
    source_system = models.CharField(max_length=50, default='MANUAL')
    is_synthetic = models.BooleanField(default=False, db_index=True)
    erp_period_id = models.CharField(max_length=80, unique=True, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_exam_periods')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(start_date__lte=models.F('end_date')),
                name='exam_period_dates_ordered',
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.academic_year})"

    @property
    def is_published(self):
        return self.status == 'PUBLISHED'

    @property
    def total_examinations_count(self):
        return self.examinations.count()

    @property
    def scheduled_examinations_count(self):
        return self.examinations.filter(status='SCHEDULED').count()


class ExamTimeSlot(models.Model):
    """
    Configurable daily time slot within an examination period (e.g. Morning, Afternoon).
    Used by the Constraint Timetable Engine and manual scheduling.
    """
    period = models.ForeignKey(ExaminationPeriod, on_delete=models.CASCADE, related_name='time_slots')
    name = models.CharField(max_length=100, default='Morning Session')
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['start_time']
        unique_together = ('period', 'start_time', 'end_time')
        constraints = [
            models.CheckConstraint(
                condition=models.Q(start_time__lt=models.F('end_time')),
                name='exam_time_slot_times_ordered',
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.start_time.strftime('%H:%M')} - {self.end_time.strftime('%H:%M')})"


class Examination(models.Model):
    period = models.ForeignKey(ExaminationPeriod, on_delete=models.CASCADE, related_name='examinations')
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE, related_name='examinations')
    examination_type = models.CharField(max_length=50, default='FINAL') # FINAL, CAT, SPECIAL
    duration_minutes = models.IntegerField(default=180) # 3 hours default
    required_room_type = models.CharField(max_length=50, blank=True, default='')
    status = models.CharField(max_length=20, default='PENDING') # PENDING, SCHEDULED, COMPLETED
    source_system = models.CharField(max_length=50, default='MANUAL')
    is_synthetic = models.BooleanField(default=False, db_index=True)
    erp_examination_id = models.CharField(max_length=80, unique=True, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('period', 'unit', 'examination_type')
        constraints = [
            models.CheckConstraint(
                condition=models.Q(duration_minutes__gt=0),
                name='examination_duration_positive',
            ),
        ]

    def __str__(self):
        return f"{self.unit.code} - {self.examination_type} Exam"

    @property
    def registered_students_count(self):
        from academics.models import UnitRegistration
        return UnitRegistration.objects.filter(
            unit=self.unit,
            academic_year=self.period.academic_year,
            semester=self.period.semester,
            registration_status='REGISTERED'
        ).count()

    @property
    def allocated_students_count(self):
        return self.student_allocations.count()


class ExamSchedule(models.Model):
    examination = models.OneToOneField(Examination, on_delete=models.CASCADE, related_name='schedule')
    exam_date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    status = models.CharField(max_length=20, default='SCHEDULED') # SCHEDULED, PUBLISHED, RESCHEDULED
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='published_schedules')

    class Meta:
        indexes = [
            models.Index(fields=['exam_date', 'start_time', 'end_time']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(start_time__lt=models.F('end_time')),
                name='exam_schedule_times_ordered',
            ),
        ]

    def __str__(self):
        return f"{self.examination.unit.code} on {self.exam_date} at {self.start_time}"


class ExamRoomAllocation(models.Model):
    examination = models.ForeignKey(Examination, on_delete=models.CASCADE, related_name='room_allocations')
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='allocated_exams')
    allocated_capacity = models.IntegerField()
    status = models.CharField(max_length=20, default='ALLOCATED')

    class Meta:
        unique_together = ('examination', 'room')
        constraints = [
            models.CheckConstraint(
                condition=models.Q(allocated_capacity__gte=0),
                name='exam_room_capacity_nonnegative',
            ),
        ]

    def __str__(self):
        return f"{self.examination.unit.code} -> {self.room.name} (Cap: {self.allocated_capacity})"


class StudentExamAllocation(models.Model):
    examination = models.ForeignKey(Examination, on_delete=models.CASCADE, related_name='student_allocations')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='exam_allocations')
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='student_exam_seats')
    seat_number = models.CharField(max_length=50, null=True, blank=True, default='Pending On-Site') # V1 hides specific seat numbers
    status = models.CharField(max_length=20, default='ALLOCATED')

    class Meta:
        unique_together = ('examination', 'student')

    def __str__(self):
        return f"{self.student.registration_number} -> {self.examination.unit.code} ({self.room.name})"


class TimetableGenerationJob(models.Model):
    class Status(models.TextChoices):
        QUEUED = 'QUEUED', 'Queued'
        RUNNING = 'RUNNING', 'Running'
        COMPLETED = 'COMPLETED', 'Completed'
        FAILED = 'FAILED', 'Failed'

    period = models.ForeignKey(
        ExaminationPeriod,
        on_delete=models.CASCADE,
        related_name='generation_jobs',
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='timetable_generation_jobs',
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    result = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['period', 'status']),
        ]

    def __str__(self):
        return f"{self.period.name} generation job #{self.id} ({self.status})"


class TimetableVersion(models.Model):
    class EventType(models.TextChoices):
        GENERATED = 'GENERATED', 'Generated draft'
        ADJUSTED = 'ADJUSTED', 'Manual adjustment'
        VALIDATED = 'VALIDATED', 'Validation'
        PUBLISHED = 'PUBLISHED', 'Published'

    period = models.ForeignKey(
        ExaminationPeriod,
        on_delete=models.CASCADE,
        related_name='timetable_versions',
    )
    version_number = models.PositiveIntegerField()
    event_type = models.CharField(max_length=20, choices=EventType.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='timetable_version_events',
    )
    reason = models.TextField(blank=True)
    solver_status = models.CharField(max_length=20, blank=True)
    configuration = models.JSONField(default=dict, blank=True)
    validation_result = models.JSONField(default=dict, blank=True)
    schedule_snapshot = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-version_number']
        constraints = [
            models.UniqueConstraint(
                fields=['period', 'version_number'],
                name='unique_timetable_period_version',
            ),
        ]
        indexes = [
            models.Index(fields=['period', 'created_at']),
        ]

    def __str__(self):
        return f"{self.period.name} v{self.version_number} ({self.event_type})"
