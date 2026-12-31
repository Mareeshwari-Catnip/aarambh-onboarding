"""LangGraph pipeline that classifies every page of a combined onboarding PDF.

Graph:   START --(fan out, one Send per page)--> classify_page --> collect --> END

- fan-out:        every page becomes its own parallel job (capped by max_concurrency)
- classify_page:  one Bedrock call for that page, with one retry on a transient error
- collect:        puts the page results back in page order and stops the run if any
                  page still failed, so a half-read PDF is never reported as complete

The model call itself stays in bedrock_extractor.py; this module only orchestrates.
"""

from __future__ import annotations

import operator
import time
from typing import Annotated, Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

RETRY_DELAY_SECONDS = 1.5
DEFAULT_MAX_CONCURRENCY = 4


class PageJob(TypedDict):
    page: dict[str, Any]


class PipelineState(TypedDict):
    pages: list[dict[str, Any]]
    results: Annotated[list[dict[str, Any]], operator.add]


def build_graph(classify: Callable[[dict[str, Any]], dict[str, Any]]):
    """classify(page) -> parsed JSON dict for that page. Raises on failure."""

    def fan_out(state: PipelineState):
        return [Send("classify_page", {"page": page}) for page in state["pages"]]

    def classify_page(job: PageJob):
        page = job["page"]
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                return {"results": [{"index": page["index"], "parsed": classify(page), "error": None}]}
            except Exception as exc:  # noqa: BLE001 - reported by collect()
                last_error = exc
                if attempt == 0:
                    time.sleep(RETRY_DELAY_SECONDS)
        return {"results": [{"index": page["index"], "parsed": None, "error": last_error}]}

    def collect(state: PipelineState):
        ordered = sorted(state["results"], key=lambda r: r["index"])
        for item in ordered:
            if item["error"] is not None:
                raise item["error"]
        return {"results": ordered}

    graph = StateGraph(PipelineState)
    graph.add_node("classify_page", classify_page)
    graph.add_node("collect", collect)
    graph.add_conditional_edges(START, fan_out, ["classify_page"])
    graph.add_edge("classify_page", "collect")
    graph.add_edge("collect", END)
    return graph.compile()


def run_page_graph(
    pages: list[dict[str, Any]],
    classify: Callable[[dict[str, Any]], dict[str, Any]],
    max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
) -> list[tuple[int, dict[str, Any]]]:
    """Run the graph and return [(page_index, parsed_json), ...] in page order."""
    app = build_graph(classify)
    final = app.invoke(
        {"pages": pages, "results": []},
        config={"max_concurrency": max_concurrency},
    )
    # collect() returns the ordered list, but the reducer appends, so de-duplicate by index.
    seen: dict[int, dict[str, Any]] = {}
    for item in final["results"]:
        seen[item["index"]] = item["parsed"]
    return [(index, seen[index]) for index in sorted(seen)]