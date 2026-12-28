"""Give an existing account the admin role. Safe to use in production.

Usage: python scripts/create_admin.py person@example.com
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import session_factory
from app.repositories.users import UserRepository


async def main(email: str) -> None:
    async with session_factory() as session:
        user = await UserRepository(session).get_by_email(email)
        if user is None:
            raise SystemExit("No such user. Register the account first.")
        user.role = "admin"
        await session.commit()
        print(f"{user.email} is now an admin.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    asyncio.run(main(sys.argv[1]))
