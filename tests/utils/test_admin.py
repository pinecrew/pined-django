"""
`hide_related_actions` — every icon goes but the ones asked for.
"""

import pytest
from django import forms
from django.contrib.admin import AdminSite
from django.contrib.admin.widgets import RelatedFieldWidgetWrapper
from django.contrib.auth.models import Group, User

from pined.django.admin import hide_related_actions

ACTIONS = ("view", "add", "change", "delete")


@pytest.fixture
def field() -> forms.ModelChoiceField:
    """
    A related field the way the admin hands it over, with all four icons on.
    """

    rel = User._meta.get_field("groups").remote_field
    widget = RelatedFieldWidgetWrapper(
        forms.Select(),
        rel,
        AdminSite(),
        can_add_related=True,
        can_change_related=True,
        can_delete_related=True,
        can_view_related=True,
    )
    return forms.ModelChoiceField(queryset=Group.objects.none(), widget=widget)


def shown(field: forms.Field) -> set[str]:
    """
    The actions whose icons the widget still draws.
    """

    return {action for action in ACTIONS if getattr(field.widget, f"can_{action}_related")}


def test_the_fixture_starts_with_every_icon(field: forms.ModelChoiceField) -> None:
    """
    Otherwise a hidden icon proves nothing.
    """

    assert shown(field) == set(ACTIONS)


def test_no_keyword_hides_them_all(field: forms.ModelChoiceField) -> None:
    """
    The default is a bare select.
    """

    hide_related_actions(field)

    assert shown(field) == set()


@pytest.mark.parametrize("action", ACTIONS)
def test_each_keyword_leaves_its_own_icon(field: forms.ModelChoiceField, action: str) -> None:
    """
    One keyword, one icon left; the other three go.
    """

    hide_related_actions(field, **{f"can_{action}": True})

    assert shown(field) == {action}
