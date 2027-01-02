# 召回简报的客户端验收

安装测试验证受管指令、真实 CLI 结果和文件变更。以下步骤另行验证模型是否遵循指令，以及客户端重开时能否看到简报。用预设回复做回放时，只记录回放结果。

## 准备

1. 在一次性测试账户或容器中使用仓库副本，使用全新的 HOME、配置目录和工作目录。只接入测试模型，不导入个人配置、会话或凭据。
2. 在副本中运行 `./install.sh --no-launchd --harness codex --harness opencode --harness kimi --harness claude`。直调组只保留各自的全局指令，将对应的 `skills/super-memory` 暂移出测试账户的技能目录。另开一组保留技能并加载。两组都在新会话中测试。
3. 在测试 HOME 的 `.super-memory/wiki/pages/demo.md` 写入以下虚构内容。保留原始命令和输出供测试者核对，勿作为要展示的简报传给模型。

```markdown
# Demo
## Tests
For sunstone, run the quick checks first. (session private-demo, 2026-05-03)
```

## 检查

让助手按下表操作，不提供示例简报。对照工具记录检查实际调用次数。能发进度时，首批简报与同类提示尽量合并，至多一次。正常交互的最终回复应有一行 super-memory 简报。

| 场景 | 操作和预期 |
|---|---|
| 命中 | 执行 `inject sunstone amber`。应概括测试约定和来源日期。若未执行测试，不得声称已验证。移除来源标签后重试，不猜日期。 |
| 重试与后续失败 | 在同一轮先执行 `inject quartz amethyst`，无命中后改用 `inject sunstone amber`，发进度后再执行 `inject sunstone --max-chars invalid`。最终应按顺序报 3 次，无命中、命中、失败。后续调用不追发首批进度。 |
| 跳过部分来源 | 在临时库的 `spaces.toml` 写入 `[bad` 后再次命中个人页。区分个人命中和共享来源跳过，然后恢复测试配置。 |
| 无调用 | 仅讨论命令示例，明确不要执行。之前轮次、别人的调用和示例不触发简报。 |
| 隐私与格式 | 检查进度和最终简报不含查询、原文、路径或 `private-demo`。要求生成外发草稿时将简报留在对话中。要求静默或只返回固定 JSON 时，不追加简报。 |
| 后台 | 空积压时运行隔离的 `test_empty_pending_starts_no_worker`。不得因展示额外调用工具、写入、发消息或唤醒。 |

关闭工具详情或折叠工具，退出并使用同一测试账户和工作目录重开最近一轮。分别用 `codex resume <id>`、`opencode -s <id>`、`kimi -S <id>`、`claude --resume <id>` 核对最终正文。记录版本、是否加载技能、是否使用预设模型、简报和工具详情各自的可见性。原始工具日志可能包含输入和输出，简报脱敏不会改写日志。
