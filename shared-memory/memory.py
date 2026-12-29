#!/usr/bin/env python3
"""多个 AI 助手共用一份项目记忆：初始化、体检、快照。只用 Python 3.9+ 标准库。

用法（在项目根目录运行，或用 --root 指定）：
  memory.py init                     建 memory/，把共用规则接进 AGENTS.md 和 CLAUDE.md；不覆盖已有内容
  memory.py check                    开工时跑：体检 + 未闭环事项 + 最近 3 条进展（只读）
  memory.py check --since 15:00      再列出 15:00 后谁动过记忆文件
  memory.py snapshot                 存一份快照（需要 git；存在项目之外，不碰项目自己的 git）
  memory.py history [文件]           列出快照版本
  memory.py show <版本> <文件>       打印某个快照里的旧内容，不改动现有文件

check 的退出码：0 没有问题，1 有需要处理的问题。提示项不算问题。
"""
import argparse
import datetime as dt
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

HOME = Path.home()
START, END = "<!-- shared-memory:start -->", "<!-- shared-memory:end -->"
POINTER_MAX_BYTES = 2048            # 私有目录里只该有一句“记忆在哪”，超过这个大小多半写进了项目事实
AGENTS_WARN_BYTES = 20 * 1024       # 每次会话都全量加载，太长就该把明细移回专题
AGENTS_LIMIT_BYTES = 32 * 1024      # Codex 默认最多读这么多，超出的尾部读不到
INDEX_LINE_BYTES = 400
RECENT_ENTRIES = 3
SLACK_SECONDS = 1800
LINK_RE = re.compile(r"\]\(<?([^)#>]+?\.md)>?(?:#[^)]*)?\)")

RULES = """{start}
## 跨 AI 共用记忆（所有 AI 助手都按此执行）

- **只有一份：**本项目的记忆只存在 `memory/`，所有 AI 共用读写，改完即生效，没有同步步骤。各 AI 自己的私有记忆目录不写项目事实。在 git worktree 或副本里工作时，读写主目录的 `memory/`，不用副本里的。
- **开工按需读：**先运行 `{command} check`（只读），看问题、未闭环事项和最近进展。任务涉及哪个主题，就按关键词在 `memory/` 里找对应专题读，不必整份读完。脚本跑不了时，直接读 `memory/project-status.md` 和 `memory/progress-log.md` 开头。
- **收尾按事写：**一件事一条进展，同一件事的后续改原条，不新增。只记决定、口径变化、交付物和阶段变化；小修小补、问答和排错过程不记。改动落在项目目录之外的（线上表格、定时任务、聊天里拍板的结论），也要写明改了什么、在哪。
- **一处事实只写一处：**结论写进专题文件，`memory/MEMORY.md` 只写每个专题管什么和检索关键词，本文件只写规则和禁令。
- **防覆盖：**共用文件只做局部修改，不整份重写；会话开久了，改之前先重读。有实质写入后运行 `{command} snapshot`。
- **不写密钥：**密码、令牌、证件号等不进记忆，只写存放位置。
{end}
"""

TEMPLATES = {
    "MEMORY.md": """# 记忆索引

每行一个专题，只写它管什么和检索关键词，结论写在专题里。

- [项目现状](project-status.md)：目标、当前阶段、下一步
- [进展日志](progress-log.md)：未闭环事项和按时间倒序的进展
""",
    "project-status.md": """# 项目现状

- 目标：（待补）
- 当前阶段：（待补）
- 下一步：（待补）
""",
    "progress-log.md": """# 进展日志

## 未闭环

（暂无）

## 记录

最新的放最上面。每条以“### 日期 事情”开头，写清结果、产物在哪、谁做的。
""",
}


def read(path):
    return path.read_text("utf-8", "replace")


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def fmt(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M")


def own_command():
    """写进 AGENTS.md 的调用方式；尽量用 ~ 开头，换台电脑只要装在同样位置就能用。"""
    script = Path(os.path.abspath(__file__))
    try:
        shown = "~/" + script.relative_to(HOME).as_posix()
    except ValueError:
        shown = script.as_posix()
    if " " in shown:
        shown = f'"{script.as_posix()}"'
    return f"{'python' if os.name == 'nt' else 'python3'} {shown}"


def memory_files(root):
    paths = [p for p in (root / "memory").rglob("*.md") if p.is_file()]
    return sorted(paths) + [p for p in (root / "AGENTS.md", root / "CLAUDE.md") if p.is_file()]


# ---------- init ----------

def imports_agents(text):
    return re.search(r"(?m)^\s*@(\./)?AGENTS\.md\s*$", text) is not None


def init(root):
    if root == HOME or root == Path(root.anchor):
        sys.exit("请在具体的项目文件夹里初始化，不要在主目录或磁盘根目录运行。")
    memory = root / "memory"
    if memory.exists() and not memory.is_dir():
        sys.exit(f"{memory} 已存在但不是文件夹，没有做任何改动。")
    memory.mkdir(exist_ok=True)
    for name, text in TEMPLATES.items():
        path = memory / name
        if path.exists():
            print(f"保留 memory/{name}（已存在）")
        else:
            write(path, text)
            print(f"新建 memory/{name}")

    agents, claude = root / "AGENTS.md", root / "CLAUDE.md"
    old = read(agents) if agents.is_file() else ""
    if START in old:
        print("保留 AGENTS.md（共用规则已在里面）")
    else:
        rules = RULES.format(start=START, end=END, command=own_command())
        with open(agents, "a", encoding="utf-8", newline="\n") as f:
            f.write(("\n" if old.endswith("\n") else "\n\n") + rules if old else f"# 项目说明\n\n{rules}")
        print("在 AGENTS.md 末尾追加了共用规则" if old else "新建 AGENTS.md")

    if claude.exists() and claude.samefile(agents):
        print("保留 CLAUDE.md（和 AGENTS.md 是同一个文件）")
    elif not claude.exists():
        write(claude, "@AGENTS.md\n")
        print("新建 CLAUDE.md（引用 AGENTS.md）")
    elif imports_agents(read(claude)):
        print("保留 CLAUDE.md（已引用 AGENTS.md）")
    else:
        old = read(claude)
        with open(claude, "a", encoding="utf-8", newline="\n") as f:
            f.write(("" if old.endswith("\n") or not old else "\n") + "\n@AGENTS.md\n")
        print("在 CLAUDE.md 末尾追加了对 AGENTS.md 的引用；里面原有的项目规则其他 AI 看不到，需要共用的请移到 AGENTS.md")
    return 0


# ---------- check ----------

def broken_links(source):
    out = []
    for target in LINK_RE.findall(read(source)):
        if "://" not in target and not (source.parent / unquote(target)).exists():
            out.append(f"{source.name} 的链接失效：{target}")
    return out


def check_structure(root):
    problems, hints = [], []
    memory, agents, claude = root / "memory", root / "AGENTS.md", root / "CLAUDE.md"
    index = memory / "MEMORY.md"
    if index.is_file():
        text = read(index)
        problems += broken_links(index)
        linked = {(memory / unquote(t)).resolve() for t in LINK_RE.findall(text) if "://" not in t}
        for path in sorted(memory.rglob("*.md")):
            if path != index and path.resolve() not in linked:
                problems.append(f"专题没登记到索引：{path.relative_to(memory).as_posix()}")
        for line in text.splitlines():
            if line.startswith("- ") and len(line.encode()) > INDEX_LINE_BYTES:
                hints.append(f"索引行过长：{line[:24]}…只留管什么和关键词，结论写进专题")
    else:
        problems.append("memory/MEMORY.md 不存在")

    if agents.is_file():
        problems += broken_links(agents)
        if START not in read(agents):
            problems.append("AGENTS.md 里没有共用记忆规则：运行 init 补上")
        size = agents.stat().st_size
        if size >= AGENTS_LIMIT_BYTES:
            problems.append(f"AGENTS.md 有 {size} 字节，超过 Codex 默认读取上限 {AGENTS_LIMIT_BYTES}，尾部可能读不到")
        elif size >= AGENTS_WARN_BYTES:
            hints.append(f"AGENTS.md 有 {size} 字节，偏长：把数字、日期和案例移回专题")
    else:
        problems.append("AGENTS.md 不存在：运行 init 补上")
    if not claude.is_file():
        problems.append("CLAUDE.md 不存在，Claude Code 读不到共用规则：运行 init 补上")
    elif not (agents.is_file() and claude.samefile(agents)) and not imports_agents(read(claude)):
        problems.append("CLAUDE.md 没有引用 AGENTS.md：运行 init 补上")

    log = memory / "progress-log.md"
    if log.is_file():
        for path in sorted(memory.rglob("*.md")):
            if path not in (index, log) and path.stat().st_mtime > log.stat().st_mtime + SLACK_SECONDS:
                hints.append(f"{path.name} 比进展日志新，确认日志是否漏写")
    return problems, hints


def check_private(root, home):
    """Claude Code 的私有目录按项目路径命名，能准确对上；Codex、ZCode 只能按内容里有没有本项目路径来猜。"""
    problems, hints = [], []
    try:
        folder = home / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root)) / "memory"
        if folder.is_dir():
            for path in sorted(p for p in folder.rglob("*.md") if p.is_file()):
                if path.name not in ("MEMORY.md", "shared-memory-location.md") or path.stat().st_size > POINTER_MAX_BYTES:
                    problems.append(f"Claude Code 私有记忆里有内容：{path}。把项目事实并进 memory/，再问用户要不要删私有副本")
        for label, folder in (("Codex", home / ".codex/memories"), ("ZCode", home / ".zcode/cli/memories")):
            if folder.is_dir():
                for path in sorted(p for p in folder.rglob("*.md") if p.is_file()):
                    if path.stat().st_size > POINTER_MAX_BYTES and str(root) in read(path):
                        hints.append(f"{label} 私有记忆提到本项目：{path}。看看有没有该并进 memory/ 的事实")
    except PermissionError:
        hints.append("没有权限读其他 AI 的私有目录（多半在沙箱里），跳过这项")
    return problems, hints


def check_snapshot(root):
    repo = snapshot_repo(root)
    try:
        if not (repo / "HEAD").is_file():
            return ["还没有快照，误覆盖时找不回来：运行 snapshot"]
        done = git(repo, root, "log", "-1", "--format=%ct")
    except (PermissionError, FileNotFoundError):
        return ["读不到快照（没装 git，或在沙箱里），跳过这项"]
    if done.returncode or not done.stdout.strip():
        return ["快照是空的：运行 snapshot"]
    newest = max((p.stat().st_mtime for p in memory_files(root)), default=0)
    if newest - int(done.stdout.strip()) > SLACK_SECONDS:
        return [f"快照停在 {fmt(int(done.stdout.strip()))}，之后记忆又改过：运行 snapshot"]
    return []


def log_brief(root):
    log = root / "memory/progress-log.md"
    if not log.is_file():
        return []
    out = []
    for section in re.split(r"(?m)^## ", read(log)):
        if section.startswith("未闭环"):
            out += ["", "## " + section.strip()]
        elif section.startswith("记录"):
            entries = re.split(r"(?m)^### ", section)[1:]
            out += ["", f"## 最近进展（共 {len(entries)} 条，其余在 memory/progress-log.md）"]
            out += ["### " + e.strip() for e in entries[:RECENT_ENTRIES]]
    return out


def parse_since(value):
    now = dt.datetime.now()
    for form in ("%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            t = dt.datetime.strptime(value, form)
        except ValueError:
            continue
        return (t.replace(year=now.year, month=now.month, day=now.day) if form == "%H:%M" else t).timestamp()
    raise argparse.ArgumentTypeError("时间写成 HH:MM、YYYY-MM-DD 或 YYYY-MM-DD HH:MM")


def check(root, since, home):
    if not (root / "memory").is_dir():
        print("这个项目还没有共用记忆：先运行 init")
        return 1
    problems, hints = check_structure(root)
    more_problems, more_hints = check_private(root, home)
    problems += more_problems
    hints += more_hints + check_snapshot(root)
    print(f"记忆体检：问题 {len(problems)}，提示 {len(hints)}")
    for item in problems:
        print(f"- 问题：{item}")
    for item in hints:
        print(f"- 提示：{item}")
    if since is not None:
        changed = sorted((p for p in memory_files(root) if p.stat().st_mtime >= since),
                         key=lambda p: p.stat().st_mtime, reverse=True)
        print(f"\n指定时间后改过 {len(changed)} 份，用到的要重读：")
        for path in changed:
            print(f"  {fmt(path.stat().st_mtime)}  {path.relative_to(root).as_posix()}")
    print("\n".join(log_brief(root)))
    return 1 if problems else 0


# ---------- snapshot ----------

def snapshot_repo(root):
    tag = hashlib.sha256(str(root).encode()).hexdigest()[:10]
    return HOME / ".local/share/shared-memory" / f"{root.name}-{tag}.git"


def git(repo, root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", f"--git-dir={repo}", f"--work-tree={root}", "-c", "core.quotepath=false", *args],
                          cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")


def must(done):
    if done.returncode:
        sys.exit(f"git 出错：{done.stderr.strip()}")
    return done.stdout


def snapshot(root):
    if not (root / "memory").is_dir():
        sys.exit("这个项目还没有共用记忆：先运行 init")
    repo = snapshot_repo(root)
    if not (repo / "HEAD").is_file():
        repo.parent.mkdir(parents=True, exist_ok=True)
        must(subprocess.run(["git", "init", "-q", "--bare", str(repo)], capture_output=True, text=True))
        for key, value in (("core.bare", "false"), ("core.hooksPath", os.devnull), ("core.autocrlf", "false"),
                           ("commit.gpgsign", "false"), ("user.name", "memory-snapshot"),
                           ("user.email", "memory-snapshot@localhost")):
            must(git(repo, root, "config", key, value))
    # -f：就算项目的 .gitignore 忽略了 memory/，快照也要存
    now = {p.relative_to(root).as_posix() for p in memory_files(root)}
    tracked = {p for p in must(git(repo, root, "ls-files", "-z")).split("\0") if p}
    paths = sorted(now | tracked)
    if paths:
        must(git(repo, root, "add", "-A", "-f", "--", *paths))
    if not must(git(repo, root, "status", "--porcelain", "--untracked-files=no")).strip():
        print("没有变化，不用存")
        return 0
    must(git(repo, root, "commit", "-q", "-m", f"snapshot {dt.datetime.now():%Y-%m-%d %H:%M:%S}"))
    print(f"已存快照 {must(git(repo, root, 'rev-parse', '--short', 'HEAD')).strip()}")
    return 0


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="项目根目录，默认当前目录")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("init")
    p = sub.add_parser("check")
    p.add_argument("--since", type=parse_since)
    sub.add_parser("snapshot")
    p = sub.add_parser("history")
    p.add_argument("file", nargs="?")
    p = sub.add_parser("show")
    p.add_argument("version")
    p.add_argument("file")
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    if not root.is_dir():
        sys.exit(f"找不到文件夹：{root}")

    if args.action == "init":
        return init(root)
    if args.action == "check":
        return check(root, args.since, HOME)
    if args.action == "snapshot":
        return snapshot(root)
    repo = snapshot_repo(root)
    if not (repo / "HEAD").is_file():
        sys.exit("还没有快照")
    if args.action == "history":
        extra = ["--", args.file] if args.file else []
        print(must(git(repo, root, "log", "-30", "--format=%h  %cd", "--date=format:%Y-%m-%d %H:%M", *extra)), end="")
    else:
        print(must(git(repo, root, "show", f"{args.version}:{args.file}")), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
