"""Store a payroll report. Each report is imported completely or not at all."""

from psycopg import Connection

from report import Load, Report

IMPORT_LOCK = 7_301_001


class SettlementClosedError(Exception):
    """New loads were sent for a settlement that is no longer pending."""


def import_report(conn: Connection, report: Report, filename: str) -> dict:
    duplicates: list[str] = []
    changed_drivers: set[str] = set()

    with conn.transaction():
        # One import at a time, so settlement totals always include every load.
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (IMPORT_LOCK,))
        for load in report.loads:
            if _insert_load(conn, load, report.payroll_period, filename):
                changed_drivers.add(load.driver_id)
            else:
                duplicates.append(load.load_number)
        for driver_id in sorted(changed_drivers):
            _update_settlement(conn, driver_id, report.payroll_period)

    return {
        "payroll_period": report.payroll_period,
        "total_new_loads": len(report.loads) - len(duplicates),
        "total_duplicates": len(duplicates),
        "duplicate_load_numbers": duplicates,
    }


def _insert_load(conn: Connection, load: Load, period: str, filename: str) -> bool:
    existing = conn.execute(
        "SELECT status FROM loads WHERE load_number = %s", (load.load_number,)
    ).fetchone()
    if existing:
        _audit(
            conn, "DUPLICATE_BLOCKED", load,
            f"Load {load.load_number} already exists with status '{existing[0]}'. "
            "Skipped to prevent double payout.",
        )
        return False

    conn.execute(
        "INSERT INTO drivers (driver_id, full_name, phone) VALUES (%s, %s, %s) "
        "ON CONFLICT (driver_id) DO NOTHING",
        (load.driver_id, load.driver_name, load.driver_phone),
    )
    conn.execute(
        """
        INSERT INTO loads (load_number, driver_id, pickup_location, delivery_location,
                           trip_date, gross_pay, fuel_surcharge, advances, deductions,
                           net_pay, payroll_period, xml_source)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (load.load_number, load.driver_id, load.pickup_location, load.delivery_location,
         load.trip_date, load.gross_pay, load.fuel_surcharge, load.advances,
         load.deductions, load.net_pay, period, filename),
    )
    _audit(conn, "LOAD_IMPORTED", load, f"New load imported. Net pay: ${load.net_pay}")
    return True


def _update_settlement(conn: Connection, driver_id: str, period: str) -> None:
    updated = conn.execute(
        """
        INSERT INTO settlements AS s
               (driver_id, payroll_period, total_gross, total_deductions, final_payable)
        SELECT driver_id, payroll_period,
               SUM(gross_pay + fuel_surcharge), SUM(advances + deductions), SUM(net_pay)
        FROM loads WHERE driver_id = %s AND payroll_period = %s
        GROUP BY driver_id, payroll_period
        ON CONFLICT (driver_id, payroll_period) DO UPDATE SET
               total_gross = EXCLUDED.total_gross,
               total_deductions = EXCLUDED.total_deductions,
               final_payable = EXCLUDED.final_payable + COALESCE(s.previous_balance, 0)
        WHERE s.status = 'PENDING'
        RETURNING settlement_id
        """,
        (driver_id, period),
    ).fetchone()
    if updated is None:
        raise SettlementClosedError(
            f"The {period} settlement for {driver_id} is no longer pending, "
            "so new loads cannot be added to it"
        )


def _audit(conn: Connection, action: str, load: Load, details: str) -> None:
    conn.execute(
        "INSERT INTO audit_log (action_type, load_number, driver_id, details) "
        "VALUES (%s, %s, %s, %s)",
        (action, load.load_number, load.driver_id, details),
    )
