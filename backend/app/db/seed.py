import asyncio
import json
from sqlalchemy import func, select
from app.config import DATA_DIR
from app.db.models import Dish, Restaurant
from app.db.session import AsyncSessionLocal, Base, engine


async def seed_database() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        existing_r = await session.scalar(select(func.count()).select_from(Restaurant))
        existing_d = await session.scalar(select(func.count()).select_from(Dish))

        if existing_r == 120 and existing_d == 3000:
            print("Database already seeded (120 restaurants, 3000 dishes).")
            return

        with open(DATA_DIR / "restaurants.json", encoding = "utf-8") as f:
            restaurants_data = json.load(f)
        
        with open(DATA_DIR / "dishes.json", encoding = "utf-8") as f:
            dishes_data = json.load(f)

        if existing_r == 0:
            session.add_all([Restaurant(**r) for r in restaurants_data])
            await session.flush()

        if existing_d == 0:
            session.add_all([Dish(**d) for d in dishes_data])

        await session.commit()
        print(f"Seeded {len(restaurants_data)} restaurants and {len(dishes_data)} dishes.")


if __name__ == "__main__":
    asyncio.run(seed_database())
