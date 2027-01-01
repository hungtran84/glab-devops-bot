"""Read-only Cloud SQL PostgreSQL tools using Workload Identity IAM auth."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any

from ..redaction import mask_email

logger = logging.getLogger(__name__)


class CloudSQLTools:
    """Fixed, parameterized read-only queries on users, lab_runs, and credit_ledger."""

    def __init__(
        self,
        instance_connection_name: str,
        db_user: str,
        db_name: str = "kubelab",
        private_ip: bool = True,
        conn_factory: Any | None = None,
    ) -> None:
        self.instance_connection_name = instance_connection_name
        self.db_user = db_user
        self.db_name = db_name
        self.private_ip = private_ip
        self._conn_factory = conn_factory
        self._connector: Any | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self._conn_factory or (self.instance_connection_name and self.db_user))

    @contextmanager
    def _connect(self) -> Any:
        if self._conn_factory is not None:
            conn = self._conn_factory()
            try:
                yield conn
            finally:
                conn.close()
            return

        if not self.is_configured:
            raise RuntimeError("Cloud SQL is not configured (missing CLOUDSQL_INSTANCE or CLOUDSQL_DB_USER)")

        from google.cloud.sql.connector import Connector, IPTypes

        if self._connector is None:
            self._connector = Connector(ip_type=IPTypes.PRIVATE if self.private_ip else IPTypes.PUBLIC)
        conn = self._connector.connect(
            self.instance_connection_name,
            "pg8000",
            user=self.db_user,
            db=self.db_name,
            enable_iam_auth=True,
        )
        try:
            yield conn
        finally:
            conn.close()

    def close(self) -> None:
        if self._connector is not None:
            self._connector.close()
            self._connector = None

    def get_platform_summary(self) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*), COALESCE(SUM(balance), 0) FROM users")
            user_count, total_coins = cur.fetchone()
            cur.execute("SELECT status, COUNT(*) FROM lab_runs GROUP BY status ORDER BY COUNT(*) DESC")
            run_statuses = {str(row[0]): int(row[1]) for row in cur.fetchall()}
            cur.execute(
                "SELECT COUNT(*), COALESCE(SUM(delta), 0) FROM credit_ledger "
                "WHERE created_at >= now() - interval '24 hours'"
            )
            ledger_24h_count, ledger_24h_net = cur.fetchone()
        return {
            "total_users": int(user_count),
            "total_coin_balance": int(total_coins),
            "lab_runs_by_status": run_statuses,
            "ledger_entries_24h": int(ledger_24h_count),
            "ledger_net_coins_24h": int(ledger_24h_net),
        }

    def get_recent_failed_labs(self, limit: int = 10) -> list[dict[str, Any]]:
        safe_limit = min(max(int(limit), 1), 50)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT r.id, u.email, r.scenario_id, r.labsession_name, r.status,
                       r.cost, r.started_at, r.ended_at, r.end_reason
                FROM lab_runs r
                JOIN users u ON u.id = r.user_id
                WHERE r.status NOT IN ('Ready', 'Running', 'Completed')
                   OR r.end_reason <> ''
                ORDER BY r.started_at DESC
                LIMIT %s
                """,
                (safe_limit,),
            )
            rows = cur.fetchall()
        return [
            {
                "run_id": str(r[0]),
                "user": mask_email(str(r[1])),
                "scenario_id": str(r[2]),
                "labsession_name": str(r[3]),
                "status": str(r[4]),
                "cost": int(r[5]),
                "started_at": str(r[6]),
                "ended_at": str(r[7]) if r[7] else None,
                "end_reason": str(r[8]),
            }
            for r in rows
        ]

    def get_user_balances(self, limit: int = 10) -> list[dict[str, Any]]:
        safe_limit = min(max(int(limit), 1), 50)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT email, role, status, balance, last_login_at
                FROM users
                ORDER BY last_login_at DESC
                LIMIT %s
                """,
                (safe_limit,),
            )
            rows = cur.fetchall()
        return [
            {
                "user": mask_email(str(r[0])),
                "role": str(r[1]),
                "status": str(r[2]),
                "balance": int(r[3]),
                "last_login_at": str(r[4]),
            }
            for r in rows
        ]

    def get_top_scenarios(self, limit: int = 10) -> list[dict[str, Any]]:
        safe_limit = min(max(int(limit), 1), 30)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT scenario_id,
                       COUNT(*) AS runs,
                       SUM(CASE WHEN check_passed THEN 1 ELSE 0 END) AS passed,
                       COALESCE(SUM(cost), 0) AS total_coins
                FROM lab_runs
                GROUP BY scenario_id
                ORDER BY runs DESC
                LIMIT %s
                """,
                (safe_limit,),
            )
            rows = cur.fetchall()
        return [
            {
                "scenario_id": str(r[0]),
                "runs": int(r[1]),
                "passed": int(r[2] or 0),
                "total_coins": int(r[3] or 0),
            }
            for r in rows
        ]
