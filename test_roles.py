"""Смоук мульти-ролей и маскировки VIP (без живой БД)."""
from app.core.roles import (
    ROLE_STUDENT,
    ROLE_TEACHER,
    ROLE_UCH_OTDEL,
    ROLE_VIP,
    can_see_vip,
    compute_primary,
    has_role_sync,
    mask_vip_for_viewer,
    normalize_role,
)


def test_normalize_admin_alias():
    assert normalize_role("admin") == ROLE_UCH_OTDEL
    assert normalize_role("uch_otdel") == ROLE_UCH_OTDEL


def test_compute_primary():
    assert compute_primary({ROLE_STUDENT, ROLE_VIP}) == ROLE_VIP
    assert compute_primary({ROLE_TEACHER, ROLE_UCH_OTDEL}) == ROLE_UCH_OTDEL
    assert compute_primary({"admin", ROLE_TEACHER}) == ROLE_UCH_OTDEL


def test_has_role_alias():
    assert has_role_sync({"admin"}, "uch_otdel")
    assert has_role_sync({"uch_otdel"}, "admin")
    assert has_role_sync({"starosta"}, "starosta")


def test_vip_mask():
    role, vip = mask_vip_for_viewer({ROLE_TEACHER}, ROLE_VIP, True)
    assert role == ROLE_STUDENT and vip is False
    role, vip = mask_vip_for_viewer({ROLE_UCH_OTDEL}, "student", True)
    assert vip is False
    role, vip = mask_vip_for_viewer({"starosta"}, ROLE_VIP, True)
    assert vip is True
    assert can_see_vip({"founder"}) is True
    assert can_see_vip({ROLE_TEACHER}) is False


if __name__ == "__main__":
    test_normalize_admin_alias()
    test_compute_primary()
    test_has_role_alias()
    test_vip_mask()
    print("ok")
