#!/usr/bin/env python
# -*- coding: utf-8 -*-

# A minimal "Planner–Executor" Agentic Workflow using LangGraph.
# Flow:
# 1) Planner node: turns a user request + current file structure into a strict Plan (list of steps).
# 2) Executor node (cyclic): focuses on one step at a time, uses tools to complete it, and says "STEP_DONE" when finished.
#    - Tool calls route to ToolNode
#    - "STEP_DONE" routes to update_step (increment index)
#    - When all steps are done, the graph ends
# 注意：需要安装 LangChain 全家桶

from __future__ import annotations
import os
from pathlib import Path
from typing import Annotated, List, TypedDict
import operator

from langchain_core.pydantic_v1 import BaseModel, Field
from langchain_openai import ChatOpenAI
from langchain_core.tools import tool
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode



# -----------------------------
# Structured Plan models
# -----------------------------
class PlanStep(BaseModel):
    step_id: int = Field(description="The step number")
    description: str = Field(description="Detailed description of what to do in this step")


class Plan(BaseModel):
    steps: List[PlanStep] = Field(description="The list of steps to complete the user's request")


# -----------------------------
# State Definition (TypedDict)
# -----------------------------
class AgentState(TypedDict):
    messages: Annotated[List[BaseMessage], operator.add]
    plan: List[PlanStep]
    current_step_index: int
    final_response: str


@tool
def list_files(directory: str = ".") -> str:
    file_list = []
    for root, _, files in os.walk(directory):
        if ".git" in root or "__pycache__" in root:
            continue
        for file in files:
            file_list.append(os.path.join(root, file))
    return "\n".join(file_list)


@tool
def write_file(filepath: str, content: str) -> str:
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    return f"Successfully wrote to {filepath}"


@tool
def read_file(filepath: str) -> str:
    if not os.path.exists(filepath):
        return "File not found."
    with open(filepath, "r", encoding="utf-8") as f:
        return f.read()

# tool list
tools = [list_files, write_file, read_file]


# -----------------------------
# LLM configuration
# -----------------------------
llm = ChatOpenAI(model="gpt-5.2", temperature=0)


# -----------------------------
# Planner Node
# -----------------------------
def planner_node(state: AgentState) -> AgentState:
    print("--- 🧠 PLANNING PHASE ---")
    files_snapshot = list_files.invoke({"directory": "."})
    messages = [
        SystemMessage(content="You are a Tech Lead. Analyze the request and generate a strict execution plan."),
        SystemMessage(content=f"Current project files:\n{files_snapshot}"),
        *state["messages"],
    ]
    planner_llm = llm.with_structured_output(Plan)
    plan_obj: Plan = planner_llm.invoke(messages)
    original_steps = plan_obj.steps if plan_obj and plan_obj.steps else []
    plan_steps = [PlanStep(step_id=i + 1, description=step.description) for i, step in enumerate(original_steps)]
    for step in plan_steps:
        print(f"PLAN: [ ] {step.step_id}. {step.description}")
    return {"messages": state["messages"], "plan": plan_steps, "current_step_index": 0}


# -----------------------------
# Executor Node (cyclic)
# -----------------------------
def executor_node(state: AgentState) -> AgentState:
    plan = state["plan"]
    idx = state["current_step_index"]
    if idx >= len(plan):
        return {"final_response": "All steps completed."}

    current_step = plan[idx]
    print(f"--- 🔨 EXECUTING STEP {current_step.step_id}: {current_step.description} ---")

    executor_llm = llm.bind_tools(tools)
    messages = state["messages"] + [
        SystemMessage(
            content=(
                f"Current Objective: {current_step.description}.\n"
                f"Use the provided tools to complete this objective. "
                f"Once you are done with this specific step, respond with 'STEP_DONE'."
            )
        )
    ]
    ai_msg: AIMessage = executor_llm.invoke(messages)
    return {"messages": [ai_msg]}

def should_continue(state: AgentState) -> str:
    messages = state["messages"]
    last_message = messages[-1]
    if isinstance(last_message, AIMessage):
        tool_calls = getattr(last_message, "tool_calls", None)
        if not tool_calls and hasattr(last_message, "additional_kwargs"):
            tool_calls = last_message.additional_kwargs.get("tool_calls")
        if tool_calls:
            return "tools"
        if "STEP_DONE" in (last_message.content or ""):
            return "next_step"
    return "executor"


def next_step_node(state: AgentState) -> AgentState:
    new_index = state["current_step_index"] + 1
    return {"current_step_index": new_index}


def check_finished(state: AgentState) -> str:
    if state["current_step_index"] >= len(state["plan"]):
        return "end"
    return "executor"

def start_or_end(state: AgentState) -> str:
    return "executor" if len(state["plan"]) > 0 else "end"

def sanitize_messages_node(state: AgentState) -> AgentState:
    sanitized = [m for m in state["messages"] if isinstance(m, BaseMessage)]
    return {"messages": sanitized}

# -----------------------------
# Graph assembly
# -----------------------------
def build_app():
    graph = StateGraph(AgentState)
    graph.add_node("planner", planner_node)
    graph.add_node("executor", executor_node)
    graph.add_node("tools", ToolNode(tools=tools))
    graph.add_node("next_step", next_step_node)
    graph.add_node("sanitize", sanitize_messages_node)

    graph.set_entry_point("planner")
    graph.add_conditional_edges(
        "planner",
        start_or_end,
        {
            "executor": "executor",
            "end": END,
        },
    )

    graph.add_conditional_edges(
        "executor",
        should_continue,
        {
            "tools": "tools",
            "executor": "executor",
            "next_step": "next_step",
        },
    )

    graph.add_edge("tools", "sanitize")
    graph.add_edge("sanitize", "executor")

    graph.add_conditional_edges(
        "next_step",
        check_finished,
        {
            "executor": "executor",
            "end": END,
        },
    )

    return graph.compile()


# -----------------------------
# Main: simple test run
# -----------------------------
def main():
    app = build_app()

    user_request = "Create a simple 'Hello World' flask app. Put the app in app.py and a requirements.txt file."
    inputs = {"messages": [HumanMessage(content=user_request)], "final_response": "", "plan": [], "current_step_index": 0}
    for _ in app.stream(inputs):
        pass
    print("\n✅ Workflow Finished!")


if __name__ == "__main__":
    main()

