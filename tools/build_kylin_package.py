"""
tools/build_kylin_package.py — 打 Kylin 服务器部署包

排除：
  - .git/                git 元数据
  - __pycache__/         Python 缓存
  - *.pyc / *.pyo        编译产物
  - .pytest_cache/       pytest 缓存
  - .ruff_cache/         ruff 缓存
  - .memory/             记忆存储
  - .audit/              审计日志
  - .snapshots/          快照
  - tests/.scenario-runs/   测试产物
  - ops_agent.db         SQLite
  - *.tar.gz / *.zip     已有压缩包
  - .deploy-staging-*    部署暂存
  - .task_outputs/       临时输出
  - web/node_modules/    前端依赖
  - web/dist/            前端构建产物
  - mydocs/codemap/      个人 codemap（不入仓的本地）
"""
from __future__ import annotations

import argparse
import os
import sys
import zipfile
from pathlib import Path

EXCLUDE_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".memory",
    ".audit",
    ".snapshots",
    ".deploy-staging-20260719",
    ".task_outputs",
    "node_modules",
    "dist",
    ".venv",
    "venv",
    ".claude",  # 项目本地 claude 配置（避免覆盖服务器配置）
    "mydocs/codemap",  # 个人本地 codemap
}

EXCLUDE_FILES = {
    "ops_agent.db",
    "ops_agent.db-wal",
    "ops_agent.db-shm",
}

EXCLUDE_SUFFIXES = {
    ".pyc", ".pyo", ".pyd",
    ".tar.gz", ".zip",
}


def _should_skip(path: Path, root: Path) -> bool:
    rel = path.relative_to(root)
    parts = rel.parts
    # 排除目录
    for p in parts:
        if p in EXCLUDE_DIRS:
            return True
    # 排除文件
    if path.name in EXCLUDE_FILES:
        return True
    if path.suffix in EXCLUDE_SUFFIXES:
        return True
    return False


def build_zip(source_dir: Path, output_path: Path) -> int:
    source_dir = source_dir.resolve()
    output_path = output_path.resolve()
    if output_path.exists():
        output_path.unlink()
    n = 0
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED,
                         compresslevel=6) as zf:
        for path in sorted(source_dir.rglob("*")):
            if path.is_dir():
                continue
            if _should_skip(path, source_dir):
                continue
            arcname = path.relative_to(source_dir).as_posix()
            zf.write(path, arcname)
            n += 1
    return n


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--source", default=".", help="源目录")
    p.add_argument("--output", default="ops-agent-kylin-20260719-p1.zip",
                   help="输出 zip 路径")
    args = p.parse_args()

    src = Path(args.source)
    out = Path(args.output)
    print(f"build_zip | source={src} | output={out}")
    n = build_zip(src, out)
    size_mb = out.stat().st_size / 1024 / 1024
    print(f"build_zip | files={n} | size={size_mb:.2f} MB | output={out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())