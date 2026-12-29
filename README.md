# 好用的 AI skill

四个日常在用的 skill，装到自己电脑上的 AI 助手里就能用。Codex、Claude Code、ZCode、Antigravity 都支持；只装了其中一个也能用。

| Skill | 能帮你什么 | 怎么开口 |
|---|---|---|
| [four-books-thinking](four-books-thinking/) | 理思路、做取舍、改汇报、查原因、选图表 | “帮我理理思路”“帮我改改这段周报” |
| [first-principles](first-principles/) | 重大决定动手前，先查清真问题和后果 | “用第一性原理帮我把关这个方案” |
| [shared-memory](shared-memory/) | 同一个项目换哪个 AI 接手，都知道做到哪了 | “给这个项目建共用记忆” |
| [agent-cast](agent-cast/) | 让正在用的 AI 去叫另一个 AI 帮忙 | “让 GPT 看看我的方案” |

## 安装

把下面这句话发给你正在用的 AI 助手（要能操作本机文件的，网页聊天版不行）：

```text
帮我安装这个仓库里的 4 个 skill：https://github.com/ecowanwt/skills ，按 README 里“给 AI 的安装步骤”做，装完告诉我怎么用。
```

装好后新开一个对话，照上表开口就行，不用记命令。

- `shared-memory` 和 `agent-cast` 需要 Python 3.9 以上；`shared-memory` 的快照功能还需要 git。
- `agent-cast` 能叫到的，只有电脑上装了命令行版本并登录好的 AI。
- 想更新时，跟 AI 说“按 README 更新这几个 skill”。

<details>
<summary>给 AI 的安装步骤</summary>

1. 把仓库下载到临时目录，把 4 个 skill 文件夹复制到 `~/.agents/skills/`。同名文件夹已存在时先停下来问用户，不要直接覆盖。
2. 只给用户装了的工具挂上链接，已经存在的不动：
   - Codex：直接读 `~/.agents/skills/`，不用挂。
   - Claude Code：`~/.claude/skills/`
   - Antigravity：`~/.gemini/config/skills/`
   - ZCode：`~/.zcode/skills/`（来自第三方资料，没有实测；不生效就在 ZCode 的“设置 → 技能”里添加）
3. Windows 上建不了软链接时，改成复制文件夹，并告诉用户以后更新要一起更新。

macOS / Linux 示例（默认只挂 Claude Code，其他工具照着改 `LINK_TO`）：

```bash
LINK_TO="$HOME/.claude/skills"
TMP=$(mktemp -d) && git clone --depth 1 https://github.com/ecowanwt/skills.git "$TMP/skills"
mkdir -p "$HOME/.agents/skills" "$LINK_TO"
for s in four-books-thinking first-principles shared-memory agent-cast; do
  if [ -e "$HOME/.agents/skills/$s" ]; then echo "已存在，跳过：$s"; else cp -R "$TMP/skills/$s" "$HOME/.agents/skills/$s"; fi
  [ -e "$LINK_TO/$s" ] || ln -s "$HOME/.agents/skills/$s" "$LINK_TO/$s"
done
```

更新时：先比较本机版本和仓库版本，用户自己改过的地方先问再处理，然后替换 `~/.agents/skills/` 里对应的文件夹。

</details>

## 可选：让大决定自动过一遍 first-principles

不加也能用，直接开口就行。想让 AI 在重大改动前自动停下来跟你对齐，就把这一行加到它的全局规则里（Claude Code 是 `~/.claude/CLAUDE.md`，Codex 是 `~/.codex/AGENTS.md`，Antigravity 是 `~/.gemini/config/GEMINI.md`）：

```text
- 涉及架构调整、核心规则修改、新增自动化或重大方案选型时，动工前先用 first-principles 技能输出决策卡，跟我对齐后再做；查资料和可以随时撤回的小改直接做。
```

## 来源与协议

`agent-cast` 是[数字生命卡兹克](https://github.com/KKKKhazix/khazix-skills)的开源作品，按 MIT 协议收录，版本和改动见 [SOURCE.md](agent-cast/SOURCE.md)。其余三个是自己整理的，按 [MIT 协议](LICENSE) 开源：可以随便用、改、转发，保留版权声明就行。
