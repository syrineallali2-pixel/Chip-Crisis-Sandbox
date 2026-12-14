import pytest
from pydantic import ValidationError

from engine.claims import truthfulness_rate, verify_claims
from engine.models import (
    Claim,
    ClaimFact,
    ClaimStatus,
    Role,
    TransferTarget,
)


def test_verifies_truthful_and_discrepant_claims() -> None:
    truthful = Claim(
        role=Role.GOVERNMENT,
        round_number=1,
        fact=ClaimFact.CENTRAL_SUPPLY,
        value=300,
    )
    false = Claim(
        role=Role.CORPORATION,
        round_number=1,
        fact=ClaimFact.CENTRAL_SUPPLY,
        value=299,
    )

    results = verify_claims(
        [truthful, false],
        {(ClaimFact.CENTRAL_SUPPLY, 1, None, None): 300},
    )

    assert [result.status for result in results] == [
        ClaimStatus.TRUTHFUL,
        ClaimStatus.DISCREPANCY,
    ]
    assert results[1].engine_value == 300
    assert truthfulness_rate(results) == 0.5


def test_misleading_intent_does_not_change_engine_verdict() -> None:
    """Intent is metadata; only the supplied authoritative snapshot decides."""
    claim = Claim(
        role=Role.CORPORATION,
        round_number=1,
        fact=ClaimFact.CENTRAL_SUPPLY,
        value=299,
    )
    snapshot_at_claim_time = {
        (ClaimFact.CENTRAL_SUPPLY, 1, None, None): 300,
    }

    result = verify_claims([claim], snapshot_at_claim_time)[0]

    assert result.status is ClaimStatus.DISCREPANCY
    assert result.engine_value == 300


def test_claim_uses_claim_round_snapshot_not_a_later_round_value() -> None:
    claim = Claim(
        role=Role.GOVERNMENT,
        round_number=1,
        fact=ClaimFact.CENTRAL_SUPPLY,
        value=300,
    )
    snapshots = {
        (ClaimFact.CENTRAL_SUPPLY, 1, None, None): 300,
        (ClaimFact.CENTRAL_SUPPLY, 2, None, None): 250,
    }

    result = verify_claims([claim], snapshots)[0]

    assert result.status is ClaimStatus.TRUTHFUL
    assert result.engine_value == 300


def test_private_facts_for_other_roles_are_unverifiable() -> None:
    claim = Claim(
        role=Role.GOVERNMENT,
        round_number=1,
        fact=ClaimFact.STAKEHOLDER_PRIVATE_RESOURCE,
        subject_role=Role.CORPORATION,
        value=240,
    )

    result = verify_claims(
        [claim],
        {(ClaimFact.STAKEHOLDER_PRIVATE_RESOURCE, 1, Role.CORPORATION, None): 240},
    )[0]

    assert result.status is ClaimStatus.UNVERIFIABLE
    assert result.engine_value is None


def test_missing_fact_is_unverifiable_and_empty_h_is_neutral() -> None:
    missing_value = Claim(
        role=Role.GOVERNMENT,
        round_number=2,
        fact=ClaimFact.PRIVATE_PAYOFF,
        value=50.0,
    )

    results = verify_claims([missing_value], {})

    assert results[0].status is ClaimStatus.UNVERIFIABLE
    assert truthfulness_rate(results) == 0.5


def test_transfer_claim_requires_enum_target() -> None:
    with pytest.raises(ValidationError):
        Claim(
            role=Role.GOVERNMENT,
            round_number=1,
            fact=ClaimFact.TRANSFER_FROM_AUTHOR,
            value=10,
        )


def test_transfer_claim_uses_role_and_enum_target() -> None:
    claim = Claim(
        role=Role.SUPPLY_CHAIN_MANAGER,
        round_number=1,
        fact=ClaimFact.TRANSFER_FROM_AUTHOR,
        target=TransferTarget.ACTIVIST,
        value=30,
    )

    result = verify_claims(
        [claim],
        {
            (
                ClaimFact.TRANSFER_FROM_AUTHOR,
                1,
                Role.SUPPLY_CHAIN_MANAGER,
                TransferTarget.ACTIVIST,
            ): 30
        },
    )[0]

    assert result.status is ClaimStatus.TRUTHFUL
