import asyncio

from tests.conftest import API, PASSWORD, sql


async def login(client, email, password=PASSWORD):
    return await client.post(f"{API}/auth/login", json={"email": email, "password": password})


async def refresh(client, token):
    return await client.post(f"{API}/auth/refresh", json={"refresh_token": token})


async def test_register_login_and_duplicate_email(client, make_user):
    await make_user("a@example.com")
    response = await client.post(
        f"{API}/auth/register",
        json={"email": "A@example.com", "full_name": "x", "password": PASSWORD},
    )
    assert response.status_code == 409
    assert (await login(client, "a@example.com", "wrongpass1")).status_code == 401
    assert (await login(client, "nobody@example.com")).status_code == 401


async def test_concurrent_registration_never_returns_500(client):
    body = {"email": "race@example.com", "full_name": "r", "password": PASSWORD}
    responses = await asyncio.gather(
        *[client.post(f"{API}/auth/register", json=body) for _ in range(5)]
    )
    assert sorted(r.status_code for r in responses) == [201, 409, 409, 409, 409]


async def test_login_is_rate_limited(client, make_user):
    await make_user("a@example.com")
    codes = [(await login(client, "a@example.com", "wrongpass1")).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    assert (await login(client, "a@example.com")).status_code == 429


async def test_refresh_rotates_and_reuse_revokes_the_session(client, make_user):
    user = await make_user("a@example.com")
    old = user.tokens["refresh_token"]
    new = (await refresh(client, old)).json()["refresh_token"]
    assert new != old
    assert (await refresh(client, old)).status_code == 401  # reuse
    assert (await refresh(client, new)).status_code == 401  # whole session revoked


async def test_logout_revokes_refresh_token(client, make_user):
    user = await make_user("a@example.com")
    token = user.tokens["refresh_token"]
    response = await client.post(f"{API}/auth/logout", json={"refresh_token": token})
    assert response.status_code == 204
    assert (await refresh(client, token)).status_code == 401


async def test_password_change_invalidates_all_tokens(client, make_user):
    user = await make_user("a@example.com")
    response = await client.post(
        f"{API}/auth/change-password",
        headers=user.headers,
        json={"current_password": PASSWORD, "new_password": "new-password-1"},
    )
    assert response.status_code == 200
    assert (await client.get(f"{API}/users/me", headers=user.headers)).status_code == 401
    assert (await refresh(client, user.tokens["refresh_token"])).status_code == 401
    assert (await login(client, "a@example.com", "new-password-1")).status_code == 200


async def test_disabled_user_cannot_use_or_refresh_tokens(client, make_user):
    user = await make_user("a@example.com")
    await sql("UPDATE users SET is_active = false")
    assert (await client.get(f"{API}/users/me", headers=user.headers)).status_code == 401
    assert (await refresh(client, user.tokens["refresh_token"])).status_code == 401


async def test_only_admins_can_see_other_users(client, make_user):
    a = await make_user("a@example.com")
    b = await make_user("b@example.com")
    admin = await make_user("admin@example.com", role="admin")
    other = (await client.get(f"{API}/users/me", headers=b.headers)).json()["id"]
    assert (await client.get(f"{API}/users", headers=a.headers)).status_code == 403
    assert (await client.get(f"{API}/users/{other}", headers=a.headers)).status_code == 403
    assert (await client.get(f"{API}/users", headers=admin.headers)).status_code == 200
