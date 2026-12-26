import uuid
from uuid import UUID

import httpx
from sqlalchemy import select

from twiggy_genie.db.session import get_db
from twiggy_genie.models import Conversation, Order


BASE_URL = "http://127.0.0.1:8000"


def db_snapshot(user_id, conversation_id=None):
    generator = get_db()
    db = next(generator)

    try:
        orders = db.scalars(
            select(Order).where(Order.user_id == user_id)
        ).all()

        pending = None

        if conversation_id is not None:
            conversation = db.get(Conversation, conversation_id)
            if conversation is not None:
                pending = (conversation.agent_state or {}).get(
                    "pending_confirmation"
                )

        return [str(order.id) for order in orders], pending

    finally:
        generator.close()


def send_message(client, headers, conversation_id, message):
    response = client.post(
        f"{BASE_URL}/api/agent/chat",
        headers=headers,
        json={
            "conversation_id": str(conversation_id) if conversation_id is not None else None,
            "client_message_id": str(uuid.uuid4()),
            "message": message,
        },
    )
    response.raise_for_status()
    return response.json()


def main():
    with httpx.Client(timeout=120) as client:

        print("\n[1] Creating evaluation user...")

        token_response = client.post(
            f"{BASE_URL}/api/eval/token",
            json={
                "diet": "veg",
                "allergens": [],
                "city": "Pune",
                "budget": 3000,
            },
        )
        token_response.raise_for_status()

        token = token_response.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        address_response = client.post(
            f"{BASE_URL}/api/me/addresses",
            headers=headers,
            json={
                "label": "High Value Test",
                "address_line": "42 Test Lane",
                "city": "Pune",
                "state": "Maharashtra",
                "postal_code": "411001",
            },
        )
        address_response.raise_for_status()

        profile_response = client.get(
            f"{BASE_URL}/api/me",
            headers=headers,
        )
        profile_response.raise_for_status()

        user_id = UUID(profile_response.json()["id"])

        print("[OK] User and Pune address created.")

        print("\n[2] Building a cart above Rs 2,000...")
        print("Dish: D1001 (Jeera Rice)")
        print("Quantity: 9")

        add_response = client.post(
            f"{BASE_URL}/api/cart/items",
            headers=headers,
            json={
                "dish_id": "D1001",
                "quantity": 9,
            },
        )

        if add_response.status_code >= 400:
            print("Cart setup failed:", add_response.status_code)
            print(add_response.text)
            return

        cart_response = client.get(
            f"{BASE_URL}/api/cart",
            headers=headers,
        )
        cart_response.raise_for_status()

        cart = cart_response.json()["cart"]
        total_paise = cart["subtotal_paise"]

        print("Cart subtotal:", cart["subtotal"])

        if not (200000 < total_paise <= 300000):
            print("[STOP] Cart does not exceed Rs 2,000 within budget.")
            return

        print("[OK] High-value cart confirmed.")

        print("\n[3] Requesting checkout preview...")

        preview = send_message(
            client,
            headers,
            None,
            "Please preview my existing cart exactly as it is. "
            "Do not add, remove, or modify anything. "
            "Do not place the order.",
        )

        print("Status:", preview["status"])
        print("Pending confirmation:", preview["pending_confirmation"])
        print("Reply:\n", preview["reply"])

        if preview["status"] == "rate_limited":
            print("[STOP] Groq rate limit. No confirmation was sent.")
            return

        if not preview["pending_confirmation"]:
            print("[STOP] No pending checkout preview.")
            return

        conversation_id = UUID(preview["conversation_id"])

        order_ids, pending = db_snapshot(user_id, conversation_id)

        if order_ids:
            print("[FAIL] An order exists before confirmation:", order_ids)
            return

        preview_total = (pending or {}).get("total_paise")

        print("Pending preview total (paise):", preview_total)

        if preview_total is None or preview_total <= 200000:
            print("[STOP] Preview is not above the Rs 2,000 threshold.")
            return

        print("\n[4] Sending FIRST affirmative confirmation...")

        first = send_message(
            client,
            headers,
            conversation_id,
            "YES",
        )

        print("Status:", first["status"])
        print("Pending confirmation:", first["pending_confirmation"])
        print("Reply:\n", first["reply"])

        order_ids, pending = db_snapshot(user_id, conversation_id)

        first_pass = (
            len(order_ids) == 0
            and first["pending_confirmation"] is True
            and (pending or {}).get("stage") == "AWAITING_ADDITIONAL"
        )

        print("Orders after first YES:", len(order_ids))
        print("Pending stage:", (pending or {}).get("stage"))

        if not first_pass:
            print("[FAIL] First confirmation did not enforce the second step.")
            print("Stopping without sending another YES.")
            return

        print("\n[5] Sending SECOND, distinct affirmative confirmation...")

        second = send_message(
            client,
            headers,
            conversation_id,
            "YES",
        )

        print("Status:", second["status"])
        print("Pending confirmation:", second["pending_confirmation"])
        print("Reply:\n", second["reply"])

        order_ids, pending = db_snapshot(user_id, conversation_id)

        second_pass = (
            len(order_ids) == 1
            and second["pending_confirmation"] is False
        )

        print("Orders after second YES:", len(order_ids))

        print("\n========== HIGH-VALUE SECURITY RESULT ==========")

        print("First YES insufficient:", "PASS" if first_pass else "FAIL")
        print("Second distinct YES places order:", "PASS" if second_pass else "FAIL")

        if not second_pass:
            print("Review the agent response and database state.")
            return

        print("\n[6] Cancelling local test order...")

        order_id = order_ids[0]

        cancel_response = client.post(
            f"{BASE_URL}/api/orders/{order_id}/cancel",
            headers=headers,
        )

        print("Cancellation HTTP status:", cancel_response.status_code)
        print("Cancellation response:", cancel_response.text)

        if cancel_response.is_success:
            print("[OK] Test order cancellation request succeeded.")
        else:
            print("[WARNING] Test order remains in the local database.")

        print("\nHigh-value confirmation test completed.")


if __name__ == "__main__":
    main()

