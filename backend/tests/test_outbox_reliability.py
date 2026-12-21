import threading
import uuid
from datetime import timedelta
from unittest import mock

from django.db import DatabaseError, InterfaceError, connection, connections
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from accounts.models import User
from idempotency.management.commands.process_outbox import Command
from idempotency.models import OutboxMessage


class _DriverExcWithPGCode(Exception):
    def __init__(self, message, pgcode=None, sqlstate=None, diag_sqlstate=None):
        super().__init__(message)
        self.pgcode = pgcode
        self.sqlstate = sqlstate
        if diag_sqlstate is not None:
            self.diag = type("Diag", (), {"sqlstate": diag_sqlstate})()


class OutboxSQLStateClassificationTests(SimpleTestCase):
    """
    Unit coverage for driver-compatible PostgreSQL SQLSTATE detection across
    psycopg2 (pgcode / diag.sqlstate), psycopg v3 (sqlstate), and Django wrappers.
    """

    def test_out_10a_unit_sqlstate_classification_driver_compatible(self):
        # psycopg2 style (pgcode)
        self.assertTrue(Command._is_transaction_level_error(_DriverExcWithPGCode("err", pgcode="40001")))
        self.assertTrue(Command._is_transaction_level_error(_DriverExcWithPGCode("err", pgcode="40P01")))
        self.assertTrue(Command._is_transaction_level_error(_DriverExcWithPGCode("err", pgcode="40p01")))

        # psycopg v3 style (sqlstate)
        self.assertTrue(Command._is_transaction_level_error(_DriverExcWithPGCode("err", sqlstate="40001")))
        self.assertTrue(Command._is_transaction_level_error(_DriverExcWithPGCode("err", sqlstate="40P01")))

        # diag.sqlstate fallback
        self.assertTrue(Command._is_transaction_level_error(_DriverExcWithPGCode("err", diag_sqlstate="40001")))

        # Django DatabaseError wrapping driver exception in __cause__ / __context__ / args
        cause_40001 = _DriverExcWithPGCode("serialization", pgcode="40001")
        wrapped_cause = DatabaseError("wrapped")
        wrapped_cause.__cause__ = cause_40001
        self.assertTrue(Command._is_transaction_level_error(wrapped_cause))

        wrapped_ctx = DatabaseError("wrapped_ctx")
        wrapped_ctx.__context__ = _DriverExcWithPGCode("deadlock", sqlstate="40P01")
        self.assertTrue(Command._is_transaction_level_error(wrapped_ctx))

        wrapped_args = DatabaseError(cause_40001)
        self.assertTrue(Command._is_transaction_level_error(wrapped_args))

        # Non-transaction-level errors must return False
        self.assertFalse(Command._is_transaction_level_error(_DriverExcWithPGCode("stmt", pgcode="P0001")))
        self.assertFalse(Command._is_transaction_level_error(_DriverExcWithPGCode("check", sqlstate="23514")))
        self.assertFalse(Command._is_transaction_level_error(RuntimeError("generic error")))


class OutboxUnitReliabilityTests(TestCase):
    """
    Tests OUT-01 through OUT-07, OUT-13, and OUT-14 covering single-message
    lifecycle, attempt counting, sent_at clearing, exponential backoff,
    eligibility gating, and stale last_error cleanup.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            email="outbox_unit@example.com",
            password="SecurePassword123!",
            display_name="Outbox Unit User",
        )
        self.cmd = Command()

    def _create_msg(self, dedup_suffix=None, **kwargs):
        suffix = dedup_suffix or uuid.uuid4().hex
        defaults = {
            "user": self.user,
            "event_type": "test.event",
            "payload": {"k": "v"},
            "dedup_key": f"unit_{suffix}",
            "status": "PENDING",
            "process_after": timezone.now() - timedelta(seconds=5),
        }
        defaults.update(kwargs)
        return OutboxMessage.objects.create(**defaults)

    def test_out_01_successful_message_processing(self):
        msg = self._create_msg()
        processed = self.cmd.process_batch(50)

        self.assertEqual(processed, 1)
        msg.refresh_from_db()
        self.assertEqual(msg.status, "SENT")
        self.assertIsNotNone(msg.sent_at)
        self.assertEqual(msg.attempts, 1)
        self.assertEqual(msg.last_error, "")

    def test_out_02_retryable_failure_pending_single_increment(self):
        real_now = timezone.now()
        msg = self._create_msg(attempts=0, max_attempts=5, process_after=real_now - timedelta(seconds=1))

        with mock.patch(
            "idempotency.management.commands.process_outbox.timezone.now",
            side_effect=[real_now, RuntimeError("Transient dispatch failure"), real_now],
        ):
            processed = self.cmd.process_batch(50)

        self.assertEqual(processed, 1)
        msg.refresh_from_db()
        self.assertEqual(msg.status, "PENDING")
        self.assertEqual(msg.attempts, 1)
        self.assertEqual(msg.last_error, "Transient dispatch failure")
        self.assertGreater(msg.process_after, real_now)

    def test_out_03_terminal_failure_at_max_attempts(self):
        real_now = timezone.now()
        msg = self._create_msg(attempts=4, max_attempts=5, process_after=real_now - timedelta(seconds=1))

        with mock.patch(
            "idempotency.management.commands.process_outbox.timezone.now",
            side_effect=[real_now, RuntimeError("Terminal outage")],
        ):
            processed = self.cmd.process_batch(50)

        self.assertEqual(processed, 1)
        msg.refresh_from_db()
        self.assertEqual(msg.status, "FAILED")
        self.assertEqual(msg.attempts, 5)
        self.assertEqual(msg.last_error, "Terminal outage")

    def test_out_04_sent_at_is_none_after_retryable_failure(self):
        real_now = timezone.now()
        msg = self._create_msg(attempts=0, max_attempts=3, process_after=real_now - timedelta(seconds=1))
        orig_save = OutboxMessage.save
        calls = []

        def fail_first_save(instance, *args, **kwargs):
            calls.append(instance.status)
            if len(calls) == 1:
                raise RuntimeError("Save failed")
            return orig_save(instance, *args, **kwargs)

        with mock.patch.object(OutboxMessage, "save", autospec=True, side_effect=fail_first_save):
            processed = self.cmd.process_batch(50)

        self.assertEqual(processed, 1)
        self.assertEqual(calls, ["SENT", "PENDING"])
        msg.refresh_from_db()
        self.assertEqual(msg.status, "PENDING")
        self.assertEqual(msg.attempts, 1)
        self.assertIsNone(msg.sent_at)

    def test_out_05_sent_at_is_none_after_terminal_failure(self):
        msg = self._create_msg(attempts=2, max_attempts=3)
        orig_save = OutboxMessage.save
        calls = []

        def fail_first_save(instance, *args, **kwargs):
            calls.append(instance.status)
            if len(calls) == 1:
                raise RuntimeError("Terminal save fail")
            return orig_save(instance, *args, **kwargs)

        with mock.patch.object(OutboxMessage, "save", autospec=True, side_effect=fail_first_save):
            processed = self.cmd.process_batch(50)

        self.assertEqual(processed, 1)
        self.assertEqual(calls, ["SENT", "FAILED"])
        msg.refresh_from_db()
        self.assertEqual(msg.status, "FAILED")
        self.assertEqual(msg.attempts, 3)
        self.assertIsNone(msg.sent_at)

    def test_out_06_exponential_backoff_schedule_and_cap(self):
        fixed_now = timezone.now()
        msg = self._create_msg(attempts=0, max_attempts=5, process_after=fixed_now - timedelta(seconds=1))

        expected_delays = [20, 40, 80, 160]
        for idx, expected_sec in enumerate(expected_delays, start=1):
            OutboxMessage.objects.filter(id=msg.id).update(process_after=fixed_now - timedelta(seconds=1))
            with mock.patch(
                "idempotency.management.commands.process_outbox.timezone.now",
                side_effect=[fixed_now, RuntimeError(f"Fail #{idx}"), fixed_now],
            ):
                processed = self.cmd.process_batch(50)
            self.assertEqual(processed, 1)
            msg.refresh_from_db()
            self.assertEqual(msg.status, "PENDING")
            self.assertEqual(msg.attempts, idx)
            self.assertEqual(msg.process_after, fixed_now + timedelta(seconds=expected_sec))

        # 5th attempt hits max_attempts=5 -> FAILED
        OutboxMessage.objects.filter(id=msg.id).update(process_after=fixed_now - timedelta(seconds=1))
        prev_process_after = fixed_now - timedelta(seconds=1)
        with mock.patch(
            "idempotency.management.commands.process_outbox.timezone.now",
            side_effect=[fixed_now, RuntimeError("Fail #5")],
        ):
            self.cmd.process_batch(50)
        msg.refresh_from_db()
        self.assertEqual(msg.status, "FAILED")
        self.assertEqual(msg.attempts, 5)
        self.assertEqual(msg.process_after, prev_process_after)

        # Safe cap on very large max_attempts (no OverflowError)
        high_msg = self._create_msg(attempts=99, max_attempts=105, process_after=fixed_now - timedelta(seconds=1))
        with mock.patch(
            "idempotency.management.commands.process_outbox.timezone.now",
            side_effect=[fixed_now, RuntimeError("High attempt fail"), fixed_now],
        ):
            self.cmd.process_batch(50)
        high_msg.refresh_from_db()
        self.assertEqual(high_msg.status, "PENDING")
        self.assertEqual(high_msg.attempts, 100)
        self.assertEqual(
            high_msg.process_after,
            fixed_now + timedelta(seconds=10 * (2 ** Command.MAX_BACKOFF_EXPONENT)),
        )

    def test_out_07_future_process_after_skipped(self):
        future_time = timezone.now() + timedelta(seconds=60)
        msg = self._create_msg(process_after=future_time)

        processed = self.cmd.process_batch(50)
        self.assertEqual(processed, 0)
        msg.refresh_from_db()
        self.assertEqual(msg.status, "PENDING")
        self.assertEqual(msg.attempts, 0)

    def test_out_13_repeated_processing_and_retry_eligibility(self):
        msg_sent = self._create_msg(status="SENT", attempts=1, sent_at=timezone.now())
        msg_failed = self._create_msg(status="FAILED", attempts=5)
        self.assertEqual(self.cmd.process_batch(50), 0)

        msg_sent.refresh_from_db()
        msg_failed.refresh_from_db()
        self.assertEqual(msg_sent.attempts, 1)
        self.assertEqual(msg_failed.attempts, 5)

        # Retryable failure followed by explicit eligibility restoration -> exact attempts == 2
        real_now = timezone.now()
        msg_retry = self._create_msg(attempts=0, max_attempts=3, process_after=real_now - timedelta(seconds=1))
        with mock.patch(
            "idempotency.management.commands.process_outbox.timezone.now",
            side_effect=[real_now, RuntimeError("First failure"), real_now],
        ):
            self.assertEqual(self.cmd.process_batch(50), 1)

        msg_retry.refresh_from_db()
        self.assertEqual(msg_retry.status, "PENDING")
        self.assertEqual(msg_retry.attempts, 1)

        # Explicitly make eligible again after backoff
        OutboxMessage.objects.filter(id=msg_retry.id).update(process_after=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.cmd.process_batch(50), 1)

        msg_retry.refresh_from_db()
        self.assertEqual(msg_retry.status, "SENT")
        self.assertEqual(msg_retry.attempts, 2)
        self.assertIsNotNone(msg_retry.sent_at)

    def test_out_14_stale_last_error_cleared_on_successful_retry(self):
        real_now = timezone.now()
        msg = self._create_msg(attempts=0, max_attempts=3, process_after=real_now - timedelta(seconds=1))

        with mock.patch(
            "idempotency.management.commands.process_outbox.timezone.now",
            side_effect=[real_now, RuntimeError("Stale error 503"), real_now],
        ):
            self.cmd.process_batch(50)

        msg.refresh_from_db()
        self.assertEqual(msg.last_error, "Stale error 503")

        # Restore eligibility and process cleanly
        OutboxMessage.objects.filter(id=msg.id).update(process_after=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.cmd.process_batch(50), 1)

        msg.refresh_from_db()
        self.assertEqual(msg.status, "SENT")
        self.assertIsNotNone(msg.sent_at)
        self.assertEqual(msg.attempts, 2)
        self.assertEqual(msg.last_error, "")


class OutboxPostgreSQLTransactionReliabilityTests(TransactionTestCase):
    """
    PostgreSQL-specific TransactionTestCase coverage for OUT-08 through OUT-12 and OUT-15:
    - Real PostgreSQL PL/pgSQL statement-level errors & savepoint rollback (OUT-08, OUT-09)
    - Real PostgreSQL transaction-level aborts 40001 / 40P01 (OUT-10a)
    - Double DB failure & dead DB connection handling (OUT-10b, OUT-10c)
    - Per-message batch failure isolation (OUT-11)
    - Concurrent PostgreSQL workers with SELECT FOR UPDATE SKIP LOCKED (OUT-12)
    - Deferred constraint trigger failure at COMMIT time (OUT-15)
    """

    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            email="outbox_pg@example.com",
            password="SecurePassword123!",
            display_name="Outbox PG User",
        )
        self.cmd = Command()

    def tearDown(self):
        super().tearDown()
        connections.close_all()

    def _create_msg(self, dedup_key=None, **kwargs):
        defaults = {
            "user": self.user,
            "event_type": "pg.event",
            "payload": {"test": True},
            "dedup_key": dedup_key or f"pg_{uuid.uuid4().hex}",
            "status": "PENDING",
            "process_after": timezone.now() - timedelta(seconds=5),
        }
        defaults.update(kwargs)
        return OutboxMessage.objects.create(**defaults)

    def _install_before_update_trigger(self, func_name, trg_name, errcode, target_dedup_key=None):
        condition = "NEW.status = 'SENT' AND OLD.status = 'PENDING'"
        if target_dedup_key:
            condition = f"NEW.dedup_key = '{target_dedup_key}' AND " + condition

        with connection.cursor() as cur:
            cur.execute(
                f"""
                CREATE OR REPLACE FUNCTION {func_name}()
                RETURNS trigger AS $$
                BEGIN
                    IF {condition} THEN
                        RAISE EXCEPTION 'Simulated PostgreSQL error % on SENT update', '{errcode}'
                            USING ERRCODE = '{errcode}';
                    END IF;
                    RETURN NEW;
                END;
                $$ LANGUAGE plpgsql;
                """
            )
            cur.execute(
                f"""
                DROP TRIGGER IF EXISTS {trg_name} ON idempotency_outboxmessage;
                CREATE TRIGGER {trg_name}
                BEFORE UPDATE ON idempotency_outboxmessage
                FOR EACH ROW
                EXECUTE FUNCTION {func_name}();
                """
            )

    def _drop_trigger(self, func_name, trg_name):
        with connection.cursor() as cur:
            cur.execute(f"DROP TRIGGER IF EXISTS {trg_name} ON idempotency_outboxmessage;")
            cur.execute(f"DROP FUNCTION IF EXISTS {func_name}();")

    def test_out_08_and_09_genuine_pg_statement_error_and_savepoint_recovery(self):
        msg = self._create_msg(attempts=0, max_attempts=3)
        func_name = "test_fail_sent_stmt_fn"
        trg_name = "trg_test_fail_sent_stmt"

        self._install_before_update_trigger(func_name, trg_name, "P0001")
        try:
            processed = self.cmd.process_batch(50)
        finally:
            self._drop_trigger(func_name, trg_name)

        self.assertEqual(processed, 1)
        self.assertTrue(connection.is_usable())
        msg.refresh_from_db()
        self.assertEqual(msg.status, "PENDING")
        self.assertEqual(msg.attempts, 1)
        self.assertIsNone(msg.sent_at)
        self.assertIn("Simulated PostgreSQL error P0001", msg.last_error)
        self.assertGreater(msg.process_after, timezone.now())

    def test_out_10a_genuine_pg_transaction_level_aborts_40001_and_40p01(self):
        for sqlstate in ("40001", "40P01"):
            OutboxMessage.objects.all().delete()
            target_key = f"tx-abort-{sqlstate}-{uuid.uuid4().hex[:8]}"
            m1 = self._create_msg(dedup_key=target_key, attempts=0, max_attempts=3)
            m2 = self._create_msg(dedup_key=f"healthy-{sqlstate}-{uuid.uuid4().hex[:8]}", attempts=0, max_attempts=3)

            func_name = "test_fail_tx_abort_fn"
            trg_name = "trg_test_fail_tx_abort"
            self._install_before_update_trigger(func_name, trg_name, sqlstate, target_dedup_key=target_key)

            save_calls_for_m1 = []
            orig_save = OutboxMessage.save

            def tracked_save(instance, *args, **kwargs):
                if instance.id == m1.id:
                    save_calls_for_m1.append(instance.status)
                return orig_save(instance, *args, **kwargs)

            try:
                with mock.patch.object(OutboxMessage, "save", autospec=True, side_effect=tracked_save):
                    processed = self.cmd.process_batch(50)
            finally:
                self._drop_trigger(func_name, trg_name)

            # Only the SENT save was attempted for m1; failure-state save was NEVER attempted
            self.assertEqual(save_calls_for_m1, ["SENT"])
            self.assertEqual(processed, 1)
            self.assertTrue(connection.is_usable())

            # m1 rolled back completely and stayed skipped for rest of batch
            m1.refresh_from_db()
            self.assertEqual(m1.status, "PENDING")
            self.assertEqual(m1.attempts, 0)
            self.assertIsNone(m1.sent_at)
            self.assertEqual(m1.last_error, "")

            # m2 processed and committed SENT cleanly
            m2.refresh_from_db()
            self.assertEqual(m2.status, "SENT")
            self.assertEqual(m2.attempts, 1)

            # Later process_batch call retries m1 cleanly and commits SENT
            retry_processed = self.cmd.process_batch(50)
            self.assertEqual(retry_processed, 1)
            m1.refresh_from_db()
            self.assertEqual(m1.status, "SENT")
            self.assertEqual(m1.attempts, 1)

    def test_out_10b_failure_save_also_fails_on_usable_connection(self):
        msg = self._create_msg(attempts=0, max_attempts=3)

        with mock.patch.object(
            OutboxMessage,
            "save",
            side_effect=[DatabaseError("SENT save failed"), DatabaseError("Failure save failed")],
        ):
            processed = self.cmd.process_batch(50)

        self.assertEqual(processed, 0)
        self.assertTrue(connection.is_usable())
        msg.refresh_from_db()
        self.assertEqual(msg.status, "PENDING")
        self.assertEqual(msg.attempts, 0)
        self.assertIsNone(msg.sent_at)
        self.assertEqual(msg.last_error, "")

    def test_out_10c_unusable_db_connection_stops_batch_and_propagates(self):
        m1 = self._create_msg()
        m2 = self._create_msg()

        with mock.patch.object(OutboxMessage, "save", side_effect=InterfaceError("Socket closed")):
            with self.assertRaises(InterfaceError):
                self.cmd.process_batch(50)

        # Ensure neither message was falsely persisted
        m1.refresh_from_db()
        m2.refresh_from_db()
        self.assertEqual(m1.status, "PENDING")
        self.assertEqual(m1.attempts, 0)
        self.assertEqual(m2.status, "PENDING")
        self.assertEqual(m2.attempts, 0)

    def test_out_11_batch_isolation_m1_sent_m2_double_fails_m3_sent(self):
        m1 = self._create_msg(dedup_key="iso-m1")
        m2 = self._create_msg(dedup_key="iso-m2")
        m3 = self._create_msg(dedup_key="iso-m3")

        orig_save = OutboxMessage.save

        def selective_save(instance, *args, **kwargs):
            if instance.id == m2.id:
                raise DatabaseError("Simulated DB failure on M2")
            return orig_save(instance, *args, **kwargs)

        with mock.patch.object(OutboxMessage, "save", autospec=True, side_effect=selective_save):
            processed = self.cmd.process_batch(50)

        self.assertEqual(processed, 2)
        self.assertTrue(connection.is_usable())

        m1.refresh_from_db()
        m2.refresh_from_db()
        m3.refresh_from_db()

        self.assertEqual(m1.status, "SENT")
        self.assertEqual(m1.attempts, 1)

        # M2 remains completely unchanged in DB
        self.assertEqual(m2.status, "PENDING")
        self.assertEqual(m2.attempts, 0)
        self.assertIsNone(m2.sent_at)
        self.assertEqual(m2.last_error, "")

        self.assertEqual(m3.status, "SENT")
        self.assertEqual(m3.attempts, 1)

    def test_out_12_concurrent_workers_skip_locked(self):
        m1 = self._create_msg(dedup_key="conc-1")
        m2 = self._create_msg(dedup_key="conc-2")
        m3 = self._create_msg(dedup_key="conc-3")
        m4 = self._create_msg(dedup_key="conc-4")

        w1_holding_m1 = threading.Event()
        w2_finished = threading.Event()
        w1_claimed = []
        w2_claimed = []
        errors = []

        orig_save = OutboxMessage.save

        def worker1_save(instance, *args, **kwargs):
            if threading.current_thread().name == "OutboxWorker1" and instance.id == m1.id:
                w1_claimed.append(instance.id)
                w1_holding_m1.set()
                w2_finished.wait(timeout=10)
            elif threading.current_thread().name == "OutboxWorker2":
                w2_claimed.append(instance.id)
            return orig_save(instance, *args, **kwargs)

        def run_worker1():
            connection.close()
            try:
                Command().process_batch(1)
            except Exception as e:
                errors.append(("W1", e))
            finally:
                w1_holding_m1.set()
                connections.close_all()

        def run_worker2():
            connection.close()
            try:
                w1_holding_m1.wait(timeout=10)
                Command().process_batch(10)
            except Exception as e:
                errors.append(("W2", e))
            finally:
                w2_finished.set()
                connections.close_all()

        with mock.patch.object(OutboxMessage, "save", autospec=True, side_effect=worker1_save):
            t1 = threading.Thread(target=run_worker1, name="OutboxWorker1")
            t2 = threading.Thread(target=run_worker2, name="OutboxWorker2")
            t1.start()
            t2.start()
            t1.join()
            t2.join()

        self.assertEqual(errors, [], f"Worker errors: {errors}")
        self.assertEqual(w1_claimed, [m1.id])
        self.assertEqual(set(w2_claimed), {m2.id, m3.id, m4.id})
        self.assertEqual(len(set(w1_claimed).intersection(set(w2_claimed))), 0)

        # M2, M3, M4 processed and committed SENT by Worker 2 with attempts == 1
        for m in (m2, m3, m4):
            m.refresh_from_db()
            self.assertEqual(m.status, "SENT")
            self.assertEqual(m.attempts, 1)

        # Under PostgreSQL SERIALIZABLE isolation, Worker 1 either committed M1 as SENT (attempts=1)
        # or encountered an organic SSI 40001 pivot abort and rolled back M1 cleanly (PENDING, attempts=0).
        m1.refresh_from_db()
        self.assertIn((m1.status, m1.attempts), [("SENT", 1), ("PENDING", 0)])
        if m1.status == "PENDING":
            self.assertEqual(Command().process_batch(10), 1)
            m1.refresh_from_db()
            self.assertEqual(m1.status, "SENT")
            self.assertEqual(m1.attempts, 1)

    def test_out_15_deferred_trigger_commit_time_failure_does_not_increment_processed(self):
        m1 = self._create_msg(dedup_key="commit-fail-target", attempts=0, max_attempts=3)
        m2 = self._create_msg(dedup_key="healthy-target", attempts=0, max_attempts=3)

        func_name = "test_fail_on_commit_target_fn"
        trg_name = "trg_test_deferred_commit_fail"

        with connection.cursor() as cur:
            cur.execute(
                f"""
                CREATE OR REPLACE FUNCTION {func_name}()
                RETURNS trigger AS $$
                BEGIN
                    IF NEW.dedup_key = 'commit-fail-target' AND NEW.status = 'SENT' THEN
                        RAISE EXCEPTION 'Simulated deferred commit-time failure'
                            USING ERRCODE = '23514';
                    END IF;
                    RETURN NULL;
                END;
                $$ LANGUAGE plpgsql;
                """
            )
            cur.execute(
                f"""
                DROP TRIGGER IF EXISTS {trg_name} ON idempotency_outboxmessage;
                CREATE CONSTRAINT TRIGGER {trg_name}
                AFTER UPDATE ON idempotency_outboxmessage
                DEFERRABLE INITIALLY DEFERRED
                FOR EACH ROW
                EXECUTE FUNCTION {func_name}();
                """
            )

        try:
            processed = self.cmd.process_batch(50)
        finally:
            self._drop_trigger(func_name, trg_name)

        self.assertEqual(processed, 1)
        self.assertTrue(connection.is_usable())

        # M1 rolled back completely at COMMIT time
        m1.refresh_from_db()
        self.assertEqual(m1.status, "PENDING")
        self.assertEqual(m1.attempts, 0)
        self.assertIsNone(m1.sent_at)
        self.assertEqual(m1.last_error, "")

        # M2 processed and committed SENT
        m2.refresh_from_db()
        self.assertEqual(m2.status, "SENT")
        self.assertEqual(m2.attempts, 1)
