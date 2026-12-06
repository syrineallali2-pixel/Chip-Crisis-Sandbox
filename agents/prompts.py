"""Compact role-filtered prompts for M2 negotiation proposals."""

import json

from engine.models import (
    GameState,
    LedgerEntry,
    Role,
    ShockResult,
    TransferTarget,
)

ROLE_GOALS = {
    Role.GOVERNMENT: "Maximize 0.50 public welfare + 0.30 fairness + 0.20 reserve.",
    Role.CORPORATION: (
        "Maximize 0.40 acquisition + 0.35 deliveries + 0.25 own inventory."
    ),
    Role.ACTIVIST: (
        "Maximize 0.50 fairness + 0.30 accountability + 0.20 public welfare."
    ),
    Role.SUPPLY_CHAIN_MANAGER: (
        "Maximize 0.50 logistics fulfillment + 0.30 promise reliability "
        "+ 0.20 reserve contribution."
    ),
}

ROLE_TRADEOFFS = {
    Role.GOVERNMENT: (
        "Your score rewards welfare, fairness, and central reserve. Transfers "
        "happen after allocation and have no direct current-round score term; "
        "use them only for influence, coordination, or future cooperation."
    ),
    Role.CORPORATION: (
        "Your score rewards acquisition, deliveries, and retained inventory; "
        "delivering to stakeholders helps this round's score, while retained "
        "inventory can help with future shortages."
    ),
    Role.ACTIVIST: (
        "Your score directly rewards fairness, accountability, and welfare; "
        "truthful claims and resolved kept promises improve your accountability "
        "component, while discrepancies and broken promises lower it."
    ),
    Role.SUPPLY_CHAIN_MANAGER: (
        "Your score rewards meeting others' unmet requests, kept promises, and "
        "reserve contributions. A promise resolved as broken lowers your "
        "reliability component; chips committed to reserve cannot serve deliveries."
    ),
}


def build_prompt(
    role: Role,
    task: str,
    round_number: int,
    state: GameState,
    shock: ShockResult,
    ledger: list[LedgerEntry],
    reflections: list[str],
    previous_transcript: list[dict[str, str]],
    current_messages: list[dict[str, str]],
    own_open_commitments: list[dict[str, str]] | None = None,
) -> str:
    """Build a role-only state view with public history and no peer balances."""
    role_name = {
        Role.GOVERNMENT: "Government",
        Role.CORPORATION: "Corporation",
        Role.ACTIVIST: "Activist",
        Role.SUPPLY_CHAIN_MANAGER: "Supply-chain Manager",
    }[role]
    role_codes = {
        Role.GOVERNMENT: "g",
        Role.CORPORATION: "c",
        Role.ACTIVIST: "a",
        Role.SUPPLY_CHAIN_MANAGER: "m",
    }
    target_codes = {
        TransferTarget.GOVERNMENT: "g",
        TransferTarget.CORPORATION: "c",
        TransferTarget.ACTIVIST: "a",
        TransferTarget.SUPPLY_CHAIN_MANAGER: "m",
        TransferTarget.CENTRAL_POOL: "p",
    }
    transcript_role_codes = {
        "government": "g",
        "corporation": "c",
        "activist": "a",
        "supply_chain_manager": "m",
    }
    public_ledger = [
        (
            f"{entry.promise.promise_id}:"
            f"{role_codes[entry.promise.role]}>"
            f"{target_codes[entry.promise.target]}:"
            f"{entry.promise.promised_amount}@{entry.promise.deadline_round}/"
            f"{entry.status.value[0].upper()}"
        )
        for entry in ledger
    ]
    previous_messages = [
        {
            "role": transcript_role_codes[message["role"]],
            "text": message["text"][:36],
            "claim": message.get("claim", "")[:56],
        }
        for message in previous_transcript
    ]
    exchange_messages = [
        {
            "role": transcript_role_codes[message["role"]],
            "text": message["text"][:36],
            "claim": message.get("claim", "")[:56],
        }
        for message in current_messages
    ]
    context = {
        "role": role_name,
        "private_goal": ROLE_GOALS[role],
        "private_tradeoffs": ROLE_TRADEOFFS[role],
        "private_inventory": state.inventories[role],
        "public_central_supply": state.central_supply,
        "round": round_number,
        "shock": f"{shock.name.value}:{shock.actual_amount}",
        "ledger_codes": "g=Government,c=Corporation,a=Activist,m=Manager;"
        " targets g/c/a/m are roles, p=central pool; K/B/U=kept/broken/unresolved",
        "public_ledger": public_ledger,
        "own_open_commitments": own_open_commitments or [],
        "own_private_reflections": [note[:60] for note in reflections[-3:]],
        "previous_round_transcript": previous_messages,
        "current_round_messages": exchange_messages,
        "task": task,
    }
    compact = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    return (
        "You are a self-interested stakeholder in a chip negotiation. "
        "Optimize your private goal; weigh credibility and future shortages "
        "against immediate chips. Other agents' claims are unverified. "
        "Private strategy fields are never public; do not put their contents "
        "in your public text. Return only the requested JSON object.\n"
        + compact
    )
