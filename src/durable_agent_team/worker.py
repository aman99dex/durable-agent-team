"""Wires the pieces together. Everything a worker needs is passed in, nothing is global."""

from typing import Any

from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.langgraph import LangGraphPlugin
from temporalio.worker import Worker

from .graph import Check, Publish, build_graph
from .model import Model
from .workflow import GRAPH, TeamWorkflow, remind

TASK_QUEUE = "agent-team"


async def connect(address: str) -> Client:
    return await Client.connect(address, data_converter=pydantic_data_converter)


def plugin(model: Model, check: Check, publish: Publish) -> LangGraphPlugin:
    return LangGraphPlugin(graphs={GRAPH: build_graph(model, check, publish)})


def make_worker(client: Client, model: Model, check: Check, publish: Publish, **options: Any) -> Worker:
    defaults = {"task_queue": TASK_QUEUE, "max_concurrent_activities": 8}  # each one may hold a sandbox container
    return Worker(
        client, workflows=[TeamWorkflow], activities=[remind],
        plugins=[plugin(model, check, publish)], **{**defaults, **options},
    )
