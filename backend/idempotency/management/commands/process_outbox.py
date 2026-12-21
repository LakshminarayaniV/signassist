import logging
import time
from datetime import timedelta
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, InterfaceError, connection, transaction
from django.utils import timezone

from idempotency.models import OutboxMessage
from idempotency.services import (
    TRANSACTION_ABORT_SQLSTATES,
    extract_sqlstate,
    is_transaction_abort_error,
)

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Processes pending OutboxMessages using SKIP LOCKED concurrency protection."
    MAX_BACKOFF_EXPONENT = 20
    TRANSACTION_ABORT_SQLSTATES = TRANSACTION_ABORT_SQLSTATES

    def add_arguments(self, parser):
        parser.add_argument(
            "--batch-size",
            type=int,
            default=50,
            help="Number of messages to claim and process per batch.",
        )
        parser.add_argument(
            "--poll-interval",
            type=int,
            default=5,
            help="Polling interval in seconds when running continuously.",
        )
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process a single batch and exit immediately.",
        )

    def handle(self, *args, **options):
        batch_size = options["batch_size"]
        poll_interval = options["poll_interval"]
        run_once = options["once"]

        if batch_size is None or batch_size <= 0:
            raise CommandError("--batch-size must be a positive integer.")
        if poll_interval is None or poll_interval < 0:
            raise CommandError("--poll-interval must be non-negative.")

        self.stdout.write(self.style.SUCCESS(f"Starting Outbox Processor (batch_size={batch_size})..."))

        while True:
            processed_count = self.process_batch(batch_size)
            if run_once:
                break
            if processed_count == 0:
                time.sleep(poll_interval)

    @classmethod
    def compute_backoff_seconds(cls, attempts: int) -> int:
        bounded_attempts = max(1, min(attempts, cls.MAX_BACKOFF_EXPONENT))
        return 10 * (2 ** bounded_attempts)

    @classmethod
    def _extract_sqlstate(cls, exc: BaseException):
        return extract_sqlstate(exc)

    @classmethod
    def _is_transaction_level_error(cls, exc: BaseException) -> bool:
        """
        Application policy check: returns True for SQLSTATE 40001 (SerializationFailure)
        or 40P01 (DeadlockDetected) across wrapped causes/contexts/args, which require a
        complete outer per-message transaction rollback and fresh-transaction retry.
        """
        return is_transaction_abort_error(exc)

    def process_batch(self, batch_size: int) -> int:
        now = timezone.now()
        processed = 0
        seen_ids = set()

        for _ in range(batch_size):
            claimed = False
            try:
                with transaction.atomic():
                    qs = OutboxMessage.objects.select_for_update(skip_locked=True).filter(
                        status="PENDING",
                        process_after__lte=now,
                    )
                    if seen_ids:
                        qs = qs.exclude(id__in=seen_ids)

                    msg = qs.order_by("id").first()
                    if msg is None:
                        claimed = False
                    else:
                        claimed = True
                        seen_ids.add(msg.id)
                        msg.attempts += 1

                        try:
                            with transaction.atomic():
                                # In Phase 2, events are marked SENT once recorded/dispatched
                                msg.status = "SENT"
                                msg.sent_at = timezone.now()
                                msg.last_error = ""
                                msg.save(
                                    update_fields=[
                                        "status",
                                        "sent_at",
                                        "attempts",
                                        "last_error",
                                    ]
                                )
                        except Exception as exc:
                            # Policy: transaction-level concurrency aborts (or lost connection)
                            # require full outer rollback without attempting an in-TX failure save.
                            if (
                                self._is_transaction_level_error(exc)
                                or isinstance(exc, InterfaceError)
                                or not connection.is_usable()
                            ):
                                raise

                            msg.last_error = str(exc)[:2000]
                            msg.sent_at = None
                            if msg.attempts >= msg.max_attempts:
                                msg.status = "FAILED"
                            else:
                                msg.status = "PENDING"
                                delay_seconds = self.compute_backoff_seconds(msg.attempts)
                                msg.process_after = timezone.now() + timedelta(seconds=delay_seconds)

                            with transaction.atomic():
                                msg.save(
                                    update_fields=[
                                        "status",
                                        "sent_at",
                                        "attempts",
                                        "last_error",
                                        "process_after",
                                    ]
                                )

                # Reached ONLY after the outer transaction exits and commits cleanly
                if not claimed:
                    break
                processed += 1
            except (DatabaseError, InterfaceError) as db_exc:
                # Outer per-message transaction rolled back cleanly; processed is NOT incremented.
                # Never claim failure metadata was persisted when rollback occurred.
                logger.exception(
                    "Outbox message transaction rolled back; skipping for current batch: %s",
                    db_exc,
                )
                if isinstance(db_exc, InterfaceError) or not connection.is_usable():
                    raise

        return processed
