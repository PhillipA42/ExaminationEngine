from django.db import models
from django.conf import settings

class ERPManagedModel(models.Model):
    """Shared provenance fields for ERP-sourced and local synthetic records."""
    SOURCE_CHOICES = [('SYNTHETIC_DEV', 'Synthetic development data'), ('ERP', 'ERP'), ('MANUAL', 'Manual')]
    SYNC_CHOICES = [('LOCAL', 'Local only'), ('PENDING', 'Pending sync'), ('SYNCED', 'Synced'), ('CONFLICT', 'Sync conflict')]

    source_system = models.CharField(max_length=50, default='MANUAL')
    is_synthetic = models.BooleanField(default=False, db_index=True)
    sync_status = models.CharField(max_length=20, choices=SYNC_CHOICES, default='LOCAL')
    source_updated_at = models.DateTimeField(null=True, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True


class School(ERPManagedModel):
    erp_school_id = models.CharField(max_length=50, unique=True, null=True, blank=True)
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, default='ACTIVE')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.code} - {self.name}"

class Department(ERPManagedModel):
    erp_department_id = models.CharField(max_length=50, unique=True, null=True, blank=True)
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name='departments')
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, default='ACTIVE')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.code} - {self.name}"

class Course(ERPManagedModel):
    erp_course_id = models.CharField(max_length=50, unique=True, null=True, blank=True)
    school = models.ForeignKey('School', on_delete=models.PROTECT, related_name='courses', null=True, blank=True)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name='courses', null=True, blank=True)
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=255)
    level = models.CharField(max_length=50, default='UNDERGRADUATE') # UNDERGRADUATE, POSTGRADUATE, DIPLOMA
    qualification_level = models.CharField(max_length=40, blank=True, default='')
    duration = models.PositiveSmallIntegerField(null=True, blank=True) # Synthetic estimate only when duration is unprovided.
    duration_is_synthetic = models.BooleanField(default=False)
    programme_options = models.JSONField(default=list, blank=True)
    catalogue_label = models.CharField(max_length=300, blank=True, default='')
    department_mapping_status = models.CharField(max_length=30, default='MAPPED')
    study_modes = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=20, default='ACTIVE')

    def __str__(self):
        return f"{self.code} - {self.name}"

class Unit(ERPManagedModel):
    erp_unit_id = models.CharField(max_length=50, unique=True, null=True, blank=True)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='units')
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=255)
    credit_hours = models.DecimalField(max_digits=4, decimal_places=2, default=3.00)
    year_of_study = models.IntegerField(default=1)
    semester = models.IntegerField(default=1)
    is_core = models.BooleanField(default=True)
    curriculum_note = models.CharField(max_length=255, blank=True, default='Synthetic development curriculum; verify against ERP.')
    status = models.CharField(max_length=20, default='ACTIVE')

    def __str__(self):
        return f"{self.code} - {self.name}"

class Lecturer(ERPManagedModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lecturer_profile')
    erp_staff_id = models.CharField(max_length=50, unique=True, null=True, blank=True)
    staff_number = models.CharField(max_length=50, unique=True)
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name='lecturers', null=True, blank=True)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name='lecturers', null=True, blank=True)
    designation = models.CharField(max_length=100, blank=True, null=True)
    status = models.CharField(max_length=20, default='ACTIVE')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.staff_number} - {self.user.get_full_name()}"

class Student(ERPManagedModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='student_profile')
    erp_student_id = models.CharField(max_length=50, unique=True, null=True, blank=True)
    registration_number = models.CharField(max_length=50, unique=True)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='students')
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name='students', null=True, blank=True)
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name='students')
    year_of_study = models.IntegerField(default=1)
    admission_cohort = models.CharField(max_length=20, blank=True, default='')
    study_mode = models.CharField(max_length=40, blank=True, default='')
    current_academic_year = models.CharField(max_length=20, blank=True, default='')
    current_semester = models.PositiveSmallIntegerField(null=True, blank=True)
    status = models.CharField(max_length=20, default='ACTIVE')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.registration_number} - {self.user.get_full_name()}"

class UnitRegistration(ERPManagedModel):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='unit_registrations')
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE, related_name='registered_students')
    academic_year = models.CharField(max_length=20) # e.g., "2026/2027"
    semester = models.IntegerField(default=1)
    academic_term = models.ForeignKey('AcademicTerm', on_delete=models.PROTECT, related_name='registrations', null=True, blank=True)
    erp_registration_id = models.CharField(max_length=80, unique=True, null=True, blank=True)
    registration_status = models.CharField(max_length=20, default='REGISTERED')
    registered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('student', 'unit', 'academic_year', 'semester')

    def __str__(self):
        return f"{self.student.registration_number} registered for {self.unit.code}"


class StudentMark(ERPManagedModel):
    """
    Uploaded assessment marks for a student in a specific examination.
    Cross-referenced by the Reconciliation Engine against attendance and registration.
    """
    STATUS_CHOICES = [
        ('DRAFT', 'Draft'),
        ('SUBMITTED', 'Submitted'),
        ('MODERATED', 'Moderated'),
        ('PUBLISHED', 'Published'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='marks')
    examination = models.ForeignKey('scheduling.Examination', on_delete=models.CASCADE, related_name='student_marks')
    coursework_mark = models.DecimalField(max_digits=5, decimal_places=2, default=0.00, help_text="Continuous Assessment Mark (out of 30/40)")
    exam_mark = models.DecimalField(max_digits=5, decimal_places=2, default=0.00, help_text="Final Written Exam Mark (out of 70/60)")
    total_mark = models.DecimalField(max_digits=5, decimal_places=2, default=0.00, help_text="Combined Total Score (out of 100)")
    grade = models.CharField(max_length=5, blank=True, null=True)
    submitted_by = models.ForeignKey(Lecturer, on_delete=models.SET_NULL, null=True, blank=True, related_name='submitted_marks')
    submission = models.ForeignKey('ResultSubmission', on_delete=models.SET_NULL, null=True, blank=True, related_name='student_marks')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='SUBMITTED')
    erp_result_id = models.CharField(max_length=80, unique=True, null=True, blank=True)
    grading_scheme = models.CharField(max_length=50, default='APPLICATION_DEFAULT')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('student', 'examination')

    def save(self, *args, **kwargs):
        self.total_mark = (self.coursework_mark or 0) + (self.exam_mark or 0)
        if not self.grade:
            if self.total_mark >= 70:
                self.grade = 'A'
            elif self.total_mark >= 60:
                self.grade = 'B'
            elif self.total_mark >= 50:
                self.grade = 'C'
            elif self.total_mark >= 40:
                self.grade = 'D'
            else:
                self.grade = 'E'
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student.registration_number} - {self.examination.unit.code}: {self.total_mark} ({self.grade})"


class AcademicTerm(ERPManagedModel):
    """A synthetic or ERP academic year/semester; dates are explicitly source-labelled."""
    academic_year = models.CharField(max_length=20)
    semester = models.PositiveSmallIntegerField()
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, default='ACTIVE')
    erp_term_id = models.CharField(max_length=80, unique=True, null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['academic_year', 'semester'], name='unique_academic_year_semester')]
        ordering = ['academic_year', 'semester']

    def __str__(self):
        return f"{self.academic_year} Semester {self.semester}"


class LecturerUnitAssignment(ERPManagedModel):
    """Teaching assignments connect existing lecturers to their relevant units."""
    lecturer = models.ForeignKey(Lecturer, on_delete=models.CASCADE, related_name='unit_assignments')
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE, related_name='lecturer_assignments')
    academic_term = models.ForeignKey(AcademicTerm, on_delete=models.PROTECT, related_name='lecturer_assignments')
    assignment_type = models.CharField(max_length=20, default='LECTURING')
    erp_assignment_id = models.CharField(max_length=80, unique=True, null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['lecturer', 'unit', 'academic_term'], name='unique_lecturer_unit_term')]


class ResultSubmission(models.Model):
    """
    Submission and verification lifecycle entity for examination marks per unit/examination context.
    Tracks review stages: DRAFT -> SUBMITTED -> COD_APPROVED -> DEAN_APPROVED -> PUBLISHED (with rejection paths).
    """
    STATUS_CHOICES = [
        ('DRAFT', 'Draft - Mark Entry in Progress'),
        ('SUBMITTED', 'Submitted - Pending COD Review'),
        ('COD_APPROVED', 'COD Approved - Pending Dean Review'),
        ('COD_REJECTED', 'COD Rejected - Returned to Lecturer'),
        ('DEAN_APPROVED', 'Dean Approved - Pending Final Review'),
        ('DEAN_REJECTED', 'Dean Rejected - Returned to Lecturer/COD'),
        ('PUBLISHED', 'Published - Results Released to Students'),
        ('FINAL_REJECTED', 'Exam Authority Rejected - Returned for Correction'),
    ]

    examination = models.ForeignKey('scheduling.Examination', on_delete=models.CASCADE, related_name='result_submissions')
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE, related_name='result_submissions')
    academic_year = models.CharField(max_length=20)
    semester = models.IntegerField(default=1)
    lecturer = models.ForeignKey(Lecturer, on_delete=models.CASCADE, related_name='result_submissions')
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name='result_submissions', null=True, blank=True)
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name='result_submissions')

    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='DRAFT')
    source_system = models.CharField(max_length=50, default='MANUAL')
    is_synthetic = models.BooleanField(default=False, db_index=True)

    # Workflow timestamps & actors
    submitted_at = models.DateTimeField(null=True, blank=True)
    cod_reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='cod_reviewed_submissions')
    cod_reviewed_at = models.DateTimeField(null=True, blank=True)
    dean_reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='dean_reviewed_submissions')
    dean_reviewed_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='published_submissions')
    published_at = models.DateTimeField(null=True, blank=True)

    rejection_reason = models.TextField(blank=True, null=True)
    comments = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('examination', 'lecturer')
        ordering = ['-updated_at']

    def __str__(self):
        return f"Submission #{self.id} - {self.unit.code} ({self.get_status_display()})"


class ResultWorkflowAudit(models.Model):
    """
    Immutable audit log for result workflow actions, state transitions, and review comments.
    """
    submission = models.ForeignKey(ResultSubmission, on_delete=models.CASCADE, related_name='audit_trail')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='result_audit_actions')
    action = models.CharField(max_length=50)
    previous_status = models.CharField(max_length=30, blank=True, null=True)
    new_status = models.CharField(max_length=30, blank=True, null=True)
    comment = models.TextField(blank=True, null=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-timestamp']

    def __str__(self):
        return f"{self.submission.unit.code} - {self.action} by {self.actor} at {self.timestamp}"


class ReconciliationReport(models.Model):
    """
    Audit reconciliation report generated for an examination session.
    Summarizes 3-way cross-referencing between UnitRegistration, ExamAttendance, and StudentMarks.
    """
    STATUS_CHOICES = [
        ('CLEAN', 'Clean - 100% Reconciled'),
        ('ANOMALIES_DETECTED', 'Anomalies Detected'),
        ('FLAGGED_CRITICAL', 'Flagged Critical'),
    ]

    examination = models.ForeignKey('scheduling.Examination', on_delete=models.CASCADE, related_name='reconciliation_reports')
    generated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    total_registered = models.IntegerField(default=0)
    total_attended = models.IntegerField(default=0)
    total_absent = models.IntegerField(default=0)
    total_booklets_issued = models.IntegerField(default=0)
    total_marks_uploaded = models.IntegerField(default=0)
    total_anomalies = models.IntegerField(default=0)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='CLEAN')
    summary = models.TextField(blank=True, null=True)
    generated_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Reconciliation Report #{self.id} - {self.examination.unit.code} ({self.status})"


class ReconciliationAnomaly(models.Model):
    """
    Granular irregularity detected by the reconciliation engine.
    """
    ANOMALY_TYPES = [
        ('MISSING_PHYSICAL_BOOKLET', 'Missing Physical Booklet Serial'),
        ('UNREGISTERED_EXAMINEE', 'Unregistered Examinee Sitting Exam'),
        ('UNSUBMITTED_MARKS', 'Unsubmitted Marks for Attended Candidate'),
        ('GHOST_MARKS', 'Ghost Marks Uploaded for Absent / Non-Attending Student'),
        ('DUPLICATE_BOOKLET_SERIAL', 'Duplicate Physical Booklet Serial Number'),
        ('UNRESOLVED_MALPRACTICE', 'Unresolved Malpractice Case Flagged'),
        ('OTHER_IRREGULARITY', 'Other Examination Discrepancy'),
    ]

    SEVERITY_LEVELS = [
        ('LOW', 'Low - Minor Record Discrepancy'),
        ('MEDIUM', 'Medium - Discrepancy Requiring Investigation'),
        ('HIGH', 'High - Serious Integrity Breach'),
        ('CRITICAL', 'Critical - Unauthorized Examinee / Impersonation / Fraud'),
    ]

    report = models.ForeignKey(ReconciliationReport, on_delete=models.CASCADE, related_name='anomalies')
    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True, related_name='reconciliation_anomalies')
    anomaly_type = models.CharField(max_length=50, choices=ANOMALY_TYPES)
    severity = models.CharField(max_length=20, choices=SEVERITY_LEVELS, default='MEDIUM')
    description = models.TextField()
    evidence_summary = models.TextField(blank=True, null=True)
    is_resolved = models.BooleanField(default=False)
    resolution_notes = models.TextField(blank=True, null=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='resolved_anomalies')
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        student_str = self.student.registration_number if self.student else "General"
        return f"[{self.severity}] {self.get_anomaly_type_display()} - {student_str}"


class EligibilityRule(models.Model):
    """
    Configurable examination eligibility policy rule.
    Allows enabling/disabling institutional requirements (e.g. Fee clearance, min attendance).
    """
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=50, unique=True)
    is_enabled = models.BooleanField(default=True)
    is_mandatory = models.BooleanField(default=True)
    threshold_value = models.DecimalField(max_digits=5, decimal_places=2, default=0.00, help_text="Configurable rule threshold (e.g., 75.00 for attendance %)")
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        status_str = "ENABLED" if self.is_enabled else "DISABLED"
        return f"[{status_str}] {self.name} ({self.code})"


class StudentClearance(models.Model):
    """
    Academic, financial, and administrative clearance record per student and semester.
    Designed integration-ready for ERP/Finance synchronization or manual administrative clearance.
    """
    CLEARANCE_TYPES = [
        ('FINANCIAL', 'Financial / Fee Clearance'),
        ('ADMINISTRATIVE', 'Administrative Clearance'),
        ('DISCIPLINARY', 'Disciplinary Clearance'),
        ('ATTENDANCE', 'Lecture Attendance Clearance'),
    ]

    STATUS_CHOICES = [
        ('CLEARED', 'Cleared'),
        ('PENDING', 'Pending Clearance'),
        ('NOT_CLEARED', 'Not Cleared / Blocked'),
        ('EXEMPTED', 'Exempted'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='clearances')
    academic_year = models.CharField(max_length=20)
    semester = models.IntegerField(default=1)
    clearance_type = models.CharField(max_length=30, choices=CLEARANCE_TYPES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='CLEARED')
    source_system = models.CharField(max_length=50, default='MANUAL')
    external_reference = models.CharField(max_length=100, blank=True, null=True)
    remarks = models.TextField(blank=True, null=True)
    cleared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='recorded_clearances')
    cleared_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('student', 'academic_year', 'semester', 'clearance_type')
        ordering = ['student', 'clearance_type']

    def __str__(self):
        return f"{self.student.registration_number} - {self.get_clearance_type_display()}: {self.get_status_display()}"


class EligibilityOverride(models.Model):
    """
    Auditable administrative override granting conditional or full examination clearance.
    Only authorized Examination Officers and Administrators can grant overrides.
    """
    STATUS_CHOICES = [
        ('ELIGIBLE', 'Eligible (Overridden)'),
        ('CONDITIONALLY_ELIGIBLE', 'Conditionally Eligible'),
        ('NOT_ELIGIBLE', 'Not Eligible / Revoked'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='eligibility_overrides')
    examination_period = models.ForeignKey('scheduling.ExaminationPeriod', on_delete=models.CASCADE, related_name='eligibility_overrides')
    examination = models.ForeignKey('scheduling.Examination', on_delete=models.CASCADE, null=True, blank=True, related_name='eligibility_overrides')
    previous_status = models.CharField(max_length=30)
    new_status = models.CharField(max_length=30, choices=STATUS_CHOICES)
    reason = models.TextField(help_text="Mandatory audit justification for the override")
    authorized_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='authorized_eligibility_overrides')
    authorized_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['-authorized_at']

    def __str__(self):
        return f"Override #{self.id}: {self.student.registration_number} -> {self.new_status} (By {self.authorized_by})"


class EligibilityEvaluation(models.Model):
    """
    Cached and auditable evaluation summary per student and examination period.
    """
    STATUS_CHOICES = [
        ('ELIGIBLE', 'Eligible'),
        ('CONDITIONALLY_ELIGIBLE', 'Conditionally Eligible'),
        ('PENDING_CLEARANCE', 'Pending Clearance'),
        ('NOT_ELIGIBLE', 'Not Eligible'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='eligibility_evaluations')
    examination_period = models.ForeignKey('scheduling.ExaminationPeriod', on_delete=models.CASCADE, related_name='eligibility_evaluations')
    overall_status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='PENDING_CLEARANCE')
    is_eligible = models.BooleanField(default=False)
    rules_passed = models.IntegerField(default=0)
    rules_failed = models.IntegerField(default=0)
    evaluation_details = models.JSONField(default=dict)
    has_active_override = models.BooleanField(default=False)
    evaluated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('student', 'examination_period')
        ordering = ['-evaluated_at']

    def __str__(self):
        return f"{self.student.registration_number} - {self.examination_period.name}: {self.overall_status}"


class Notification(models.Model):
    """
    Centralized in-app notification entity.
    """
    NOTIFICATION_TYPES = [
        ('TIMETABLE_PUBLISHED', 'Timetable Published'),
        ('TIMETABLE_CHANGE', 'Timetable Schedule Change'),
        ('EXAM_REMINDER', 'Upcoming Examination Reminder'),
        ('ELIGIBILITY_UPDATE', 'Examination Eligibility Update'),
        ('EXAM_PASS_READY', 'Examination Pass Available'),
        ('DUTY_REMINDER', 'Upcoming Invigilation Duty Reminder'),
        ('DUTY_ASSIGNED', 'New Invigilation Duty Assigned'),
        ('RESULTS_PUBLISHED', 'Examination Results Published'),
        ('RESULTS_SUBMITTED', 'Results Awaiting Review'),
        ('RESULTS_REJECTED', 'Results Rejected / Returned'),
        ('MALPRACTICE_FLAGGED', 'Malpractice Case Update'),
        ('ATTENDANCE_RECORDED', 'Examination Attendance Recorded'),
        ('MARKS_ENTERED', 'Marks Entered (Pending Approval)'),
        ('ADMIN_ALERT', 'Administrative Alert'),
    ]

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=255)
    message = models.TextField()
    notification_type = models.CharField(max_length=50, choices=NOTIFICATION_TYPES)
    related_link = models.CharField(max_length=255, blank=True, null=True)
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.get_notification_type_display()}] -> {self.recipient.username}: {self.title}"


class NotificationDelivery(models.Model):
    """
    Delivery channels and deduplication tracking for dispatched notifications.
    """
    CHANNELS = [
        ('IN_APP', 'In-App'),
        ('EMAIL', 'Email'),
        ('SMS', 'SMS'),
    ]

    STATUS_CHOICES = [
        ('SENT', 'Sent'),
        ('PENDING', 'Pending'),
        ('FAILED', 'Failed'),
    ]

    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, related_name='deliveries')
    channel = models.CharField(max_length=20, choices=CHANNELS)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='SENT')
    sent_at = models.DateTimeField(auto_now_add=True)
    error_message = models.TextField(blank=True, null=True)
    dedup_key = models.CharField(max_length=255, unique=True, null=True, blank=True)

    def __str__(self):
        return f"{self.notification.title} via {self.channel} ({self.status})"
