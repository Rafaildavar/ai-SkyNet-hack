"""Денежная оценка исходов учебной выборки для карточек сайта."""


def estimate_call(call, rates):
    dept, outcome = call["dept"], call["outcome"]
    loss = None
    repeat_cost = None
    match (dept, outcome):
        case ("sales", "refuse"):
            loss = rates["newConnectionYearRub"]
            reason = "refused_connection"
        case ("retention", "churn"):
            loss = rates["retainedCustomerRub"]
            reason = "lost_subscriber"
        case ("sales", "connect") | ("retention", "retained"):
            if call.get("profit") == 1:
                loss, reason = 0, "successful_outcome"
            elif call.get("profit") == 0:
                reason = "unpriced_upsell"
            else:
                reason = "unknown_upsell"
        case ("sales", "think"):
            reason = "pending_decision"
        case ("support", "callback"):
            repeat_cost = rates["repeatSupportCallCostRub"]
            reason = "possible_repeat_call"
        case ("support", "resolved"):
            reason = "service_only"
        case _:
            reason = "unmapped_outcome"
    return {"lostRub": loss, "possibleRepeatCostRub": repeat_cost, "reason": reason}


def demo_estimates(team, rates):
    if not isinstance(team, dict) or not isinstance(team.get("calls"), list):
        raise ValueError("В учебной выборке нужен массив calls")
    estimates = {}
    for index, call in enumerate(team["calls"], 1):
        if not isinstance(call, dict) or not all(isinstance(call.get(field), str)
                and call[field].strip() for field in ("id", "dept", "outcome")):
            raise ValueError(f"Строка calls №{index}: нужны непустые строки id, dept и outcome")
        key = call["id"]
        if key in estimates:
            raise ValueError(f"Повторный ID звонка: {key}")
        estimates[key] = estimate_call(call, rates)
    known = [row["lostRub"] for row in estimates.values() if row["lostRub"] is not None]
    return {
        "kind": "synthetic_demo", "scenario": "base",
        "summary": {"pricedCalls": len(known), "unpricedCalls": len(estimates) - len(known),
                    "pricedSubtotalRub": round(sum(known), 2) if known else None},
        "byCallId": estimates,
    }
