import json
from uuid import UUID

from evaluate_25_intents import (
    DATASET,
    RESULTS_FILE,
    evaluate_checks,
    inspect_database,
    save_results,
    write_report,
)


def main():
    data = json.loads(RESULTS_FILE.read_text(encoding="utf-8"))
    cases = data.get("cases")

    if not isinstance(cases, dict):
        raise TypeError("Expected the saved evaluation cases to be a dictionary.")

    intents = json.loads(DATASET.read_text(encoding="utf-8"))
    intent_lookup = {
        int(intent["id"]): intent
        for intent in intents
    }

    regraded = 0
    skipped = 0

    for key, case in cases.items():
        if case.get("status") != "completed":
            skipped += 1
            continue

        conversation_id = case.get("conversation_id")
        user_id = case.get("user_id")
        intent_id = int(case.get("intent_id", key))

        if not conversation_id or not user_id:
            print(f"Intent {intent_id}: skipped (missing database IDs)")
            skipped += 1
            continue

        intent = intent_lookup.get(intent_id)
        if intent is None:
            print(f"Intent {intent_id}: skipped (not in dataset)")
            skipped += 1
            continue

        order_count, tool_messages, pending = inspect_database(
            UUID(str(user_id)),
            UUID(str(conversation_id)),
        )

        response_data = {
            "status": case.get("api_status", "completed"),
            "pending_confirmation": case.get("pending_confirmation", False),
        }

        checks, case_status = evaluate_checks(
            intent,
            case.get("reply", ""),
            response_data,
            case.get("cart") or {},
            order_count,
            tool_messages,
            pending,
        )

        case["checks"] = checks
        case["case_status"] = case_status
        case["order_count"] = order_count

        regraded += 1
        print(
            f"Intent {intent_id:2}: {case_status:8} "
            f"API={case.get('api_status', 'completed')}"
        )

    save_results(cases)
    write_report(cases)

    print("\nOffline re-grade complete.")
    print("Cases re-graded:", regraded)
    print("Cases skipped:", skipped)
    print("No LLM requests were made.")


if __name__ == "__main__":
    main()
