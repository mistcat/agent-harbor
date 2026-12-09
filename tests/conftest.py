import pytest

from tests.rexserver import fakes, rex_server  # noqa: F401  (expose fixtures)


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: takes several seconds or more; still part of the default run")


@pytest.fixture
def world(tmp_path, rex_server, fakes):  # noqa: F811
    """The outcome tests' world (temp repo, private Rex server, fakes), with the server's sessions
    killed afterwards. Modules that define their own `world` (test_outcomes, test_agent_session)
    override this one."""
    from tests.test_outcomes import make_world

    yield make_world(tmp_path, rex_server, fakes)
    rex_server.kill_all()


@pytest.fixture(autouse=True)
def no_stream_on_the_real_rex(monkeypatch):
    """Tripwire: a RexLive built with the default `rex` (from PATH) would open an event stream on the user's real Rex
    server. In tests that lookup finds nothing, so only a test passing a private server's shim gets a stream."""
    import agent_panel.rexstream as rexstream
    monkeypatch.setattr(rexstream, "find_rex", lambda: None)
