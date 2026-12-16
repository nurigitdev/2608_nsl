from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Iterable, Mapping, NewType


class Presence(StrEnum):
    PRESENT = "PRESENT"
    EMPTY = "EMPTY"


class Completeness(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"


class CheckStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"


class ExecutionStatus(StrEnum):
    CREATED = "CREATED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    TOOL_ERROR = "TOOL_ERROR"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    CANCELLED = "CANCELLED"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"


class ToolCapability(StrEnum):
    READ = "READ"
    WRITE = "WRITE"
    TRANSACTION = "TRANSACTION"


class RiskLevel(StrEnum):
    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"
    R4 = "R4"
    R5 = "R5"


class ApprovalStatus(StrEnum):
    NOT_REQUESTED = "NOT_REQUESTED"
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class ApprovalDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ApprovalEvidenceValidation(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"
    EXPIRED = "EXPIRED"
    INTENT_MISMATCH = "INTENT_MISMATCH"
    PAYLOAD_MISMATCH = "PAYLOAD_MISMATCH"
    BUSINESS_OPERATION_MISMATCH = "BUSINESS_OPERATION_MISMATCH"
    APPROVAL_REQUEST_MISMATCH = "APPROVAL_REQUEST_MISMATCH"


class PreWriteEligibility(StrEnum):
    ALLOWED = "ALLOWED"
    BLOCKED = "BLOCKED"
    REQUIRES_APPROVAL = "REQUIRES_APPROVAL"


class CommitState(StrEnum):
    COMMITTED = "COMMITTED"
    NOT_COMMITTED = "NOT_COMMITTED"
    UNKNOWN_COMMIT_STATE = "UNKNOWN_COMMIT_STATE"


class VerificationStatus(StrEnum):
    NOT_REQUESTED = "NOT_REQUESTED"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


BusinessOperationId = NewType("BusinessOperationId", str)
ApprovalRequestId = NewType("ApprovalRequestId", str)
IdempotencyKey = NewType("IdempotencyKey", str)
PayloadHash = NewType("PayloadHash", str)


class DataClassification(StrEnum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    CONFIDENTIAL = "CONFIDENTIAL"
    RESTRICTED = "RESTRICTED"


_CLASSIFICATION_RANK = {
    DataClassification.PUBLIC: 0,
    DataClassification.INTERNAL: 1,
    DataClassification.CONFIDENTIAL: 2,
    DataClassification.RESTRICTED: 3,
}


class MoneyError(ValueError):
    """Base class for expected, user-safe Money semantic failures."""


class MoneyValidationError(MoneyError):
    pass


class CurrencyMismatchError(MoneyError):
    pass


def _require_currency_code(currency: str) -> None:
    valid = (
        isinstance(currency, str)
        and len(currency) == 3
        and currency.isascii()
        and currency.isalpha()
        and currency.isupper()
    )
    if not valid:
        raise MoneyValidationError(
            "currency must be a 3-letter uppercase ISO 4217 code"
        )


def highest_classification(
    *values: DataClassification,
) -> DataClassification:
    return max(values, key=_CLASSIFICATION_RANK.__getitem__)


def classification_allows(
    actual: DataClassification,
    maximum: DataClassification,
) -> bool:
    return _CLASSIFICATION_RANK[actual] <= _CLASSIFICATION_RANK[maximum]


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Decimal) or not self.amount.is_finite():
            raise MoneyValidationError("Money amount must be a finite Decimal")
        if not self.currency:
            raise MoneyValidationError("currency is required")
        _require_currency_code(self.currency)

    def _require_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise CurrencyMismatchError(
                f"currency mismatch: {self.currency} != {other.currency}"
            )

    def __add__(self, other: Money) -> Money:
        self._require_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._require_currency(other)
        return Money(self.amount - other.amount, self.currency)

    def __le__(self, other: Money) -> bool:
        self._require_currency(other)
        return self.amount <= other.amount

    def __lt__(self, other: Money) -> bool:
        self._require_currency(other)
        return self.amount < other.amount


def sum_money(values: Iterable[Money], currency: str) -> Money:
    total = Money(Decimal("0"), currency)
    for value in values:
        if not isinstance(value, Money):
            raise MoneyValidationError("Money sum requires Money values")
        total = total + value
    return total


@dataclass(frozen=True, slots=True)
class TypeRef:
    kind: str
    name: str | None = None
    currency: str | None = None
    item: TypeRef | None = None
    fields: tuple[tuple[str, TypeRef], ...] = ()
    enum_values: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind == "money":
            _require_currency_code(self.currency)

    def field(self, name: str) -> TypeRef:
        for field_name, field_type in self.fields:
            if field_name == name:
                return field_type
        raise KeyError(name)

    def to_data(self) -> dict[str, Any]:
        result: dict[str, Any] = {"kind": self.kind}
        if self.name is not None:
            result["name"] = self.name
        if self.currency is not None:
            result["currency"] = self.currency
        if self.item is not None:
            result["item"] = self.item.to_data()
        if self.fields:
            result["fields"] = [
                {"name": name, "type": field_type.to_data()}
                for name, field_type in self.fields
            ]
        if self.enum_values:
            result["values"] = list(self.enum_values)
        return result

    @classmethod
    def from_data(cls, data: dict[str, Any]) -> TypeRef:
        return cls(
            kind=data["kind"],
            name=data.get("name"),
            currency=data.get("currency"),
            item=cls.from_data(data["item"]) if "item" in data else None,
            fields=tuple(
                (field["name"], cls.from_data(field["type"]))
                for field in data.get("fields", [])
            ),
            enum_values=tuple(data.get("values", [])),
        )


def primitive(name: str) -> TypeRef:
    return TypeRef(kind="primitive", name=name)


def domain(name: str) -> TypeRef:
    return TypeRef(kind="domain", name=name)


def money_type(currency: str) -> TypeRef:
    _require_currency_code(currency)
    return TypeRef(kind="money", currency=currency)


def list_type(item: TypeRef) -> TypeRef:
    return TypeRef(kind="list", item=item)


def record_type(name: str, **fields: TypeRef) -> TypeRef:
    return TypeRef(kind="record", name=name, fields=tuple(fields.items()))


def enum_type(name: str, *values: str) -> TypeRef:
    return TypeRef(kind="enum", name=name, enum_values=tuple(values))


BOOL = primitive("Bool")
INT = primitive("Int")
STRING = primitive("String")
DECIMAL = primitive("Decimal")
DATE = primitive("Date")
DATETIME = primitive("DateTime")
YEAR = primitive("Year")
CHECK_STATUS = enum_type("CheckStatus", "PASS", "FAIL", "UNKNOWN")
CHECK_RESULT = record_type("CheckResult", status=CHECK_STATUS)


@dataclass(frozen=True, slots=True)
class ValueEnvelope:
    value: Any
    type_info: TypeRef
    presence: Presence
    completeness: Completeness
    classification: DataClassification
    provenance_refs: tuple[str, ...] = ()

    @classmethod
    def complete(
        cls,
        value: Any,
        type_info: TypeRef,
        classification: DataClassification = DataClassification.INTERNAL,
        provenance_refs: tuple[str, ...] = (),
    ) -> ValueEnvelope:
        is_empty = value is None or value == [] or value == {}
        return cls(
            value=value,
            type_info=type_info,
            presence=Presence.EMPTY if is_empty else Presence.PRESENT,
            completeness=Completeness.COMPLETE,
            classification=classification,
            provenance_refs=provenance_refs,
        )


def value_conforms_to_type(value: Any, type_info: TypeRef) -> bool:
    """Check closed NSL values without recursive calls or a new depth policy."""
    frames = [(iter(((value, type_info),)), None)]
    active: set[tuple[int, int]] = set()
    while frames:
        children, identity = frames[-1]
        try:
            item, declared = next(children)
        except StopIteration:
            frames.pop()
            if identity is not None:
                active.remove(identity)
            continue
        if not isinstance(declared, TypeRef):
            return False
        if declared.kind == "primitive":
            expected = {
                "Bool": bool, "Date": date, "DateTime": datetime,
                "Decimal": Decimal, "Int": int, "String": str, "Year": int,
            }.get(declared.name)
            if expected is None:
                return False
            if declared.name in {"Bool", "Date", "Int", "Year"}:
                valid = type(item) is expected
            elif declared.name == "Decimal":
                valid = isinstance(item, Decimal) and Decimal.is_finite(item)
            else:
                valid = isinstance(item, expected)
        elif declared.kind == "domain":
            valid = isinstance(item, str)
        elif declared.kind == "enum":
            valid = isinstance(item, str) and item in declared.enum_values
        elif declared.kind == "money":
            valid = (
                isinstance(item, Money)
                and item.currency == declared.currency
                and isinstance(item.amount, Decimal)
                and Decimal.is_finite(item.amount)
            )
        elif declared.kind in {"list", "record"}:
            if declared.kind == "list":
                if not isinstance(item, list) or not isinstance(declared.item, TypeRef):
                    return False
                pairs = map(lambda child, expected=declared.item: (child, expected), item)
            else:
                expected_fields = dict(declared.fields)
                if (
                    not isinstance(item, Mapping)
                    or len(expected_fields) != len(declared.fields)
                    or set(item) != set(expected_fields)
                ):
                    return False
                pairs = zip(map(item.__getitem__, expected_fields), expected_fields.values())
            identity = (id(item), id(declared))
            if identity in active:
                return False
            active.add(identity)
            frames.append((iter(pairs), identity))
            continue
        else:
            return False
        if not valid:
            return False
    return True


def encode_value(value: Any) -> Any:
    if isinstance(value, Money):
        return {
            "$type": "Money",
            "amount": format(value.amount, "f"),
            "currency": value.currency,
        }
    if isinstance(value, Decimal):
        return {"$type": "Decimal", "value": format(value, "f")}
    if isinstance(value, datetime):
        return {"$type": "DateTime", "value": value.isoformat()}
    if isinstance(value, date):
        return {"$type": "Date", "value": value.isoformat()}
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, dict):
        return {key: encode_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode_value(item) for item in value]
    return value


def decode_value(value: Any) -> Any:
    if isinstance(value, dict) and value.get("$type") == "Money":
        return Money(
            _decode_decimal_string(value.get("amount"), "Money amount"),
            value.get("currency"),
        )
    if isinstance(value, dict) and value.get("$type") == "Decimal":
        return _decode_decimal_string(value.get("value"), "Decimal value")
    if isinstance(value, dict) and value.get("$type") == "DateTime":
        return _decode_iso_value(value.get("value"), "DateTime", datetime.fromisoformat)
    if isinstance(value, dict) and value.get("$type") == "Date":
        return _decode_iso_value(value.get("value"), "Date", date.fromisoformat)
    if isinstance(value, dict):
        return {key: decode_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [decode_value(item) for item in value]
    return value


def _decode_decimal_string(value: Any, label: str) -> Decimal:
    if not isinstance(value, str):
        raise ValueError(f"encoded {label} must be a decimal string")
    try:
        return Decimal(value)
    except InvalidOperation as error:
        raise ValueError(
            f"encoded {label} must be a decimal string"
        ) from error


def _decode_iso_value(value: Any, label: str, parser: Any) -> date | datetime:
    if not isinstance(value, str):
        raise ValueError(f"encoded {label} must be an ISO string")
    try:
        return parser(value)
    except ValueError as error:
        raise ValueError(f"encoded {label} must be an ISO string") from error
