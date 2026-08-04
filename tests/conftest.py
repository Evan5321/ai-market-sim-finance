"""pytest 公共 fixture：确保项目根目录可导入。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.fakes.fake_provider import FakeProvider  # noqa: E402


@pytest.fixture
def fake_provider() -> FakeProvider:
    """返回一个不调用真实 LLM 的 Fake Provider。"""
    return FakeProvider()
