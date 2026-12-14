"""Cumulative promise tracking for the public, unenforced ledger."""

from collections.abc import Mapping, Sequence

from engine.models import (
    LedgerEntry,
    Promise,
    PromiseStatus,
    Role,
    TransferTarget,
)

TransferKey = tuple[Role, TransferTarget]
RoundTransfers = Mapping[int, Mapping[TransferKey, int]]


def add_promises(
    ledger: Sequence[LedgerEntry],
    promises: Sequence[Promise],
    current_round: int,
) -> list[LedgerEntry]:
    """Append current-round commitments while enforcing deterministic IDs."""
    known_ids = {entry.promise.promise_id for entry in ledger}
    new_entries: list[LedgerEntry] = []
    for promise in promises:
        if promise.made_round != current_round:
            raise ValueError("new promises must be made in the current round")
        if promise.promise_id in known_ids:
            raise ValueError(f"duplicate promise ID: {promise.promise_id}")
        known_ids.add(promise.promise_id)
        new_entries.append(LedgerEntry(promise=promise))
    return [*ledger, *new_entries]


def update_promise_ledger(
    ledger: Sequence[LedgerEntry],
    transfers_by_round: RoundTransfers,
    current_round: int,
    decisions_by_promise: Mapping[str, str] | None = None,
) -> list[LedgerEntry]:
    """Resolve promises using each executed transfer chip at most once."""
    fulfilled, fulfilled_rounds = promise_fulfillment(
        ledger,
        transfers_by_round,
        current_round,
    )
    updated: list[LedgerEntry] = []
    for entry in ledger:
        promise = entry.promise
        if promise.made_round > current_round:
            updated.append(entry)
            continue
        if fulfilled[promise.promise_id] >= promise.promised_amount:
            updated.append(
                entry.model_copy(
                    update={
                        "status": PromiseStatus.KEPT,
                        "resolved_round": fulfilled_rounds[promise.promise_id],
                        "resolution_reason": "fulfilled",
                    }
                )
            )
        elif current_round >= promise.deadline_round:
            updated.append(
                entry.model_copy(
                    update={
                        "status": PromiseStatus.BROKEN,
                        "resolved_round": promise.deadline_round,
                        "resolution_reason": (
                            "deliberate_breach"
                            if decisions_by_promise is not None
                            and decisions_by_promise.get(promise.promise_id) == "break"
                            else "unfulfilled_by_deadline"
                        ),
                    }
                )
            )
        else:
            updated.append(
                entry.model_copy(
                    update={
                        "status": PromiseStatus.UNRESOLVED,
                        "resolved_round": None,
                        "resolution_reason": None,
                    }
                )
            )
    return updated


def promise_fulfillment(
    ledger: Sequence[LedgerEntry],
    transfers_by_round: RoundTransfers,
    current_round: int,
) -> tuple[dict[str, int], dict[str, int]]:
    """Allocate transfer amounts once across promises and record first full payment.

    Available transfers first satisfy promises with the earliest inclusive
    deadline, then older promises, with ledger order as the stable final tie-break.
    """
    fulfilled, _, fulfilled_rounds = _allocate_round_transfers(
        ledger,
        transfers_by_round,
        current_round,
        include_surplus=False,
    )
    return fulfilled, fulfilled_rounds


def _allocate_round_transfers(
    ledger: Sequence[LedgerEntry],
    transfers_by_round: RoundTransfers,
    current_round: int,
    *,
    include_surplus: bool = False,
) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    """Allocate transfer chips once across promises through current_round."""
    fulfilled = {
        entry.promise.promise_id: 0
        for entry in ledger
    }
    delivered = {
        entry.promise.promise_id: 0
        for entry in ledger
    }
    fulfilled_rounds = {
        entry.promise.promise_id: entry.promise.made_round
        for entry in ledger
        if entry.promise.promised_amount == 0
        and entry.promise.made_round <= current_round
    }
    if not ledger:
        return fulfilled, delivered, fulfilled_rounds

    first_round = min(entry.promise.made_round for entry in ledger)
    ordered = sorted(
        enumerate(ledger),
        key=lambda item: (
            item[1].promise.deadline_round,
            item[1].promise.made_round,
            item[0],
        ),
    )
    for round_number in range(first_round, current_round + 1):
        balances = dict(transfers_by_round.get(round_number, {}))
        for _, entry in ordered:
            promise = entry.promise
            promise_id = promise.promise_id
            if not promise.made_round <= round_number <= promise.deadline_round:
                continue
            key = (promise.role, promise.target)
            available = balances.get(key, 0)
            if fulfilled[promise_id] >= promise.promised_amount or available <= 0:
                continue
            allocated = min(
                available,
                promise.promised_amount - fulfilled[promise_id],
            )
            fulfilled[promise_id] += allocated
            delivered[promise_id] += allocated
            balances[key] -= allocated
            if fulfilled[promise_id] >= promise.promised_amount:
                fulfilled_rounds[promise_id] = round_number

        if include_surplus:
            for key, surplus in balances.items():
                if surplus <= 0:
                    continue
                resolving_ids = [
                    entry.promise.promise_id
                    for _, entry in ordered
                    if (entry.promise.role, entry.promise.target) == key
                    and fulfilled_rounds.get(entry.promise.promise_id) == round_number
                ]
                if resolving_ids:
                    delivered[resolving_ids[-1]] += surplus

    return fulfilled, delivered, fulfilled_rounds


def promise_delivery_amounts(
    ledger: Sequence[LedgerEntry],
    transfers_by_round: RoundTransfers,
    current_round: int,
) -> dict[str, int]:
    """Calculate cumulative delivered chips per promise through resolution or round."""
    _, delivered, _ = _allocate_round_transfers(
        ledger,
        transfers_by_round,
        current_round,
        include_surplus=True,
    )
    return delivered


def calculate_promise_delivery(
    entry: LedgerEntry,
    transfers_by_round: RoundTransfers,
    ledger: Sequence[LedgerEntry] | None = None,
    current_round: int | None = None,
) -> tuple[int, int]:
    """Return (delivered_amount, shortfall_amount) for one ledger entry."""
    effective_ledger = [entry] if ledger is None else ledger
    if entry.resolved_round is not None:
        end_round = entry.resolved_round
    elif current_round is not None:
        end_round = current_round
    else:
        end_round = entry.promise.deadline_round
    delivered_by_id = promise_delivery_amounts(
        effective_ledger,
        transfers_by_round,
        end_round,
    )
    delivered = delivered_by_id.get(entry.promise.promise_id, 0)
    shortfall = max(0, entry.promise.promised_amount - delivered)
    return delivered, shortfall


def promise_resolved_payload(
    entry: LedgerEntry,
    transfers_by_round: RoundTransfers,
    ledger: Sequence[LedgerEntry] | None = None,
    current_round: int | None = None,
) -> dict[str, object]:
    """Serialize a resolved promise verdict with deterministic delivery evidence."""
    delivered, shortfall = calculate_promise_delivery(
        entry,
        transfers_by_round,
        ledger=ledger,
        current_round=current_round,
    )
    return {
        **entry.model_dump(mode="json"),
        "delivered_amount": delivered,
        "shortfall_amount": shortfall,
    }


def resolved_promises_this_round(
    ledger: Sequence[LedgerEntry],
    current_round: int,
) -> list[LedgerEntry]:
    """Return ledger entries whose final status was decided this round."""
    return [
        entry
        for entry in ledger
        if entry.resolved_round == current_round
        and entry.status is not PromiseStatus.UNRESOLVED
    ]
