
import sys
from pathlib import Path

from sqlalchemy import text


BACKEND_ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(BACKEND_ROOT / "src"))


from twiggy_genie.db.session import engine


def main() -> int:
    print("=" * 55)
    print("       TWIGGY GENIE - DATABASE CONNECTION TEST")
    print("=" * 55)

    try:
        with engine.connect() as connection:

            result = connection.execute(
                text(
                    """
                    SELECT
                        current_database() AS database_name,
                        current_user AS database_user,
                        current_setting('server_version') AS server_version,
                        (
                            SELECT rolsuper
                            FROM pg_roles
                            WHERE rolname = current_user
                        ) AS is_superuser
                    """
                )
            )

            row = result.mappings().one()

            print("\nDATABASE CONNECTION SUCCESSFUL")

            print(f"  Database:       {row['database_name']}")
            print(f"  User:           {row['database_user']}")
            print(f"  PostgreSQL:     {row['server_version']}")
            print(f"  Superuser:      {row['is_superuser']}")

            if row["database_user"] != "twiggy_app":
                raise RuntimeError("Unexpected database user.")

            if row["database_name"] != "twiggy_genie":
                raise RuntimeError("Unexpected database name.")

            if row["is_superuser"]:
                raise RuntimeError(
                    "Application connection must not use a superuser."
                )

            print("\nVALIDATION PASSED")

            return 0

    except Exception as exc:
        print("\nDATABASE CONNECTION FAILED")
        print(f"Error: {exc}")

        return 1

    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
