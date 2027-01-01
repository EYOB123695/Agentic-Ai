"""Parse and validate DriverPay XML payroll reports."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

MAX_AMOUNT = Decimal("99999999.99")  # NUMERIC(10,2)


class ReportError(ValueError):
    """The report cannot be imported as written."""


@dataclass(frozen=True)
class Load:
    load_number: str
    driver_id: str
    driver_name: str
    driver_phone: str | None
    pickup_location: str | None
    delivery_location: str | None
    trip_date: date | None
    gross_pay: Decimal
    fuel_surcharge: Decimal
    advances: Decimal
    deductions: Decimal

    @property
    def net_pay(self) -> Decimal:
        return self.gross_pay + self.fuel_surcharge - self.advances - self.deductions


@dataclass(frozen=True)
class Report:
    payroll_period: str
    loads: list[Load]


def parse_report(content: bytes) -> Report:
    try:
        root = ElementTree.fromstring(content)
    except (ElementTree.ParseError, DefusedXmlException, LookupError, ValueError) as error:
        raise ReportError(f"Not a valid XML file: {error}") from error
    if root.tag != "PayrollReport":
        raise ReportError(f"Expected <PayrollReport> as the root element, found <{root.tag}>")

    period = _text(root, "PayrollPeriod", 20, "Report", required=True)
    if not re.fullmatch(r"\d{4}-W(0[1-9]|[1-4]\d|5[0-3])", period):
        raise ReportError(f"PayrollPeriod must look like 2026-W45, found '{period}'")

    loads = [_load(node, index) for index, node in enumerate(root.findall("Loads/Load"), 1)]
    if not loads:
        raise ReportError("The report contains no <Load> entries")
    return Report(period, loads)


def _load(node, index: int) -> Load:
    where = f"Load {index}"
    # Upper-case IDs so 'ld-4501' cannot slip past the duplicate check for 'LD-4501'.
    number = _text(node, "LoadNumber", 50, where, required=True).upper()
    where = f"Load {number}"
    load = Load(
        load_number=number,
        driver_id=_text(node, "DriverId", 20, where, required=True).upper(),
        driver_name=_text(node, "DriverName", 100, where, required=True),
        driver_phone=_text(node, "DriverPhone", 20, where),
        pickup_location=_text(node, "PickupLocation", 200, where),
        delivery_location=_text(node, "DeliveryLocation", 200, where),
        trip_date=_date(node, where),
        gross_pay=_amount(node, "GrossPay", where, required=True),
        fuel_surcharge=_amount(node, "FuelSurcharge", where),
        advances=_amount(node, "Advances", where),
        deductions=_amount(node, "Deductions", where),
    )
    if abs(load.net_pay) > MAX_AMOUNT:
        raise ReportError(f"{where}: net pay is too large")
    return load


def _text(node, tag: str, limit: int, where: str, required: bool = False) -> str | None:
    value = (node.findtext(tag) or "").strip()
    if not value:
        if required:
            raise ReportError(f"{where}: <{tag}> is missing")
        return None
    if len(value) > limit:
        raise ReportError(f"{where}: <{tag}> is longer than {limit} characters")
    return value


def _date(node, where: str) -> date | None:
    value = _text(node, "TripDate", 20, where)
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ReportError(f"{where}: <TripDate> must look like 2026-11-04") from error


def _amount(node, tag: str, where: str, required: bool = False) -> Decimal:
    value = _text(node, tag, 30, where, required)
    if value is None:
        return Decimal("0.00")
    try:
        amount = Decimal(value)
    except InvalidOperation as error:
        raise ReportError(f"{where}: <{tag}> is not a number: '{value}'") from error
    if not amount.is_finite() or not 0 <= amount <= MAX_AMOUNT:
        raise ReportError(f"{where}: <{tag}> must be between 0 and {MAX_AMOUNT}")
    rounded = amount.quantize(Decimal("0.01"))
    if rounded != amount:
        raise ReportError(f"{where}: <{tag}> has more than 2 decimal places")
    return rounded
