"""Database-backed queue for running timetable generation outside web requests."""

import logging

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .engine import TimetableSchedulerEngine
from .models import ExaminationPeriod, TimetableGenerationJob

logger = logging.getLogger(__name__)


def enqueue_generation(period: ExaminationPeriod, requested_by) -> tuple[TimetableGenerationJob, bool]:
    """Queue one generation per period; return the active job if one already exists."""
    with transaction.atomic():
        locked_period = ExaminationPeriod.objects.select_for_update().get(pk=period.pk)
        if locked_period.status == 'PUBLISHED':
            raise ValidationError("A published timetable cannot be regenerated.")
        active_job = TimetableGenerationJob.objects.filter(
            period=locked_period,
            status__in=[TimetableGenerationJob.Status.QUEUED, TimetableGenerationJob.Status.RUNNING],
        ).first()
        if active_job:
            return active_job, False
        job = TimetableGenerationJob.objects.create(
            period=locked_period,
            requested_by=requested_by,
        )
        return job, True


def run_next_generation_job() -> TimetableGenerationJob | None:
    """Claim and execute the oldest queued generation job."""
    with transaction.atomic():
        job = TimetableGenerationJob.objects.select_for_update(skip_locked=True).filter(
            status=TimetableGenerationJob.Status.QUEUED,
        ).order_by('created_at', 'id').first()
        if job is None:
            return None
        job.status = TimetableGenerationJob.Status.RUNNING
        job.started_at = timezone.now()
        job.save(update_fields=['status', 'started_at'])
        job_id = job.id

    job = TimetableGenerationJob.objects.select_related('period').get(pk=job_id)
    try:
        result = TimetableSchedulerEngine(
            period_id=job.period_id,
            generated_by=job.requested_by,
        ).execute_scheduling()
        result_data = {
            key: value
            for key, value in result.items()
            if key != 'report'
        }
        result_data['report'] = result['report'].to_dict()
        job.result = result_data
        job.status = TimetableGenerationJob.Status.COMPLETED
        job.completed_at = timezone.now()
        job.save(update_fields=['result', 'status', 'completed_at'])
        return job
    except Exception as error:
        job.status = TimetableGenerationJob.Status.FAILED
        job.error = str(error)
        job.completed_at = timezone.now()
        job.save(update_fields=['status', 'error', 'completed_at'])
        logger.exception("Timetable generation job %s failed.", job.id)
        raise
