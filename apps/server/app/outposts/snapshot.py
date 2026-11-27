"""JSON-safe remote budgets; authoritative stocks and identity stay in row columns."""

from typing import Any

from app.outposts.engine import Budget


def encode(budget: Budget | None) -> dict[str, Any]:
    if budget is None:
        return {}
    return {
        "algorithm": "outpost-1",
        "start_us": budget.start_us,
        "end_us": budget.end_us,
        "net": dict(budget.net),
        "factor": budget.factor,
        "rations_permille": budget.rations_permille,
        "heating_permille": budget.heating_permille,
    }


def decode(data: dict[str, Any]) -> Budget | None:
    if not data:
        return None
    fields = {
        "algorithm",
        "start_us",
        "end_us",
        "net",
        "factor",
        "rations_permille",
        "heating_permille",
    }
    if (
        set(data) != fields
        or data["algorithm"] != "outpost-1"
        or any(type(data[key]) is not int for key in fields - {"algorithm", "net"})
        or not isinstance(data["net"], dict)
        or any(type(value) is not int for value in data["net"].values())
    ):
        raise ValueError("Invalid remote production checkpoint")
    return Budget(
        data["start_us"],
        data["end_us"],
        dict(data["net"]),
        data["factor"],
        data["rations_permille"],
        data["heating_permille"],
    )
