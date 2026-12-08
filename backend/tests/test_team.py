"""Stage 3: team invitations and roles, workspaces, profile, sign-out everywhere and account deletion."""
import re

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.db.models import Organization, User
from app.db.session import system_session
from app.main import app
from conftest import last_email
from test_api_flow import H, make_channel, new_client


def invite_token(email: str) -> str:
    return re.search(r"token=([\w-]+)", last_email(email)["text"]).group(1)


def org_id(c) -> str:
    return c.get("/api/auth/me").json()["organization"]["id"]


def test_invite_new_person_joins_workspace_with_role(uid):
    owner = new_client(uid, "Agency")
    email = f"new{uid()}@example.com"
    r = owner.post("/api/team/invites", json={"email": email, "role": "analyst"}, headers=H)
    assert r.status_code == 200, r.text
    assert [i["email"] for i in owner.get("/api/team/invites").json()] == [email]
    token = invite_token(email)

    guest = TestClient(app)
    info = guest.get(f"/api/invites/{token}").json()
    assert info == {"workspace": "Agency", "email": email, "role": "analyst", "has_account": False}
    r = guest.post("/api/invites/accept", headers=H, json={"token": token, "password": "long enough pw 1",
                                                          "first_name": "Ana", "last_name": "Lyst"})
    assert r.status_code == 200, r.text
    me = guest.get("/api/auth/me").json()
    assert me["role"] == "analyst" and me["organization"]["id"] == org_id(owner) and me["email_verified"]

    # The link is single-use.
    assert guest.get(f"/api/invites/{token}").status_code == 404
    # Analysts can read but not change content, publish, or manage the team.
    assert guest.get("/api/channels").status_code == 200
    assert guest.post("/api/channels", json={"name": "X", "niche": "Facts"}, headers=H).status_code == 403
    assert guest.post("/api/team/invites", json={"email": "x@example.com"}, headers=H).status_code == 403
    names = {m["email"]: m["role"] for m in owner.get("/api/team/members").json()}
    assert names[email] == "analyst"


def test_existing_user_accepts_and_switches_workspace(uid):
    owner = new_client(uid, "Studio")
    other = new_client(uid, "Own")
    other_email = other.get("/api/auth/me").json()["email"]
    owner.post("/api/team/invites", json={"email": other_email, "role": "publisher"}, headers=H)
    token = invite_token(other_email)
    assert TestClient(app).get(f"/api/invites/{token}").json()["has_account"] is True
    assert other.post("/api/invites/accept", json={"token": token, "password": "wrong"}, headers=H).status_code == 401
    r = other.post("/api/invites/accept", json={"token": token, "password": "correct horse 123"}, headers=H)
    assert r.status_code == 200, r.text
    assert other.get("/api/auth/me").json()["organization"]["name"] == "Studio"
    ws = other.get("/api/account/workspaces").json()
    assert {w["name"] for w in ws} == {"Studio", "Own"}
    own = next(w for w in ws if w["name"] == "Own")
    assert other.post("/api/account/switch-workspace", json={"org_id": own["id"]}, headers=H).status_code == 200
    assert other.get("/api/auth/me").json()["organization"]["name"] == "Own"
    # Cannot switch into a workspace you do not belong to.
    stranger = new_client(uid, "Stranger")
    assert other.post("/api/account/switch-workspace", json={"org_id": org_id(stranger)},
                      headers=H).status_code == 404


def test_role_rules(uid):
    owner = new_client(uid, "Roles")
    email = f"adm{uid()}@example.com"
    owner.post("/api/team/invites", json={"email": email, "role": "admin"}, headers=H)
    adm = TestClient(app)
    adm.post("/api/invites/accept", headers=H, json={"token": invite_token(email), "password": "long enough pw 1",
                                                    "first_name": "Ad", "last_name": "Min"})
    owner_id = owner.get("/api/auth/me").json()["id"]
    # Admins cannot create owners or demote the owner.
    assert adm.post("/api/team/invites", json={"email": "o@example.com", "role": "owner"}, headers=H).status_code == 403
    assert adm.put(f"/api/team/members/{owner_id}", json={"role": "editor"}, headers=H).status_code == 403
    # The last owner cannot step down or leave.
    assert owner.put(f"/api/team/members/{owner_id}", json={"role": "admin"}, headers=H).status_code == 409
    assert owner.delete(f"/api/team/members/{owner_id}", headers=H).status_code == 409
    adm_id = adm.get("/api/auth/me").json()["id"]
    assert owner.put(f"/api/team/members/{adm_id}", json={"role": "editor"}, headers=H).status_code == 200
    # Editors cannot publish.
    assert adm.post("/api/publishing/jobs/00000000-0000-0000-0000-000000000000/retry", headers=H).status_code == 403
    assert owner.delete(f"/api/team/members/{adm_id}", headers=H).status_code == 200
    assert adm.get("/api/auth/me").status_code == 401


def test_profile_and_logout_everywhere(uid):
    c = new_client(uid, "Me")
    r = c.put("/api/account/profile", headers=H, json={"first_name": "Mehr", "last_name": "K",
                                                       "company_name": "Acme", "country": "sa"})
    assert r.status_code == 200, r.text
    me = c.get("/api/auth/me").json()
    assert me["full_name"] == "Mehr K" and me["country"] == "SA"
    second = TestClient(app)
    second.cookies.update(c.cookies)
    assert second.get("/api/auth/me").status_code == 200
    import time
    time.sleep(1.1)  # tokens carry whole-second timestamps
    assert c.post("/api/account/logout-all", headers=H).status_code == 200
    assert second.get("/api/auth/me").status_code == 401


def test_delete_account_removes_solo_workspace(uid, tmp_path):
    c = new_client(uid, "Gone")
    make_channel(c)
    oid = org_id(c)
    email = c.get("/api/auth/me").json()["email"]
    assert c.post("/api/account/delete", json={"password": "correct horse 123", "confirm": "nope"},
                  headers=H).status_code == 422
    assert c.post("/api/account/delete", json={"password": "bad", "confirm": "DELETE"}, headers=H).status_code == 401
    r = c.post("/api/account/delete", json={"password": "correct horse 123", "confirm": "DELETE"}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["workspaces_deleted"] == 1
    with system_session() as s:
        assert s.get(Organization, oid) is None
        assert s.scalar(select(User).where(User.email == email)) is None
    assert c.get("/api/auth/me").status_code == 401


def test_sole_owner_with_team_must_hand_over_first(uid):
    owner = new_client(uid, "Busy")
    email = f"ed{uid()}@example.com"
    owner.post("/api/team/invites", json={"email": email, "role": "editor"}, headers=H)
    TestClient(app).post("/api/invites/accept", headers=H, json={"token": invite_token(email),
                                                                 "password": "long enough pw 1",
                                                                 "first_name": "Ed", "last_name": "It"})
    r = owner.post("/api/account/delete", json={"password": "correct horse 123", "confirm": "DELETE"}, headers=H)
    assert r.status_code == 409 and "owner" in r.text


def test_platform_admin_cannot_delete_self(uid):
    c = new_client(uid, "Plat")
    with system_session() as s:
        s.execute(update(User).where(User.email == c.get("/api/auth/me").json()["email"]).values(is_superadmin=True))
    r = c.post("/api/account/delete", json={"password": "correct horse 123", "confirm": "DELETE"}, headers=H)
    assert r.status_code == 409


def test_invitations_are_private_to_workspace(uid):
    a, b = new_client(uid, "A"), new_client(uid, "B")
    a.post("/api/team/invites", json={"email": f"x{uid()}@example.com", "role": "editor"}, headers=H)
    inv = a.get("/api/team/invites").json()[0]
    assert b.get("/api/team/invites").json() == []
    assert b.delete(f"/api/team/invites/{inv['id']}", headers=H).status_code == 404
