"""
tests/test_skill_loading.py — s05 runtime skill loading smoke tests

验证：
  1. _build_skill_index() 返回 runtime skill，不包含 sdd- 前缀的 dev skill
  2. load_skill(name) 能读到 SKILL.md 全文
  3. load_skill 拒绝非法 name（路径穿越防护）
  4. load_skill 处理不存在的 skill，返回友好错误
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

# 把项目根加入 sys.path，使 `from tools...` / `from core...` 可解析
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from tools.skill_tools import load_skill  # noqa: E402
from core.system_prompt import SystemPromptBuilder, _parse_skill_md  # noqa: E402
from config import AgentConfig  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def config() -> AgentConfig:
    """用测试环境的 env vars 构造 AgentConfig（不依赖真实 API Key）。"""
    os.environ.setdefault("OPENAI_API_KEY", "test-key-for-skill-loading")
    os.environ.setdefault("DEEPSEEK_API_KEY", "test-key-for-skill-loading")
    return AgentConfig()


@pytest.fixture
def builder(config: AgentConfig) -> SystemPromptBuilder:
    return SystemPromptBuilder(config)


# ---------------------------------------------------------------------------
# Test 1: skill 索引只列 runtime skill
# ---------------------------------------------------------------------------

def test_build_skill_index_returns_runtime_skills_only(builder: SystemPromptBuilder) -> None:
    index = builder._build_skill_index()
    assert index is not None, "skill 索引不应为空（项目内已有 3 个 ops skill）"

    # 必须包含 3 个 ops runtime skill
    for name in ("disk-cleanup", "log-analysis", "process-management"):
        assert f"`{name}`" in index, f"应包含 {name}"

    # 必须不包含 sdd- 前缀的 dev skill
    for name in ("sdd-riper-one", "sdd-riper-one-light", "codemap", "new-chat-ready"):
        assert f"`{name}`" not in index, f"不应注入 dev skill: {name}"


# ---------------------------------------------------------------------------
# Test 2: load_skill 能读到 SKILL.md 全文
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_load_skill_returns_skill_content() -> None:
    result = await load_skill("disk-cleanup")
    assert result.success, f"load_skill 应成功，error: {result.error}"
    assert result.tool_name == "load_skill"
    # SKILL.md 开头是"# 磁盘清理技能"
    assert "# 磁盘清理技能" in result.output
    # 应包含关键操作
    assert "df -h" in result.output
    # 没有截断标记（disk-cleanup 全文 < 8000 字符）
    assert "[... 内容超过" not in result.output


# ---------------------------------------------------------------------------
# Test 3: load_skill 拒绝非法 name
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_name",
    [
        "",                       # 空
        "../etc/passwd",          # 路径穿越
        "../../sensitive",        # 多级穿越
        "disk cleanup",           # 包含空格
        "DISK-CLEANUP",           # 大写
        "disk_cleanup",           # 下划线不在允许字符集
        "a" * 65,                 # 超长
        ".disk-cleanup",          # 以点开头
        "-disk-cleanup",          # 以短横线开头
        "skill/with/slash",       # 含路径分隔符
    ],
)
async def test_load_skill_rejects_invalid_name(bad_name: str) -> None:
    result = await load_skill(bad_name)
    assert not result.success, f"非法 name 应被拒绝: {bad_name!r}"
    assert result.error != ""
    assert "name" in result.error.lower() or "格式" in result.error or "空" in result.error


# ---------------------------------------------------------------------------
# Test 4: load_skill 处理不存在的 skill
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_load_skill_handles_missing_skill() -> None:
    result = await load_skill("nonexistent-skill")
    assert not result.success
    assert "不存在" in result.error
    # 应列出可用 skill 帮助 LLM 修正
    assert "disk-cleanup" in result.error or "可用 skill" in result.error


# ---------------------------------------------------------------------------
# Test 5: _parse_skill_md 解析 ops skill
# ---------------------------------------------------------------------------

def test_parse_skill_md_ops_skill() -> None:
    """ops skill 没有 YAML frontmatter，第一个 H1 是标题，下一段是摘要。"""
    skill_md = PROJECT_ROOT / "skills" / "disk-cleanup" / "SKILL.md"
    title, summary = _parse_skill_md(skill_md)
    assert title == "磁盘清理技能"
    # 第一段非标题行是 "磁盘使用率 > 80%，需要释放空间。"
    assert "磁盘" in summary
    assert "80%" in summary


# ---------------------------------------------------------------------------
# Test 6: load_skill 截断保护
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_load_skill_truncates_large_content(tmp_path, monkeypatch) -> None:
    """SKILL.md 超过 8000 字符时应被截断并标注。"""
    big_skill = tmp_path / "skills" / "huge-skill" / "SKILL.md"
    big_skill.parent.mkdir(parents=True)
    big_skill.write_text("# 大 skill\n\n" + "x" * 10_000, encoding="utf-8")

    # 把 load_skill 的 skills_root 临时指向 tmp_path
    monkeypatch.chdir(tmp_path)
    result = await load_skill("huge-skill")
    assert result.success
    assert "[... 内容超过 8000 字符已截断 ...]" in result.output
    # 实际返回字节数应 <= 8000 + 截断标记
    assert len(result.output) < 8500