# LangGraph Planner–Executor「Plan Mode」示例

一个使用 LangGraph 与 LangChain 的最小化“计划—执行”工作流，复刻 Cursor Composer 的 Plan Mode 思想：先让 LLM 产出严格的结构化计划，再按步骤循环执行，每步只聚焦一个目标并通过工具完成，完成后明确回复 `STEP_DONE`。

## 特性
- 两阶段：Planner（规划）→ Executor（执行，循环）
- 结构化计划：`Plan`（包含多个 `PlanStep`）
- 工具三件套：`list_files`、`read_file`、`write_file`
- 路由逻辑：工具调用 → `ToolNode`；`STEP_DONE` → 进入下一步；步骤完成即终止
- 单文件脚本：`agent_plan_mode.py`

## 环境与依赖
- Python 3.10+
- 依赖安装：
  - `pip install -U langchain langgraph langchain-openai`
  - 可选：`pip install pydantic`
- OpenAI Key：
  - Windows PowerShell：`$env:OPENAI_API_KEY="your_api_key"`

## 运行
```bash
python agent_plan_mode.py
```
脚本会构建并运行工作流，默认示例请求是创建一个简单的 Flask 应用（写入 `app.py` 与 `requirements.txt`），进程结束时打印 `✅ Workflow Finished!`。

## 文件结构
- `agent_plan_mode.py`：核心实现（节点、工具、路由、图装配与运行）
- `README.md`：说明文档（本文件）

## 架构概览
- 数据结构
  - `PlanStep`：包含 `step_id` 与 `description`
  - `Plan`：包含 `steps: List[PlanStep]`
  - `AgentState`：共享状态，含 `messages / plan / current_step_index / final_response`
- 工具
  - `list_files(directory=".")`：遍历项目结构，忽略 `.git` 与 `__pycache__`
  - `write_file(filepath, content)`：写入文本，自动创建父目录
  - `read_file(filepath)`：读取文本，文件不存在返回 `"File not found."`
- 节点
  - `planner_node(state)`：
    - 通过 `llm.with_structured_output(Plan)` 生成严格的 `Plan`
    - 打印计划摘要，返回 `plan` 与 `current_step_index=0`
  - `executor_node(state)`：
    - 仅聚焦当前步骤：在 `SystemMessage` 指示“只做当前一步”
    - 绑定工具 `tools`，调用模型，等待工具调用或 `STEP_DONE`
    - 所有步骤完成则返回 `final_response="All steps completed."`
- 路由
  - `should_continue(state)`：
    - `tool_calls` → `"tools"`
    - 包含 `"STEP_DONE"` → `"next_step"`
    - 否则 → `"executor"`
  - `next_step_node(state)`：将 `current_step_index += 1`
  - `check_finished(state)`：若 `current_step_index >= len(plan)` → `"end"`，否则 `"executor"`
- 图装配
  - 节点：`planner`、`executor`、`tools`（`ToolNode`）、`next_step`
  - 边：
    - `planner → executor`
    - `executor` 条件边 → `tools / executor / next_step`
    - `tools → executor`
    - `next_step` 条件边 → `executor / END`

## 与 Cursor Plan Mode 的对应
- Planner：只产出结构化计划，不执行
- Executor：单步执行，严格工具化，完成后明确 `STEP_DONE`
- 循环：步骤级闭环，直到全部完成

## 常见问题
- 没有 gpt-5.2权限：可替换为其他可用的 `ChatOpenAI` 模型，但结构化输出能力与工具调用表现可能不同。
- Windows 路径：脚本使用标准库 `os.path` 与 `open`，支持 Windows 路径。注意设置绝对/相对路径时的当前工作目录。
- 工具出错：工具函数会返回错误字符串；Executor 可据此继续调用工具或调整步骤。
- OpenAI 速率/费用：这是在线推理流程，注意 API Key 配额与费用。

## 扩展建议
- 增加更多工具：例如 `search_codebase`、`run_tests`、`format_code` 等
- 引入评审节点：如 `review_node` 对每步结果进行质量校验
- 丰富 Planner：对项目结构进行更细粒度分析与约束
- 汇总输出：在所有步骤完成后生成 `final_response` 的完整报告

## 参考
- 脚本入口与实现：见 [agent_plan_mode.py]