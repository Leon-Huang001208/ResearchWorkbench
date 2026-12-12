"""Unit tests for user groups and team shared read-only watchlists (R2-D3)."""

from __future__ import annotations

from pathlib import Path

from app.research_web.multiuser.accounts import AccountStore
from app.research_web.shared_templates import SharedTemplatesStore
from app.research_web.shared_watchlists import SharedWatchlistsStore


def test_user_group_persistence_and_template_group_filtering(tmp_path: Path):
    store = AccountStore(tmp_path / "accounts")
    user = store.create_user("alice", "password1234", "user")
    gov = store.update_user_governance(user.id, user_group="权益组")
    assert gov["user_group"] == "权益组"
    assert store.get_user_governance(user.id)["user_group"] == "权益组"

    tpl_store = SharedTemplatesStore(tmp_path / "shared")
    tpl_store.create_template(
        kind="skill",
        title="全员模板",
        content="# All",
        published_by="admin",
    )
    tpl_store.create_template(
        kind="skill",
        title="权益组专属",
        content="# Equity",
        target_groups=["权益组"],
        published_by="admin",
    )
    tpl_store.create_template(
        kind="skill",
        title="固收组专属",
        content="# FI",
        target_groups=["固收组"],
        published_by="admin",
    )

    eq_titles = [
        t["title"] for t in tpl_store.list_templates("skill", user_group="权益组", is_admin=False)
    ]
    assert set(eq_titles) == {"全员模板", "权益组专属"}
    fi_titles = [
        t["title"] for t in tpl_store.list_templates("skill", user_group="固收组", is_admin=False)
    ]
    assert set(fi_titles) == {"全员模板", "固收组专属"}
    admin_titles = [t["title"] for t in tpl_store.list_templates("skill", is_admin=True)]
    assert len(admin_titles) == 3


def test_shared_watchlists_crud_and_group_visibility(tmp_path: Path):
    wl = SharedWatchlistsStore(tmp_path / "shared")
    p_all = wl.create_watchlist(
        name="晨会核心池",
        symbols=["600519.sh", {"symbol": "000858.sz", "name": "五粮液"}],
        created_by="admin",
    )
    p_eq = wl.create_watchlist(
        name="权益重点跟踪",
        symbols=["300750.sz"],
        target_groups=["权益组"],
        created_by="admin",
    )
    assert [s["symbol"] for s in p_all["symbols"]] == ["600519.SH", "000858.SZ"]

    eq_visible = [p["id"] for p in wl.list_watchlists(user_group="权益组", is_admin=False)]
    assert set(eq_visible) == {p_all["id"], p_eq["id"]}

    other_visible = [p["id"] for p in wl.list_watchlists(user_group="固收组", is_admin=False)]
    assert other_visible == [p_all["id"]]

    updated = wl.update_watchlist(p_eq["id"], name="权益核心池")
    assert updated["name"] == "权益核心池"
    wl.delete_watchlist(p_eq["id"])
    assert len(wl.list_watchlists(is_admin=True)) == 1
