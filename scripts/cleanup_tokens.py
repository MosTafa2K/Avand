"""Delete expired refresh tokens. Run daily."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.db import session_factory
from app.services.auth import AuthService


async def main() -> None:
    async with session_factory() as session:
        count = await AuthService(session, get_settings()).delete_expired()
    print(f"Deleted {count} expired refresh tokens.")


if __name__ == "__main__":
    asyncio.run(main())
