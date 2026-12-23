from fastapi import APIRouter

from app.api.routes import (
    analytics,
    auth,
    booths,
    categories,
    health,
    orders,
    payments,
    products,
    users,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(booths.router, prefix="/booths", tags=["booths"])
api_router.include_router(products.router, prefix="/products", tags=["products"])
api_router.include_router(orders.router, prefix="/orders", tags=["orders"])
api_router.include_router(payments.router, prefix="/payments", tags=["payments"])
api_router.include_router(analytics.router, tags=["analytics"])
api_router.include_router(categories.router, prefix="/categories", tags=["categories"])
