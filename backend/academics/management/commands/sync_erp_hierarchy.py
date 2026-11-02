import json

from django.core.management.base import BaseCommand, CommandError

from academics.erp_integration import ERPHierarchySyncService


class Command(BaseCommand):
    help = "Synchronize the ERP academic hierarchy into the local school/department/course/student model."

    def add_arguments(self, parser):
        parser.add_argument("--file", dest="file_path", help="Path to a JSON file containing the ERP hierarchy.")
        parser.add_argument("--json", dest="json_data", help="Inline JSON payload for the ERP hierarchy.")
        parser.add_argument("--dry-run", action="store_true", help="Validate and preview the payload without saving changes.")

    def handle(self, *args, **options):
        payload = options["json_data"] or None
        if options["file_path"]:
            with open(options["file_path"], "r", encoding="utf-8") as handle:
                payload = handle.read()

        if payload is None:
            raise CommandError("Provide --file or --json with the ERP hierarchy payload.")

        service = ERPHierarchySyncService(dry_run=options["dry_run"])
        result = service.sync(payload)

        self.stdout.write(self.style.SUCCESS("ERP hierarchy sync complete."))
        self.stdout.write(json.dumps(result, indent=2, default=str))
