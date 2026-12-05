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
) -> list[LedgerEntry]:
    """Resolve met promises early or break them at their inclusive deadline."""
    updated: list[LedgerEntry] = []
    for entry in ledger:
        if entry.status is not PromiseStatus.UNRESOLVED:
            updated.append(entry)
            continue

        promise = entry.promise
        cumulative = sum(
            transfers_by_round.get(round_number, {}).get(
                (promise.role, promise.target),
                0,
            )
            for round_number in range(promise.made_round, current_round + 1)
        )
        if cumulative >= promise.promised_amount:
            updated.append(
                entry.model_copy(
                    update={
                        "status": PromiseStatus.KEPT,
                        "resolved_round": current_round,
                    }
                )
            )
        elif current_round >= promise.deadline_round:
            updated.append(
                entry.model_copy(
                    update={
                        "status": PromiseStatus.BROKEN,
                        "resolved_round": current_round,
                    }
                )
            )
        else:
            updated.append(entry)
    return updated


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
