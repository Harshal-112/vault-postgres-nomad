import signal
import time
import os
import subprocess
from pathlib import Path

CREDENTIAL_FILE = Path("secrets/db.env")
RETRY_INTERVAL = 10

running = True
reload_requested = True


def load_credentials():
    """Read credentials rendered by Nomad."""

    if not CREDENTIAL_FILE.exists():
        raise FileNotFoundError("Nomad credential file is not available")

    credentials = {}

    for line in CREDENTIAL_FILE.read_text().splitlines():
        line = line.strip()

        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        credentials[key.strip()] = value.strip().strip('"').strip("'")

    username = credentials.get("DB_USERNAME")
    password = credentials.get("DB_PASSWORD")

    if not username or not password:
        raise ValueError("Username or password missing from credential file")

    return username, password


def connect_database(username, password):
    """Verify candidate credentials with a real PostgreSQL query."""

    environment = os.environ.copy()
    environment["PGPASSWORD"] = password

    command = [
        "psql",
        "-h", "127.0.0.1",
        "-p", "5433",
        "-U", username,
        "-d", "vault_lab",
        "-X",
        "-w",
        "-t",
        "-A",
        "-c", "SELECT 1;"
    ]

    try:
        subprocess.run(
            command,
            env=environment,
            capture_output=True,
            text=True,
            timeout=10,
            check=True
        )

        return True

    except subprocess.CalledProcessError:
        print("Database authentication or query failed.")
        return False

    except subprocess.TimeoutExpired:
        print("Database connection timed out.")
        return False

    except FileNotFoundError:
        print("psql client not found. Install postgresql-client.")
        return False


def handle_reload(signum, frame):
    global reload_requested
    reload_requested = True
    print("\nSIGHUP received. Credential reload requested.")


def handle_shutdown(signum, frame):
    global running
    running = False
    print("\nShutdown signal received.")


def main():
    global reload_requested

    signal.signal(signal.SIGHUP, handle_reload)
    signal.signal(signal.SIGTERM, handle_shutdown)
    signal.signal(signal.SIGINT, handle_shutdown)

    active_username = None
    active_password = None

    print(f"Database service starting. PID: {os.getpid()}")

    while running:
        if reload_requested:
            try:
                candidate_username, candidate_password = load_credentials()

                if (
                    candidate_username == active_username
                    and candidate_password == active_password
                ):
                    print("Credentials unchanged.")
                    reload_requested = False

                else:
                    print("Testing candidate database credentials...")

                    if connect_database(candidate_username, candidate_password):
                        active_username = candidate_username
                        active_password = candidate_password

                        print("New credentials verified and activated.")
                        reload_requested = False

                    else:
                        print(
                            "Credential reload rejected. "
                            "Keeping previous credentials and retrying."
                        )
                        # Leave reload_requested True so the next loop retries.

            except (FileNotFoundError, ValueError) as error:
                print(f"Credential reload failed: {error}")
                # Keep reload_requested True to retry.

        if running:
            if active_username is not None:
                print("Service heartbeat. Active credentials are loaded.")
            else:
                print("Waiting for valid database credentials.")

            time.sleep(RETRY_INTERVAL)

    print("Database service stopped gracefully.")


if __name__ == "__main__":
    main()
