from datetime import date

import pytest

from tally_compliance_mcp.config import load_config
from tally_compliance_mcp.tally import Books
from tally_compliance_mcp.testing import ComplianceMockServer, clean_books, dirty_books, sample_config

OCT = (date(2025, 10, 1), date(2025, 10, 31))


@pytest.fixture
def dirty_server():
    with ComplianceMockServer(dirty_books()) as srv:
        yield srv


@pytest.fixture
def clean_server():
    with ComplianceMockServer(clean_books()) as srv:
        yield srv


def make_cfg(server, tmp_path, **extra):
    from tally_compliance_mcp.config import deep_merge

    return load_config(overrides=deep_merge(sample_config(str(tmp_path / "out"), server.port), extra), use_env=False)


@pytest.fixture
def cfg(dirty_server, tmp_path):
    return make_cfg(dirty_server, tmp_path)


@pytest.fixture
def books(cfg):
    return Books(cfg)


@pytest.fixture
def clean(clean_server, tmp_path):
    c = make_cfg(clean_server, tmp_path)
    return Books(c), c
