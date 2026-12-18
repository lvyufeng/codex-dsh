"""Apply only the DSH delegation section of the user's Codex instructions."""

from pathlib import Path
import os

HEADING = "# 所有本机 Codex 会话的 DSH 分工"
TEAM_GUIDANCE = "用 name 标识协作成员，按需用 after 声明依赖。仅在同一工作区同一目标的连续任务中复用 team 和成员名。"
OLD_INTRO = "当前 Codex 主会话负责推理、设计、分工、验收和决策，不另开 Codex 复核。简单任务直接完成。能减少上下文的执行工作优先委派本机 DSH（Octopus DeepSeek-V4.1-Flash，备选 MiniMax M4）。"
PREVIOUS = f"同一复杂目标用 dsh_swarm 一次指定目标、成员职责和互斥写入路径，优先用 review 写独立验收条件和边界用例。{TEAM_GUIDANCE}无关任务用 dsh_batch，单任务用 dsh_submit。指定 workspace 和必要相对路径，遵守项目约定，不传凭据、私有数据或权重。默认等完收短结果，按需取证，不重复取小补丁。返工复用原会话，最多两轮。主会话独立检查补丁、验证结果并接管冲突、超时或重复失败。仅用原生 MCP 工具（mcp__dsh__dsh_*），禁止通过命令行派发、查询、轮询或自行启动服务。工具不可用时由主会话接管，勿重复派发。"
VERSION_080 = f"同一复杂目标用 dsh_swarm 一次委派调查、修改、测试和返工，指定互斥写入范围和 review 验收条件。{TEAM_GUIDANCE}单任务用 dsh_submit，无关任务用 dsh_batch。传绝对 workspace、必要相对路径和已有回归 test，跨模块按需 isolation=project。仅发送获准内容，不传凭据、私有数据或权重。仅用原生 MCP 工具 tools.mcp__dsh__dsh_submit / dsh_swarm 等，已知签名不重复查 ALL_TOOLS。默认省略 wait_seconds 等完，一次收结果，不重复取补丁。主会话聚焦关键差异并独立验收，具体问题用 dsh_followup 原会话返工，最多两轮。冲突、超时、重复失败或工具不可用时主会话接管。禁止命令行派发、查询、轮询或自行启动服务。"
VERSION_082 = f"""当前 Codex 主会话负责意图、推理、设计、拆分、关键决策和最终验收，不另开 Codex 复核。目标是保证质量并降低每个成功任务的 Astra token。机械工作优先委派 DSH，文档、重命名和常规单文件用 Flash Max，多文件用 Flash Max Swarm，复杂算法或疑难缺陷用 M4 Max 和 Flash Max 协作。仅当直接完成明显更省 Astra 或需要接管时才直接执行。

同一目标优先一次委派调查、修改、验证与返工。仅用原生 MCP 工具，直接调用 tools.mcp__dsh__dsh_submit({{task,workspace,files,test}}) 或 tools.mcp__dsh__dsh_swarm({{task,workspace,members,review,test}})，只取 structuredContent.result。无关任务用 dsh_batch。workspace 绝对路径，文件相对路径，写入互斥。优先传已有回归 test，跨模块用 isolation=project。{TEAM_GUIDANCE}仅发送获准内容，禁止凭据、私有数据或权重。已知签名直接调用，缺参数时仅查单项并复用。默认等完，不轮询、不重读小补丁。Code Mode 纯等待用 yield_time_ms=120000，续等沿用同一 cell。主会话独立验收，具体缺陷用 dsh_followup 原会话返工，最多两轮。冲突、超时、重复失败或工具不可用时接管。禁止命令行派发、查询、轮询或自行启动服务。"""


VERSION_090 = f"""Codex 主会话负责意图、深度推理、设计、拆分、关键决策与独立验收，不另开 Codex 复核。凡可委派的调查、文档、修改、测试与返工，先派 DSH 再执行。先定验收条件、最小定位范围，首次直接编辑或大范围阅读前必须派发。不能以任务简单、自行更快为由跳过。仅在用户明确拒绝、内容受限、缺少工具、故障接管或任务确需主会话时直接做。不为凑次数派空任务。

仅用原生 MCP，单任务 Flash Max 直接调用 tools.mcp__dsh__dsh_submit({{task,workspace,files,test}})，只读加 mode:"inspect"。多文件用 tools.mcp__dsh__dsh_swarm({{task,workspace,members,review,test}})，疑难用 M4 Max 与 Flash Max 协作，无关任务用 dsh_batch。workspace 绝对路径，文件相对路径，写入互斥。{TEAM_GUIDANCE}禁止传凭据、私有数据或权重。一次交付调查、修改和验证，优先传已有回归 test，跨模块按需 isolation=project。已知签名直接调用，只取 structuredContent.result。默认等完，纯等待 yield_time_ms=120000，沿用同一 cell。小补丁不重读，大补丁 dsh_evidence({{job,source:"review"}})。独立核对完整变更与测试，缺陷用 dsh_followup 原会话返工最多两轮。冲突、超时或重复失败接管。禁止命令行派发、查询、轮询或自行启动服务。"""


VERSION_010 = VERSION_090.replace(
    "优先传已有回归 test，",
    "优先传已有回归 test，无测试的 Python 函数传 examples=[[文件,函数名,参数数组,期望值]] 验收边界，",
)


VERSION_011 = VERSION_010.replace(
    '只读加 mode:"inspect"', '只读加 mode:"inspect" 且 files 必须非空，纯文本只传 task'
).replace(
    "优先传已有回归 test，无测试的 Python 函数传 examples=[[文件,函数名,参数数组,期望值]] 验收边界",
    'test 仅填已有测试相对路径，禁填命令或占位符，inspect 省略 test。无现成测试按需求传 examples=[[文件,函数名,参数数组,期望值]]，Java/C 程序用 [文件,"main",[标准输入],准确输出]。失效提示先纠正，状态不明勿重派',
)

VERSION_0113 = VERSION_011.replace(
    "状态不明勿重派",
    "状态不明勿重派。长文档用 create 交付获批的完整文件或章节，勿止于建议。私有数据只在本地填充，让 DSH 用合成样例交付模板或生成器。合并独立读取，复用本地结果，分批写入后统一编译，迭代只回传异常与变更预览，最终验收完整成品",
)


POLICY = (
    VERSION_0113
    + "同一目标一次阻塞委派调查、实现、补测试和返工，Swarm 用 review 盲审。优先已有独立测试或行为样例，缺少时让 DSH 在授权范围内补自测。C++ 工程优先 isolation=project 和已知 build_target。不主动用 patch，仅用户明确免验时同时指定 skip_verification=true。勿中途轮询或重复取证。简单终端命令禁止由 Astra 生成，优先复用已核验命令，否则用 dsh_submit({task}) 让 DSH 只返回命令，Astra 审核权限、路径和风险后用授权工具执行。敏感值留本地，禁止直接执行未审查、截断或不完整的输出。"
)


def install(home):
    target = home / "AGENTS.md"
    home.mkdir(parents=True, exist_ok=True)
    text = target.read_text() if target.is_file() else ""
    if HEADING in text:
        head, section = text.split(HEADING, 1)
        own, sep, rest = section.partition("\n# ")
        # Migrate only the known generated paragraphs, preserving local additions.
        lines = own.splitlines(keepends=True)
        updated = POLICY.split("\n\n")
        for i, line in enumerate(lines):
            if line.rstrip() in (OLD_INTRO, VERSION_082.split("\n\n")[0]):
                lines[i] = updated[0] + "\n"
            elif line.rstrip() in (
                VERSION_0113.split("\n\n")[1],
                PREVIOUS,
                VERSION_080,
                VERSION_090.split("\n\n")[1],
                VERSION_010.split("\n\n")[1],
                VERSION_011.split("\n\n")[1],
                VERSION_011.split("\n\n")[1].replace(TEAM_GUIDANCE, ""),
                VERSION_082.split("\n\n")[1],
                VERSION_082.split("\n\n")[1].replace(TEAM_GUIDANCE, ""),
                VERSION_082.split("\n\n")[1].replace(
                    "Code Mode 纯等待用 yield_time_ms=120000，续等沿用同一 cell。", ""
                ),
                PREVIOUS.replace(TEAM_GUIDANCE, ""),
                updated[1].replace(TEAM_GUIDANCE, ""),
            ):
                lines[i] = updated[1] + "\n"
            elif line.startswith("同一复杂目标用 dsh_swarm") and line.rstrip().endswith(
                "插件未加载时用 ~/.local/bin/codex-dsh。"
            ):
                lines[i] = updated[1] + "\n"
            elif line.startswith(
                "保留当前 Codex 主会话做决策和验收。"
            ) and line.rstrip().endswith("开 Codex 会话复核。"):
                lines[i] = updated[0] + "\n"
            elif line.startswith(
                "保留当前 Codex 主会话做决策和验收。"
            ) and line.rstrip().endswith("不为复核另开 Codex 会话。"):
                lines[i] = updated[0] + "\n"
            elif line.startswith(
                "用 dsh_submit 派发，文件任务明确指定当前 workspace"
            ) and line.rstrip().endswith("由主会话接管。"):
                lines[i] = updated[1] + "\n"
        if "".join(lines) != own:
            target.write_text(
                head + HEADING + "".join(lines) + sep + rest, encoding="utf-8"
            )
        return
    with target.open("a", encoding="utf-8") as out:
        out.write(("\n\n" if text else "") + HEADING + "\n\n" + POLICY + "\n")


if __name__ == "__main__":
    install(Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")))
