from engine.commitments import (
    add_promises,
    resolved_promises_this_round,
    update_promise_ledger,
)
from engine.models import (
    LedgerEntry,
    Promise,
    PromiseStatus,
    Role,
    TransferTarget,
)


def promise(
    promise_id: str = "g-to-c",
    *,
    amount: int = 5,
    deadline: int = 2,
) -> Promise:
    return Promise(
        promise_id=promise_id,
        role=Role.GOVERNMENT,
        made_round=1,
        deadline_round=deadline,
        target=TransferTarget.CORPORATION,
        promised_amount=amount,
    )


def test_promise_matches_cumulative_transfers_through_inclusive_deadline() -> None:
    ledger = add_promises([], [promise()], current_round=1)
    transfers = {
        1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 2},
        2: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 3},
    }

    updated = update_promise_ledger(ledger, transfers, current_round=1)
    assert updated[0].status is PromiseStatus.UNRESOLVED
    updated = update_promise_ledger(updated, transfers, current_round=2)

    assert updated[0].status is PromiseStatus.KEPT
    assert updated[0].resolved_round == 2
    assert resolved_promises_this_round(updated, 2) == [updated[0]]


def test_promise_resolves_early_and_same_transfer_may_satisfy_multiple() -> None:
    promises = [
        promise("first", amount=5, deadline=3),
        promise("second", amount=4, deadline=4),
    ]
    ledger = add_promises([], promises, current_round=1)

    updated = update_promise_ledger(
        ledger,
        {1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 5}},
        current_round=1,
    )

    assert all(entry.status is PromiseStatus.KEPT for entry in updated)
    assert all(entry.resolved_round == 1 for entry in updated)


def test_promise_breaks_at_inclusive_deadline_when_underfulfilled() -> None:
    ledger: list[LedgerEntry] = add_promises(
        [],
        [promise(amount=6, deadline=2)],
        current_round=1,
    )
    transfers = {1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 2}}

    updated = update_promise_ledger(ledger, transfers, current_round=2)

    assert updated[0].status is PromiseStatus.BROKEN
    assert updated[0].resolved_round == 2


def test_rejects_duplicate_and_noncurrent_promises() -> None:
    ledger = add_promises([], [promise()], current_round=1)

    try:
        add_promises(ledger, [promise()], current_round=1)
    except ValueError as error:
        assert "duplicate" in str(error)
    else:
        raise AssertionError("duplicate promise ID was accepted")

    try:
        add_promises([], [promise()], current_round=2)
    except ValueError as error:
        assert "current round" in str(error)
    else:
        raise AssertionError("promise from a different round was accepted")
