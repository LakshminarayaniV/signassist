from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from sync.services import TombstoneRetentionService


class Command(BaseCommand):
    help = (
        "Safely compacts expired SENT deletion tombstones older than the retention horizon "
        "and invalidates older device sync cursors so affected devices perform a full resync."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--retention-days",
            type=int,
            default=None,
            help="Retention horizon in days (defaults to settings.SYNC_TOMBSTONE_RETENTION_DAYS).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report eligible tombstones and stale devices without modifying database state.",
        )

    def handle(self, *args, **options):
        retention_days = options.get("retention_days")
        if retention_days is not None and retention_days < 1:
            raise CommandError("--retention-days must be a positive integer >= 1.")

        dry_run = bool(options.get("dry_run"))
        result = TombstoneRetentionService.compact_expired_tombstones(
            retention_days=retention_days,
            dry_run=dry_run,
        )
        prefix = "[DRY RUN] " if dry_run else ""
        self.stdout.write(
            f"{prefix}Compacted {result['deleted_tombstones']} tombstones "
            f"(cutoff={result['cutoff']}, retention_days={result['retention_days']}); "
            f"marked_stale_devices={result['marked_stale_devices']}."
        )
