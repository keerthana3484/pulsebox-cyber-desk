"""
CLI helper to live-update a mock project in the running backend.
Usage:
    python tools/update_mock_project.py --project core-api --status RED
    python tools/update_mock_project.py --project core-api --cost 150.00
    python tools/update_mock_project.py --project core-api --name "Prod API"
"""
import os
import sys
import argparse
import requests

def main():
    parser = argparse.ArgumentParser(description="Live-update a project in PulseBox backend")
    parser.add_argument("--project", default="core-api", help="Project ID to update (e.g. core-api, web-portal)")
    parser.add_argument("--status", choices=["GREEN", "AMBER", "RED", "NO_CI"], help="Project status")
    parser.add_argument("--cost", type=float, help="Monthly cost (e.g. 150.00)")
    parser.add_argument("--budget", type=float, help="Monthly budget (e.g. 100.00)")
    parser.add_argument("--name", type=str, help="Display name (max 14 chars)")
    parser.add_argument("--mood", choices=["HAPPY", "CAUTIOUS", "PANIC", "SLEEPING"], help="Mascot mood")
    parser.add_argument("--port", type=int, default=5001, help="Admin port (default: 5001)")
    parser.add_argument("--password", default=os.getenv("ADMIN_PASSWORD", ""), help="Admin password (defaults to ADMIN_PASSWORD from env)")

    args = parser.parse_args()
    if not args.password:
        print("[ERROR] Admin password must be provided via --password or ADMIN_PASSWORD in environment.")
        sys.exit(1)
    base_url = f"http://127.0.0.1:{args.port}"
    session = requests.Session()

    # 1. Login to admin console
    try:
        login_res = session.post(f"{base_url}/api/admin/login", json={"password": args.password})
    except Exception as e:
        print(f"[ERROR] Could not connect to admin port at {base_url}: {e}")
        print("Ensure the backend is running locally.")
        sys.exit(1)

    if login_res.status_code != 200:
        print(f"[ERROR] Failed to log in to {base_url}: {login_res.status_code} {login_res.text}")
        sys.exit(1)

    # 2. Build payload with any specified updates
    payload = {}
    if args.status:
        payload["status"] = args.status
    if args.cost is not None:
        payload["monthly_cost"] = args.cost
    if args.budget is not None:
        payload["monthly_budget"] = args.budget
    if args.name:
        payload["name"] = args.name
    if args.mood:
        payload["mascot_mood"] = args.mood

    if not payload:
        # Default demonstration change: flips status to RED, raises cost to $150, mascot to PANIC
        payload = {"status": "RED", "monthly_cost": 150.00, "mascot_mood": "PANIC"}

    # 3. PUT update
    put_res = session.put(f"{base_url}/api/admin/projects/{args.project}", json=payload)
    if put_res.status_code == 200:
        print(f"[SUCCESS] Updated project '{args.project}' with: {payload}")
        print("[Notice] Broadcast sent: physical screen updates within seconds.")
    else:
        print(f"[ERROR] Update failed: {put_res.status_code} {put_res.text}")
        sys.exit(1)

if __name__ == "__main__":
    main()

