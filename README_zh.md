# codex-dsh

[English](README.md) · [安装配置](docs/installation.md) · [工具用法](docs/usage.md) · [贡献指南](CONTRIBUTING.md)

让 Codex 保留推理、设计、分工与最终验收，把查阅文件、修改代码和按测试结果返工交给 DeepSeek Harness（DSH）。Codex 通过原生 MCP 工具派发任务，插件通过 ACP 管理独立的工作会话。

主会话默认只接收摘要、检查结果和小补丁。需要复核细节时，可以按任务 ID 调取指定证据。

默认先把可委派的工作交给 DSH，再开展大范围调查或直接编辑。启用[本地钩子](docs/installation.md#delegation-hooks)后，开发任务开始时会提示派发，跳过委派时首次直接编辑会被拦一次。钩子本身不会向模型发送代码。

**0.10.0 验证更新**　自动模式和显式编辑都会查找配套测试。无现成测试时可传入 [Python 验收样例](docs/usage.md#independent-examples-and-patch-supplied-tests)。随补丁提交的测试单列为自测。单任务要跳过执行测试时请用 `mode="patch"`。

**0.11.3** 自动冻结 Python 测试的本地依赖，分开运行原版回归与补丁测试，允许针对部分测试收集错误自动返工。[验证细节](docs/usage.md#automatic-verification)

**0.11.2** 分开计算 ACP 排队与执行时间。确认执行超时且清理成功后，可在原会话中继续一次。[超时与恢复](docs/usage.md)

**0.11.0** 支持 [Java 和 C 独立程序验收](docs/usage.md#standalone-java-and-c)，新增派发错误提示、无任务 ID 返回与长时间闲置后的缓存统计。`test` 只填已有测试相对路径，没有就省略。

## 快速安装

已验证的环境为 Linux、Git、Python 3.12、支持插件的 Codex CLI 和已配置的 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)。**目前要求 DSH Web 配置中有 Octopus 提供商和支持 Max 的模型路由。** 安装前请查看[环境要求](docs/installation.md#prerequisites)。

```sh
git clone https://github.com/lvyufeng/codex-dsh.git
cd codex-dsh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
CODEX_DSH_MCP_PYTHON="$PWD/.venv/bin/python" \
CODEX_DSH_WORKER_PYTHON="$PWD/.venv/bin/python" ./install.sh
```

安装器会注册用户级 MCP 服务、安装本地插件，并更新 Codex 用户目录的分工规则。安装后请保留仓库目录。详见[配置改动与卸载](docs/installation.md#what-changes)。

在 Codex 中打开仓库，先尝试一个只读任务。

> 用 dsh_submit 的 inspect 模式读取当前工作区的 README.md，用三点总结安装要求，不要修改文件。

只发送获准交给模型提供商的文件和诊断信息。模型调用可能产生费用。

## 使用方式

| 目标 | 工具 |
| --- | --- |
| 只读分析、编辑、修复 | `dsh_submit` |
| 批量执行互不依赖的任务 | `dsh_batch` |
| 围绕同一目标并行执行、协商和独立审查 | `dsh_swarm` |
| 收取结果、查看证据、续接或取消任务 | `dsh_result`、`dsh_evidence`、`dsh_followup`、`dsh_cancel` |
| 刷新本地协作看板 | `dsh_dashboard` |

常规任务默认使用选定文件的隔离快照，自动匹配同名测试。没有匹配测试时，符合条件的任务会增加独立盲审。盲审不能替代测试。跨模块任务可以选择项目模式，在独立 Git 工作树检查结果。持续任务可以通过命名团队复用 ACP 会话。同一个团队最多四名成员，包含可选的独立审查员。

## 看板

让 Codex 调用 `dsh_dashboard` 并打开返回的 HTML 文件。可选的[本机统计](docs/usage.md#optional-astra-accounting)会显示最近一小时分会话的 Astra 用量、派发比例、工具查找和收结果后的消耗。以下预览使用合成数据。

![任务记录、成员依赖与验证结果](assets/dashboard.png)

[验证记录](docs/verification.md)列出了各次实验的统计范围。派发与收取结果时节省的 token 比例不能直接代表完整任务的节省比例。

## 许可

自有代码采用 [MIT 许可证](LICENSE)。内置的第三方组件保留[原始许可证](plugins/dsh/vendor/LICENSE)和[来源说明](plugins/dsh/vendor/NOTICE.md)。
