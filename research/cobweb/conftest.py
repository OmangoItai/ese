"""两组专项读取同一轮新生成的六场原生记录。破坏性检查各用副本。"""
import pytest

from research.cobweb.cobweb import experiment, initial_world
from research.cobweb.recording import run_suite


@pytest.fixture(scope="session")
def cobweb_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("cobweb")
    run_suite(out, initial_world(), experiment)
    return out
