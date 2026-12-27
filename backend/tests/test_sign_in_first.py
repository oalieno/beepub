"""The list of what is let past without a login (app/sign_in_first.py)
against the routes there are."""

import importlib
import pkgutil

from fastapi import APIRouter
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from app import routers
from app.deps import get_current_user


def _uses_a_login(dependant: Dependant) -> bool:
    return dependant.call is get_current_user or any(
        _uses_a_login(d) for d in dependant.dependencies
    )


def test_every_other_route_takes_the_apps_own_login():
    """A route that changes something and signs people in another way is
    turned away before it is asked, unless it is on the list. So: these
    are all there are, and each is under a path the list has."""
    others = set()
    for module in pkgutil.iter_modules(routers.__path__):
        found = importlib.import_module(f"app.routers.{module.name}")
        for router in vars(found).values():
            if not isinstance(router, APIRouter):
                continue
            for route in router.routes:
                assert isinstance(route, APIRoute)
                if route.methods <= {"GET", "HEAD"}:
                    continue
                if not _uses_a_login(route.dependant):
                    others.add((module.name, route.path))
    assert others == {
        ("auth", "/api/auth/register"),
        ("auth", "/api/auth/login"),
        ("auth", "/api/auth/refresh"),
        ("auth", "/api/auth/logout"),
        # (Both under /kosync, which main.py gives them.)
        ("kosync", "/users/create"),
        ("kosync", "/syncs/progress"),
    }
