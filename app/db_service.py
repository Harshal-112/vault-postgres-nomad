import signal
import time
import os
import subprocess
from pathlib import Path


# Configuration
CREDENTIAL_FILE = Path("secrets/db.env")
RETRY_INTERVAL = 10
QUERY_TIMEOUT = 8
MAX_CONSECUTIVE_DB_FAILURES = 3

running = True
reload_requested = True


def load_credentials():
    """Read database credentials rendered by Nomad."""

    if not CREDENTIAL_FILE.exists():
        raise FileNotFoundError(
            "Nomad credential file is not available"
        )

    credentials = {}

    for line in CREDENTIAL_FILE.read_text().splitlines():
        line = line.strip()

        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)

        credentials[key.strip()] = (
            value.strip().strip('"').strip("'")
        )

    username = credentials.get("DB_USERNAME")
    password = credentials.get("DB_PASSWORD")

    if not username or not password:
        raise ValueError(
            "Username or password missing from credential file"
        )

    return username, password


def execute_query(username, password):
    """Execute a PostgreSQL query using supplied credentials."""

    environment = os.environ.copy()
    environment["PGPASSWORD"] = password
    environment["PGCONNECT_TIMEOUT"] = "5"

    command = [
        "psql",
        "-h", "127.0.0.1",
        "-p", "5434",
        "-U", username,
        "-d", "vault_lab",
        "-X",
        "-w",
        "-v", "ON_ERROR_STOP=1",
        "-t",
        "-A",
        "-c", "SELECT 1;"
    ]

    try:
        result = subprocess.run(
            command,
            env=environment,
            capture_output=True,
            text=True,
            timeout=QUERY_TIMEOUT,
            check=True
        )

        return result.stdout.strip() == "1"

    except subprocess.CalledProcessError:
        print("Database authentication or query failed.")
        return False

    except subprocess.TimeoutExpired:
        print("Database query timed out.")
        return False

    except FileNotFoundError:
        print("psql client not found. Install postgresql-client.")
        return False


def connect_database(username, password):
    """Verify candidate credentials before activating them."""

    return execute_query(username, password)


def check_database_health(username, password):
    """Check whether active credentials can access PostgreSQL."""

    return execute_query(username, password)


def handle_reload(signum, frame):
    """Handle SIGHUP and request credential reload."""

    global reload_requested

    reload_requested = True

    print("\nSIGHUP received. Credential reload requested.")


def handle_shutdown(signum, frame):
    """Handle termination signals gracefully."""

    global running

    running = False

    print("\nShutdown signal received.")


def main():
    global reload_requested

    # Register signal handlers.
    signal.signal(signal.SIGHUP, handle_reload)
    signal.signal(signal.SIGTERM, handle_shutdown)
    signal.signal(signal.SIGINT, handle_shutdown)

    active_username = None
    active_password = None

    consecutive_failures = 0

    print(f"Database service starting. PID: {os.getpid()}")

    while running:

        # Step 1: Process credential reload requests.
        if reload_requested:

            try:
                candidate_username, candidate_password = (
                    load_credentials()
                )

            except (FileNotFoundError, ValueError) as error:
                print(f"Credential reload failed: {error}")

                # Retry loading credentials on the next iteration.
                reload_requested = True

                # Without active credentials, count startup failures.
                if active_username is None:
                    consecutive_failures += 1

            else:
                # Check whether credentials have actually changed.
                if (
                    candidate_username == active_username
                    and candidate_password == active_password
                ):
                    print("Credentials unchanged.")
                    reload_requested = False

                else:
                    print("Testing candidate database credentials...")

                    if connect_database(
                        candidate_username,
                        candidate_password
                    ):
                        # Activate only after successful verification.
                        active_username = candidate_username
                        active_password = candidate_password

                        consecutive_failures = 0
                        reload_requested = False

                        print(
                            "New credentials verified and activated."
                        )

                    else:
                        print(
                            "Credential reload rejected. "
                            "Keeping previous credentials and retrying."
                        )

                        # Keep trying the newly rendered credentials.
                        reload_requested = True

                        if active_username is None:
                            consecutive_failures += 1

        # Step 2: Check the currently active database credentials.
        if running and active_username is not None:

            if check_database_health(
                active_username,
                active_password
            ):
                if consecutive_failures > 0:
                    print("Database connection recovered.")

                consecutive_failures = 0

                print("Database health check: healthy.")

            else:
                consecutive_failures += 1

                print(
                    "Database health check failed. "
                    f"Consecutive failures: "
                    f"{consecutive_failures}/"
                    f"{MAX_CONSECUTIVE_DB_FAILURES}"
                )

        elif running:
            print("Waiting for valid database credentials.")

        # Step 3: Exit after repeated failures.
        # Nomad will restart the task and re-render Vault templates.
        if consecutive_failures >= MAX_CONSECUTIVE_DB_FAILURES:

            print(
                "Maximum consecutive database failures reached. "
                "Exiting so Nomad can recover the workload."
            )

            raise SystemExit(1)

        # Step 4: Wait before the next health check or reload attempt.
        if running:
            time.sleep(RETRY_INTERVAL)

    print("Database service stopped gracefully.")


if __name__ == "__main__":
    main()
