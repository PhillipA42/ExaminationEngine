import time

from django.core.management.base import BaseCommand

from scheduling.jobs import run_next_generation_job


class Command(BaseCommand):
    help = 'Process queued timetable generation jobs.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='Process at most one queued job.')
        parser.add_argument(
            '--poll-interval',
            type=float,
            default=2.0,
            help='Seconds to wait when no generation job is queued.',
        )

    def handle(self, *args, **options):
        poll_interval = options['poll_interval']
        if poll_interval <= 0:
            self.stderr.write(self.style.ERROR('--poll-interval must be greater than zero.'))
            return

        self.stdout.write('Timetable generation worker started.')
        while True:
            try:
                job = run_next_generation_job()
            except Exception as error:
                self.stderr.write(self.style.ERROR(f'Generation job failed: {error}'))
                if options['once']:
                    return
                continue
            if job is not None:
                self.stdout.write(
                    f"Job {job.id} finished with status {job.status}."
                )
            elif options['once']:
                return
            else:
                time.sleep(poll_interval)
