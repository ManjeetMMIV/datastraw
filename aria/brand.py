"""Aura Skincare's policies and demo orders (Section 5 of the brief)."""

POLICIES = """\
- Shipping: free on orders of 499 rupees and above. Below 499, shipping is 50 rupees. Delivery takes 3 to 5 business days.
- Returns: accepted within 7 days of delivery, only for unopened, unused items in original packaging.
- Damaged or defective items: must be reported within 48 hours of delivery, with photos, for a replacement.
- Cancellation: allowed only while the order is in Processing. Once it is Shipped or Out for Delivery it cannot be cancelled, but the customer may refuse it at the door.
- Cash on Delivery: available for orders up to 2,500 rupees. Cash or UPI at the door.
- Discounts: mention an offer only if it is written in the manager's notes.
- Skin and health questions: give no medical advice. Suggest speaking to a doctor."""

RETURN_WINDOW_DAYS = 7
DAMAGE_WINDOW_DAYS = 2

_COLUMNS = ("order_id", "customer", "phone_last4", "item", "value_inr",
            "payment", "status", "notes", "delivered_days_ago")

SEED_ORDERS = [dict(zip(_COLUMNS, row)) for row in (
    ("ORD-101", "Priya Sharma", "4321", "Vitamin C Serum (30ml)", 699, "Prepaid",
     "Out for Delivery", "BlueDart BD-982103. Expected by 6 PM today.", None),
    ("ORD-102", "Rahul Verma", "8890", "Hydrating Sunscreen SPF 50", 499, "Prepaid",
     "Delivered", "Delhivery DL-441029. Delivered 14 days ago.", 14),
    ("ORD-103", "Ananya Patel", "1177", "Green Tea Face Wash + Toner", 850, "COD",
     "Processing", "Ordered 3 hours ago.", None),
    ("ORD-104", "Karan Mehta", "5602", "Night Repair Cream", 1250, "Prepaid",
     "Delivered", "BlueDart BD-982377. Delivered 3 days ago.", 3),
    ("ORD-105", "Sneha Iyer", "7345", "Skincare Gift Box", 2799, "Prepaid",
     "Shipped", "Delhivery DL-441506. Expected in 2 days.", None),
    ("ORD-106", "Imran Khan", "2468", "Rose Toner (glass bottle)", 450, "COD",
     "Delivered", "BlueDart BD-982410. Delivered yesterday.", 1),
)]
