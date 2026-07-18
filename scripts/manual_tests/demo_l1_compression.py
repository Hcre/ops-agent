"""
scripts/manual_tests/demo_l1_compression.py — 真实 bash 命令模拟对话，展示 L1 压缩效果
"""

import json
import subprocess
import sys
import os
import uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.context_compressor import ContextCompressor


def exec_bash(cmd: str) -> str:
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
        return r.stdout or r.stderr
    except subprocess.TimeoutExpired:
        return f"[timeout] {cmd}"
    except Exception as e:
        return f"[error] {e}"


def make_user_msg(text, turn):   return {"role":"user","content":text,"_turn":turn}
def make_assistant(text, turn, reasoning=""):
    m = {"role":"assistant","content":text,"_turn":turn}
    if reasoning:
        m["reasoning_content"] = reasoning
    return m

def make_tool_call(text, tool, cmd, turn):
    return {"role":"assistant","content":text,"_turn":turn,
            "tool_calls":[{"id":f"c_{uuid.uuid4().hex[:4]}",
                           "function":{"name":tool,
                                       "arguments":json.dumps({"cmd":cmd})}}]}

def make_tool_result(output, tool, cmd, turn):
    return {"role":"tool","content":output,"_turn":turn,
            "_tool_call_name":tool,"_cmd":cmd}


def header(text):
    print(f"\n{'='*60}")
    print(f"  {text}")
    print(f"{'='*60}")


def simulate():
    compressor = ContextCompressor(session_id="demo-real", context_limit=200000)
    msgs = []

    # ── Turn 1: 扫大文件（输出大概率 > 8KB）──
    header("Turn 1: 扫描大文件")
    msgs.append(make_user_msg("帮我找一下 WSL 环境里有哪些大文件", turn=1))
    compressor.on_message_added(msgs[-1])

    cmd1 = "find / -type f -size +50M 2>/dev/null | head -100"
    msgs.append(make_tool_call("扫描大文件", "exec_bash", cmd1, turn=1))
    compressor.on_message_added(msgs[-1])

    raw1 = exec_bash(cmd1)
    print(f"  原始输出: {len(raw1)} chars")

    op1 = uuid.uuid4().hex[:8]
    persisted1 = compressor.maybe_persist(op1, raw1, "exec_bash", cmd1)
    short = "落盘" if persisted1 != raw1 else "保留原文"
    print(f"  L1a 后: {len(persisted1)} chars ({short})")

    msgs.append(make_tool_result(persisted1, "exec_bash", cmd1, turn=1))
    compressor.on_message_added(msgs[-1])

    msgs.append(make_assistant(
        "扫描完成，找到了几个大文件。", turn=1,
        reasoning="用户要求扫描大文件，使用find命令扫描全系统>50M文件，找到了一些Windows镜像、Docker数据等大文件。"))
    compressor.on_message_added(msgs[-1])
    print(f"  tokens={compressor._running_tokens}  ratio={compressor.token_usage_ratio():.1%}")

    # ── Turn 2: 看进程树 ──
    header("Turn 2: 查看进程")
    msgs.append(make_user_msg("看看当前运行了哪些进程", turn=2))
    compressor.on_message_added(msgs[-1])

    cmd2 = "ps aux --sort=-%mem | head -30"
    msgs.append(make_tool_call("查看进程", "exec_bash", cmd2, turn=2))
    compressor.on_message_added(msgs[-1])

    raw2 = exec_bash(cmd2)
    print(f"  原始输出: {len(raw2)} chars")

    op2 = uuid.uuid4().hex[:8]
    persisted2 = compressor.maybe_persist(op2, raw2, "exec_bash", cmd2)
    print(f"  L1a 后: {len(persisted2)} chars ({'落盘' if persisted2 != raw2 else '保留原文'})")

    msgs.append(make_tool_result(persisted2, "exec_bash", cmd2, turn=2))
    compressor.on_message_added(msgs[-1])

    msgs.append(make_assistant(
        "进程列表已获取，一切正常。", turn=2,
        reasoning="查看当前所有进程，按内存排序前30。发现有VS Code、WSL进程、Claude Code等正在运行，没有异常进程。"))
    compressor.on_message_added(msgs[-1])
    print(f"  tokens={compressor._running_tokens}  ratio={compressor.token_usage_ratio():.1%}")

    # ── Turn 3: 查看根目录大小 ──
    header("Turn 3: 查看磁盘使用")
    msgs.append(make_user_msg("磁盘使用情况怎么样", turn=3))
    compressor.on_message_added(msgs[-1])

    cmd3 = "df -h"
    msgs.append(make_tool_call("查看磁盘", "exec_bash", cmd3, turn=3))
    compressor.on_message_added(msgs[-1])

    raw3 = exec_bash(cmd3)
    print(f"  原始输出: {len(raw3)} chars")

    op3 = uuid.uuid4().hex[:8]
    persisted3 = compressor.maybe_persist(op3, raw3, "exec_bash", cmd3)
    print(f"  L1a 后: {len(persisted3)} chars ({'落盘' if persisted3 != raw3 else '保留原文'})")

    msgs.append(make_tool_result(persisted3, "exec_bash", cmd3, turn=3))
    compressor.on_message_added(msgs[-1])

    msgs.append(make_assistant("磁盘空间充裕。", turn=3))
    compressor.on_message_added(msgs[-1])
    print(f"  tokens={compressor._running_tokens}  ratio={compressor.token_usage_ratio():.1%}")

    # ── L1b 微压缩 ──
    header("L1b 微压缩 (current_turn=3)")
    print(f"  压缩前: msgs={len(msgs)}  tokens={compressor._running_tokens}")
    compressor.micro_compact(msgs, current_turn=3)
    print(f"  压缩后: msgs={len(msgs)}  tokens={compressor._running_tokens}")

    # ── 消息快照 ──
    header("消息快照")
    for i, m in enumerate(msgs):
        role = m["role"]
        turn = m.get("_turn","?")
        c = m.get("content","")
        if len(c) > 150:
            c = c[:150] + "..."
        print(f"  [{i:2d}] t={turn} {role:11s} | {c}")

    # ── 落盘文件 ──
    header("落盘文件")
    for f in sorted(compressor._output_dir.iterdir()):
        print(f"  {f.name}  ({f.stat().st_size} bytes)")


if __name__ == "__main__":
    simulate()
