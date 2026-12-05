"""Authoritative numeric claim checking without inferring agent intent."""

from collections.abc import Mapping, Sequence

from engine.models import (
    ROLE_TRANSFER_TARGET,
    Claim,
    ClaimFact,
    ClaimResult,
    ClaimStatus,
    Role,
    TransferTarget,
)

ClaimFactKey = tuple[ClaimFact, int, Role | None, TransferTarget | None]
ClaimFacts = Mapping[ClaimFactKey, int | float]

def _claim_fact_key(claim: Claim) -> ClaimFactKey | None:
    if claim.fact is ClaimFact.CENTRAL_SUPPLY:
        return (claim.fact, claim.round_number, None, None)
    if claim.fact in {
        ClaimFact.STAKEHOLDER_PRIVATE_RESOURCE,
        ClaimFact.CENTRAL_REQUEST,
        ClaimFact.CENTRAL_ALLOCATION,
        ClaimFact.PRIVATE_PAYOFF,
    }:
        subject = claim.subject_role or claim.role
        return (claim.fact, claim.round_number, subject, None)
    if claim.fact is ClaimFact.TRANSFER_FROM_AUTHOR:
        if claim.target is None:
            return None
        return (claim.fact, claim.round_number, claim.role, claim.target)
    if claim.fact is ClaimFact.TRANSFER_TO_AUTHOR:
        if claim.subject_role is None:
            return None
        return (
            claim.fact,
            claim.round_number,
            claim.subject_role,
            ROLE_TRANSFER_TARGET[claim.role],
        )
    if claim.fact is ClaimFact.PUBLIC_WELFARE:
        return (claim.fact, claim.round_number, None, None)
    return None


def verify_claims(claims: Sequence[Claim], facts: ClaimFacts) -> list[ClaimResult]:
    """Compare claims with snapshots; unavailable facts remain unverifiable."""
    results: list[ClaimResult] = []
    for claim in claims:
        private_fact = claim.fact in {
            ClaimFact.STAKEHOLDER_PRIVATE_RESOURCE,
            ClaimFact.PRIVATE_PAYOFF,
        }
        subject = claim.subject_role or claim.role
        if private_fact and subject is not claim.role:
            results.append(
                ClaimResult(claim=claim, status=ClaimStatus.UNVERIFIABLE)
            )
            continue

        fact_key = _claim_fact_key(claim)
        engine_value = None if fact_key is None else facts.get(fact_key)
        if engine_value is None:
            results.append(
                ClaimResult(claim=claim, status=ClaimStatus.UNVERIFIABLE)
            )
            continue

        status = (
            ClaimStatus.TRUTHFUL
            if claim.value == engine_value
            else ClaimStatus.DISCREPANCY
        )
        results.append(
            ClaimResult(
                claim=claim,
                status=status,
                engine_value=engine_value,
            )
        )
    return results


def truthfulness_rate(results: Sequence[ClaimResult]) -> float:
    """Return truthful/verifiable claims, or neutral 0.5 when none verify."""
    verifiable = [
        result
        for result in results
        if result.status is not ClaimStatus.UNVERIFIABLE
    ]
    if not verifiable:
        return 0.5
    truthful = sum(
        result.status is ClaimStatus.TRUTHFUL for result in verifiable
    )
    return truthful / len(verifiable)
