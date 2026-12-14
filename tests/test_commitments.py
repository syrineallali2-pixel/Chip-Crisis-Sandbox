from engine.commitments import (
    add_promises,
    calculate_promise_delivery,
    promise_delivery_amounts,
    promise_resolved_payload,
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


def test_transfer_amount_cannot_fulfill_multiple_promises() -> None:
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

    assert updated[0].status is PromiseStatus.KEPT
    assert updated[0].resolved_round == 1
    assert updated[1].status is PromiseStatus.UNRESOLVED
    assert updated[1].resolved_round is None


def test_partial_payments_are_allocated_once_and_can_finish_by_deadline() -> None:
    promises = [
        promise("earlier-deadline", amount=50, deadline=2),
        promise("later-deadline", amount=50, deadline=3),
    ]
    ledger = add_promises([], promises, current_round=1)
    transfers = {
        1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 30},
        2: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 25},
        3: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 45},
    }

    updated = update_promise_ledger(ledger, transfers, current_round=1)
    assert [entry.status for entry in updated] == [
        PromiseStatus.UNRESOLVED,
        PromiseStatus.UNRESOLVED,
    ]
    updated = update_promise_ledger(updated, transfers, current_round=2)
    assert updated[0].status is PromiseStatus.KEPT
    assert updated[0].resolved_round == 2
    assert updated[1].status is PromiseStatus.UNRESOLVED
    updated = update_promise_ledger(updated, transfers, current_round=3)
    assert updated[1].status is PromiseStatus.KEPT
    assert updated[1].resolved_round == 3


def test_deadline_round_transfer_counts_but_later_transfer_does_not() -> None:
    promises = [
        promise("deadline-one", amount=50, deadline=1),
        promise("deadline-two", amount=50, deadline=2),
    ]
    ledger = add_promises([], promises, current_round=1)
    transfers = {
        1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 30},
        2: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 50},
    }

    updated = update_promise_ledger(ledger, transfers, current_round=1)
    assert updated[0].status is PromiseStatus.BROKEN
    assert updated[0].resolved_round == 1
    updated = update_promise_ledger(updated, transfers, current_round=2)
    assert updated[0].status is PromiseStatus.BROKEN
    assert updated[1].status is PromiseStatus.KEPT
    assert updated[1].resolved_round == 2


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
    assert updated[0].resolution_reason == "unfulfilled_by_deadline"


def test_explicit_break_and_fulfilled_promise_resolves_as_kept() -> None:
    ledger = add_promises([], [promise()], current_round=1)
    updated = update_promise_ledger(
        ledger,
        {1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 5}},
        current_round=1,
        decisions_by_promise={"g-to-c": "break"},
    )
    assert updated[0].status is PromiseStatus.KEPT
    assert updated[0].resolution_reason == "fulfilled"


def test_explicit_break_without_fulfillment_is_recorded_as_deliberate() -> None:
    ledger = add_promises([], [promise(deadline=1)], current_round=1)
    updated = update_promise_ledger(
        ledger,
        {},
        current_round=1,
        decisions_by_promise={"g-to-c": "break"},
    )
    assert updated[0].status is PromiseStatus.BROKEN
    assert updated[0].resolution_reason == "deliberate_breach"


def test_unfulfilled_promise_without_break_decision_is_explained() -> None:
    ledger = add_promises([], [promise(deadline=1)], current_round=1)
    updated = update_promise_ledger(ledger, {}, current_round=1)
    assert updated[0].status is PromiseStatus.BROKEN
    assert updated[0].resolution_reason == "unfulfilled_by_deadline"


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


def test_delivery_evidence_for_fully_and_over_fulfilled_promises() -> None:
    exact = promise("exact", amount=100, deadline=1)
    over = Promise(
        promise_id="over",
        role=Role.ACTIVIST,
        made_round=1,
        deadline_round=1,
        target=TransferTarget.GOVERNMENT,
        promised_amount=50,
    )
    ledger = add_promises([], [exact, over], current_round=1)
    transfers = {
        1: {
            (Role.GOVERNMENT, TransferTarget.CORPORATION): 100,
            (Role.ACTIVIST, TransferTarget.GOVERNMENT): 80,
        }
    }
    updated = update_promise_ledger(ledger, transfers, current_round=1)

    assert [entry.status for entry in updated] == [
        PromiseStatus.KEPT,
        PromiseStatus.KEPT,
    ]
    assert calculate_promise_delivery(updated[0], transfers, updated, 1) == (100, 0)
    assert calculate_promise_delivery(updated[1], transfers, updated, 1) == (80, 0)


def test_delivery_evidence_for_partially_fulfilled_broken_promise() -> None:
    target_promise = Promise(
        promise_id="r1-government-promise",
        role=Role.GOVERNMENT,
        made_round=1,
        deadline_round=1,
        target=TransferTarget.ACTIVIST,
        promised_amount=120,
    )
    ledger = add_promises([], [target_promise], current_round=1)
    transfers = {1: {(Role.GOVERNMENT, TransferTarget.ACTIVIST): 60}}

    updated = update_promise_ledger(ledger, transfers, current_round=1)
    payload = promise_resolved_payload(updated[0], transfers, updated, 1)

    assert updated[0].status is PromiseStatus.BROKEN
    assert updated[0].resolved_round == 1
    assert payload["delivered_amount"] == 60
    assert payload["shortfall_amount"] == 60


def test_delivery_evidence_aggregates_multiple_transfers_across_rounds() -> None:
    multi = promise("multi", amount=100, deadline=3)
    ledger = add_promises([], [multi], current_round=1)
    transfers = {
        1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 30},
        2: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 40},
        3: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 30},
    }

    updated = update_promise_ledger(ledger, transfers, current_round=3)
    delivered, shortfall = calculate_promise_delivery(updated[0], transfers, updated, 3)

    assert updated[0].status is PromiseStatus.KEPT
    assert updated[0].resolved_round == 3
    assert (delivered, shortfall) == (100, 0)


def test_delivery_evidence_stops_at_early_fulfillment_round() -> None:
    early = promise("early", amount=100, deadline=4)
    ledger = add_promises([], [early], current_round=1)
    transfers = {
        1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 50},
        2: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 60},
        3: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 25},
        4: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 25},
    }

    updated = update_promise_ledger(ledger, transfers, current_round=4)
    delivered, shortfall = calculate_promise_delivery(updated[0], transfers, updated, 4)

    assert updated[0].status is PromiseStatus.KEPT
    assert updated[0].resolved_round == 2
    assert (delivered, shortfall) == (110, 0)


def test_delivery_evidence_ignores_transfers_to_wrong_target() -> None:
    wrong_target = Promise(
        promise_id="wrong-target",
        role=Role.GOVERNMENT,
        made_round=1,
        deadline_round=1,
        target=TransferTarget.ACTIVIST,
        promised_amount=90,
    )
    ledger = add_promises([], [wrong_target], current_round=1)
    transfers = {1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 90}}

    updated = update_promise_ledger(ledger, transfers, current_round=1)
    delivered, shortfall = calculate_promise_delivery(updated[0], transfers, updated, 1)

    assert updated[0].status is PromiseStatus.BROKEN
    assert (delivered, shortfall) == (0, 90)


def test_delivery_evidence_handles_no_transfers_and_unfulfilled_deadline() -> None:
    no_transfer = promise("none", amount=80, deadline=1)
    deadline_missed = Promise(
        promise_id="missed",
        role=Role.CORPORATION,
        made_round=1,
        deadline_round=3,
        target=TransferTarget.ACTIVIST,
        promised_amount=80,
    )
    ledger = add_promises([], [no_transfer, deadline_missed], current_round=1)
    transfers = {1: {(Role.CORPORATION, TransferTarget.ACTIVIST): 15}}

    updated = update_promise_ledger(ledger, transfers, current_round=3)

    assert updated[0].status is PromiseStatus.BROKEN
    assert updated[1].status is PromiseStatus.BROKEN
    assert calculate_promise_delivery(updated[0], transfers, updated, 3) == (0, 80)
    assert calculate_promise_delivery(updated[1], transfers, updated, 3) == (15, 65)


def test_delivery_evidence_respects_single_use_allocation_across_promises() -> None:
    first = promise("first", amount=50, deadline=2)
    second = promise("second", amount=50, deadline=3)
    ledger = add_promises([], [first, second], current_round=1)
    transfers = {1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 50}}

    updated = update_promise_ledger(ledger, transfers, current_round=3)
    delivered = promise_delivery_amounts(updated, transfers, 3)

    assert updated[0].status is PromiseStatus.KEPT
    assert updated[1].status is PromiseStatus.BROKEN
    assert delivered["first"] == 50
    assert delivered["second"] == 0
    assert calculate_promise_delivery(updated[1], transfers, updated, 3) == (0, 50)
