import signal
import time
import sys
import os
import subprocess
from pathlib import Path


CREDENTIAL_FILE = Path("secrets/db.env")


def load_credentials():
    """Load database credentials from the Nomad-rendered environment file."""

    if not CREDENTIAL_FILE.exists():
        raise FileNotFoundError(
            f"Credential file not found: {CREDENTIAL_FILE}"
        )

    credentials = {}

    for line in CREDENTIAL_FILE.read_text().splitlines():
        line = line.strip()

        if not line or line.startswith("#"):
            continue

        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        credentials[key.strip()] = value.strip().strip('"').strip("'")

    username = credentials.get("DB_USERNAME")
    password = credentials.get("DB_PASSWORD")

    if not username or not password:
        raise ValueError("Username or password missing from credential file")

    return username, password


def connect_database(username, password):
    """Connect to PostgreSQL and execute a test query."""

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
        "-c", "SELECT current_user, current_database();"
    ]

    print("Connecting to PostgreSQL...")

    try:
        result = subprocess.run(
            command,
            env=environment,
            capture_output=True,
            text=True,
            timeout=10,
            check=True
        )

        print("Database connection successful.")
        print(f"Query result: {result.stdout.strip()}")
        return True

    except subprocess.CalledProcessError as error:
        print("Database connection failed.")
        print(f"PostgreSQL error: {error.stderr.strip()}")
        return False

    except subprocess.TimeoutExpired:
        print("Database connection timed out.")
        return False

    except FileNotFoundError:
        print("psql client not found. Install postgresql-client.")
        return False


running = True
reload_requested = False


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

    username = None
    password = None

    print(f"Database service starting. PID: {os.getpid()}")

    while running:
        if username is None or reload_requested:
            try:
                new_username, new_password = load_credentials()

                if new_username != username or new_password != password:
                    username = new_username
                    password = new_password

                    print(f"Loaded database credentials for: {username}")
                    connect_database(username, password)
                else:
                    print("Credentials unchanged.")

                reload_requested = False

            except (FileNotFoundError, ValueError) as error:
                print(f"Credential reload failed: {error}")

        if running:
            print("Service heartbeat...")
            time.sleep(10)

    print("Database service stopped gracefully.")


if __name__ == "__main__":
    main()
