"""N4: the suite drops and recreates databases, so it needs an explicit, isolated target."""

import pytest

from tests.conftest import pg_target, recreate_database

DEV = "postgresql+psycopg://helix:helix@localhost:5432"


def test_a_missing_target_is_refused() -> None:
    with pytest.raises(pytest.UsageError, match="TEST_PG"):
        pg_target({})


@pytest.mark.parametrize(
    "url",
    [
        DEV,
        "postgresql+psycopg://helix:helix@127.0.0.1:5432",
        "postgresql+psycopg://helix:helix@[::1]:5432",
        "postgresql+psycopg://helix:helix@localhost",  # no port means 5432
        "postgresql+psycopg://helix:helix@host.docker.internal:5432",
    ],
)
def test_the_developer_database_port_is_refused(url: str) -> None:
    with pytest.raises(pytest.UsageError, match="developer"):
        pg_target({"TEST_PG": url})


def test_ci_may_use_its_own_ephemeral_service_on_5432() -> None:
    assert pg_target({"TEST_PG": DEV, "CI": "true"}) == DEV


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://helix:helix@localhost:15432",  # the helix-e2e project
        "postgresql+psycopg://helix:helix@devagent-pg-1a2b:5432",  # the devagent sandbox service
    ],
)
def test_isolated_targets_are_accepted(url: str) -> None:
    assert pg_target({"TEST_PG": url}) == url


def test_only_databases_named_test_are_recreated() -> None:
    with pytest.raises(ValueError, match="_test"):
        recreate_database("helix")
