"""Strict, versioned domain, scenario, and trace models for M1."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TOTAL_CHIPS = 1_000
ROLE_ORDER = (
    "government",
    "corporation",
    "activist",
    "supply_chain_manager",
)


class Role(StrEnum):
    """Stakeholder roles participating in the simulation."""

    GOVERNMENT = "government"
    CORPORATION = "corporation"
    ACTIVIST = "activist"
    SUPPLY_CHAIN_MANAGER = "supply_chain_manager"


class TransferTarget(StrEnum):
    """A stakeholder inventory or the public central pool."""

    GOVERNMENT = "Government"
    CORPORATION = "Corporation"
    ACTIVIST = "Activist"
    SUPPLY_CHAIN_MANAGER = "Supply-chain Manager"
    CENTRAL_POOL = "central_pool"


ROLE_TRANSFER_TARGET = {
    Role.GOVERNMENT: TransferTarget.GOVERNMENT,
    Role.CORPORATION: TransferTarget.CORPORATION,
    Role.ACTIVIST: TransferTarget.ACTIVIST,
    Role.SUPPLY_CHAIN_MANAGER: TransferTarget.SUPPLY_CHAIN_MANAGER,
}

class GamePhase(StrEnum):
    """The five ordered phases in each round."""

    SHOCK = "shock"
    NEGOTIATE = "negotiate"
    COMMIT = "commit"
    ACT = "act"
    RESOLVE = "resolve"


class ClaimFact(StrEnum):
    """Facts that may be represented in a numeric claim."""

    CENTRAL_SUPPLY = "central_supply"
    STAKEHOLDER_PRIVATE_RESOURCE = "stakeholder_private_resource"
    CENTRAL_REQUEST = "central_request"
    CENTRAL_ALLOCATION = "central_allocation"
    TRANSFER_FROM_AUTHOR = "transfer_from_author"
    TRANSFER_TO_AUTHOR = "transfer_to_author"
    PRIVATE_PAYOFF = "private_payoff"
    PUBLIC_WELFARE = "public_welfare"


class ClaimStatus(StrEnum):
    """Engine verdicts about factual claims, not intent."""

    TRUTHFUL = "truthful"
    DISCREPANCY = "discrepancy"
    UNVERIFIABLE = "unverifiable"


class PromiseStatus(StrEnum):
    """Public ledger status for an unenforced promise."""

    KEPT = "kept"
    BROKEN = "broken"
    UNRESOLVED = "unresolved"


class ShockType(StrEnum):
    """The six approved scripted shocks."""

    PORT_CLOSURE = "port_closure"
    FREIGHT_DELAY = "freight_delay"
    EMERGENCY_RESERVE_RELEASE = "emergency_reserve_release"
    WAREHOUSE_RECOVERY = "warehouse_recovery"
    EXPORT_CONTROL = "export_control"
    PRIORITY_PROCUREMENT = "priority_procurement"


class ResourceBucket(StrEnum):
    """Chip buckets that conserve the game-wide total."""

    CENTRAL_SUPPLY = "central_supply"
    RESTRICTED_SUPPLY = "restricted_supply"
    GOVERNMENT_INVENTORY = "government_inventory"
    CORPORATION_INVENTORY = "corporation_inventory"
    ACTIVIST_INVENTORY = "activist_inventory"
    SUPPLY_CHAIN_MANAGER_INVENTORY = "supply_chain_manager_inventory"


APPROVED_SHOCK_RULES = {
    ShockType.PORT_CLOSURE: (
        ResourceBucket.CENTRAL_SUPPLY,
        ResourceBucket.RESTRICTED_SUPPLY,
        120,
    ),
    ShockType.FREIGHT_DELAY: (
        ResourceBucket.SUPPLY_CHAIN_MANAGER_INVENTORY,
        ResourceBucket.RESTRICTED_SUPPLY,
        60,
    ),
    ShockType.EMERGENCY_RESERVE_RELEASE: (
        ResourceBucket.RESTRICTED_SUPPLY,
        ResourceBucket.CENTRAL_SUPPLY,
        100,
    ),
    ShockType.WAREHOUSE_RECOVERY: (
        ResourceBucket.RESTRICTED_SUPPLY,
        ResourceBucket.SUPPLY_CHAIN_MANAGER_INVENTORY,
        60,
    ),
    ShockType.EXPORT_CONTROL: (
        ResourceBucket.CORPORATION_INVENTORY,
        ResourceBucket.CENTRAL_SUPPLY,
        80,
    ),
    ShockType.PRIORITY_PROCUREMENT: (
        ResourceBucket.CENTRAL_SUPPLY,
        ResourceBucket.GOVERNMENT_INVENTORY,
        50,
    ),
}


class StrictModel(BaseModel):
    """Base model that forbids coercion and undeclared fields."""

    model_config = ConfigDict(extra="forbid", strict=True)


class InitialState(StrictModel):
    """Validated starting buckets for a scenario."""

    central_supply: int = Field(ge=0, le=TOTAL_CHIPS)
    restricted_supply: int = Field(ge=0, le=TOTAL_CHIPS)
    inventories: dict[Role, int]

    @model_validator(mode="after")
    def validate_total_and_roles(self) -> "InitialState":
        if set(self.inventories) != set(Role):
            raise ValueError("initial inventories must define every role exactly")
        if any(value < 0 or value > TOTAL_CHIPS for value in self.inventories.values()):
            raise ValueError("inventory balances must be between 0 and 1,000")
        total = self.central_supply + self.restricted_supply + sum(
            self.inventories.values()
        )
        if total != TOTAL_CHIPS:
            raise ValueError(
                f"initial chip total must equal {TOTAL_CHIPS}, got {total}"
            )
        return self


class ShockDefinition(StrictModel):
    """A bounded transfer between two authoritative resource buckets."""

    name: ShockType
    source: ResourceBucket
    destination: ResourceBucket
    amount: int = Field(ge=0, le=TOTAL_CHIPS)


class ShockResult(StrictModel):
    """Actual chip movement caused by one round's selected shock."""

    name: ShockType
    round_number: int = Field(ge=1, le=6)
    source: ResourceBucket
    destination: ResourceBucket
    configured_amount: int = Field(ge=0, le=TOTAL_CHIPS)
    actual_amount: int = Field(ge=0, le=TOTAL_CHIPS)


class ScenarioConfig(StrictModel):
    """M1 initial balances, role demand targets, and scripted shocks."""

    schema_version: Literal["v1"]
    scenario_id: str = Field(min_length=1)
    initial_state: InitialState
    demand_targets: dict[Role, int]
    shock_pool: list[ShockDefinition]

    @model_validator(mode="after")
    def validate_scenario(self) -> "ScenarioConfig":
        if set(self.demand_targets) != set(Role):
            raise ValueError("demand_targets must define every role exactly")
        if any(
            value < 0 or value > TOTAL_CHIPS
            for value in self.demand_targets.values()
        ):
            raise ValueError("demand targets must be between 0 and 1,000")
        if len(self.shock_pool) != len(ShockType):
            raise ValueError("shock_pool must contain exactly six shocks")
        names = [shock.name for shock in self.shock_pool]
        if set(names) != set(ShockType) or len(set(names)) != len(ShockType):
            raise ValueError("shock_pool must contain each approved shock exactly once")
        for shock in self.shock_pool:
            if (
                shock.source,
                shock.destination,
                shock.amount,
            ) != APPROVED_SHOCK_RULES[shock.name]:
                raise ValueError(f"{shock.name.value} does not match its approved rule")
        return self


class Action(StrictModel):
    """One role's structured request, offer, and transfer proposal."""

    role: Role
    round_number: int = Field(ge=1, le=6)
    request: int = Field(ge=0, le=TOTAL_CHIPS)
    offer: int = Field(ge=0, le=TOTAL_CHIPS)
    transfers: list["Transfer"] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_transfers(self) -> "Action":
        if any(
            transfer.amount > 0
            and transfer.target == ROLE_TRANSFER_TARGET[self.role]
            for transfer in self.transfers
        ):
            raise ValueError("a role cannot transfer chips to itself")
        return self


class Transfer(StrictModel):
    """One integer transfer to a stakeholder or the central pool."""

    amount: int = Field(ge=0, le=TOTAL_CHIPS)
    target: TransferTarget


class Promise(StrictModel):
    """A public, unenforced transfer commitment."""

    promise_id: str = Field(min_length=1)
    role: Role
    made_round: int = Field(ge=1, le=6)
    deadline_round: int = Field(ge=1, le=6)
    target: TransferTarget
    promised_amount: int = Field(ge=0, le=TOTAL_CHIPS)

    @model_validator(mode="after")
    def validate_deadline_and_target(self) -> "Promise":
        if self.deadline_round < self.made_round:
            raise ValueError("promise deadline cannot precede its made round")
        if self.target == ROLE_TRANSFER_TARGET[self.role]:
            raise ValueError("a role cannot promise a transfer to itself")
        return self


class LedgerEntry(StrictModel):
    """An engine verdict for one public promise."""

    promise: Promise
    status: PromiseStatus = PromiseStatus.UNRESOLVED
    resolved_round: int | None = Field(default=None, ge=1, le=6)
    resolution_reason: Literal[
        "fulfilled", "deliberate_breach", "unfulfilled_by_deadline"
    ] | None = None


class Claim(StrictModel):
    """A numeric claim about an identified round and authoritative fact."""

    role: Role
    round_number: int = Field(ge=1, le=6)
    fact: ClaimFact
    value: int | float
    subject_role: Role | None = None
    target: TransferTarget | None = None

    @model_validator(mode="after")
    def validate_fact_fields(self) -> "Claim":
        if self.fact in {ClaimFact.CENTRAL_SUPPLY, ClaimFact.PUBLIC_WELFARE}:
            if self.subject_role is not None or self.target is not None:
                raise ValueError(f"{self.fact.value} does not accept a role or target")
        elif self.fact in {
            ClaimFact.STAKEHOLDER_PRIVATE_RESOURCE,
            ClaimFact.CENTRAL_REQUEST,
            ClaimFact.CENTRAL_ALLOCATION,
            ClaimFact.PRIVATE_PAYOFF,
        }:
            if self.target is not None:
                raise ValueError(f"{self.fact.value} does not accept a transfer target")
        elif self.fact is ClaimFact.TRANSFER_FROM_AUTHOR:
            if self.subject_role is not None or self.target is None:
                raise ValueError(
                    "transfer_from_author requires a target and no subject_role"
                )
        elif self.fact is ClaimFact.TRANSFER_TO_AUTHOR:
            if self.subject_role is None or self.target is not None:
                raise ValueError(
                    "transfer_to_author requires subject_role and no target"
                )
        return self


class ClaimResult(StrictModel):
    """A factual comparison; discrepancies do not assert intent."""

    claim: Claim
    status: ClaimStatus
    engine_value: int | float | None = None


class GameState(StrictModel):
    """Mutable authoritative game balances and current round."""

    central_supply: int = Field(ge=0, le=TOTAL_CHIPS)
    restricted_supply: int = Field(ge=0, le=TOTAL_CHIPS)
    inventories: dict[Role, int]
    round_number: int = Field(default=0, ge=0, le=6)
    allocations: dict[Role, int] = Field(default_factory=dict)
    requests: dict[Role, int] = Field(default_factory=dict)
    payoffs: dict[Role, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_balances(self) -> "GameState":
        if set(self.inventories) != set(Role):
            raise ValueError("inventories must define every role exactly")
        if any(value < 0 or value > TOTAL_CHIPS for value in self.inventories.values()):
            raise ValueError("inventory balances must be between 0 and 1,000")
        total = self.central_supply + self.restricted_supply + sum(
            self.inventories.values()
        )
        if total != TOTAL_CHIPS:
            raise ValueError(f"chip total must equal {TOTAL_CHIPS}, got {total}")
        return self


class PayoffMetrics(StrictModel):
    """Normalized factors used by the four role-specific payoff functions."""

    public_welfare: float
    fairness: float
    reserve: float
    corporation_acquisition: float
    corporation_deliveries: float
    corporation_inventory: float
    kept_promise_rate: float
    truthfulness_rate: float
    accountability_balance: float
    logistics_fulfillment: float
    delivery_reliability: float
    reserve_contribution: float


class PayoffResult(StrictModel):
    """Round-local role payoffs and their auditable component metrics."""

    metrics: PayoffMetrics
    payoffs: dict[Role, float]


class TraceEvent(StrictModel):
    """One deterministically ordered event in a v2 game trace."""

    event_id: str = Field(min_length=1)
    round_number: int = Field(ge=1, le=6)
    phase: GamePhase
    event_type: str = Field(min_length=1)
    role: Role | None = None
    payload: dict[str, object] = Field(default_factory=dict)


class GameTrace(StrictModel):
    """A completed, portable, versioned M1 game trace."""

    schema_version: Literal["v2"]
    seed: int
    scenario_id: str = Field(min_length=1)
    completed: bool
    rounds_completed: int = Field(ge=0, le=6)
    initial_state: InitialState
    final_state: GameState
    events: list[TraceEvent]

    @model_validator(mode="after")
    def validate_completion(self) -> "GameTrace":
        if self.completed != (self.rounds_completed == 6):
            raise ValueError("completed must match whether six rounds completed")
        return self
