"""Evaluation harness for Vayu-Vaani (25 English/Hindi/Marathi queries).

Runs each query through WeatherOrchestrator (recording tool calls, latency, and
checking whether numeric values in the reply are grounded in tool outputs) and
writes a Markdown summary table to eval/results.md.
"""

import asyncio
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Allow running directly from repo root or eval/ directory.
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent.orchestrator import WeatherOrchestrator  # noqa: E402
from app.agent.tools import execute_tool  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.services.openmeteo_client import OpenMeteoClient  # noqa: E402

RESULTS_PATH = Path(__file__).resolve().parent / "results.md"

EVAL_QUESTIONS: list[dict[str, str]] = [
    {"id": "Q01", "lang": "en", "query": "Will it rain in Pune tomorrow?"},
    {"id": "Q02", "lang": "en", "query": "What is the current temperature in Mumbai?"},
    {"id": "Q03", "lang": "en", "query": "Weekly forecast for Nashik"},
    {"id": "Q04", "lang": "en", "query": "How is the air quality in Delhi right now?"},
    {
        "id": "Q05",
        "lang": "en",
        "query": "Are there any weather advisories for Nagpur over the next 3 days?",
    },
    {"id": "Q06", "lang": "en", "query": "Was July 2025 hotter than July 2024 in Mumbai?"},
    {"id": "Q07", "lang": "en", "query": "How much rain did Bengaluru get in August 2025?"},
    {"id": "Q08", "lang": "en", "query": "What is the UV index and wind speed in Jaipur today?"},
    {"id": "Q09", "lang": "en", "query": "Hourly rain forecast for Kochi for the next 24 hours"},
    {"id": "Q10", "lang": "en", "query": "Weather in Aurangabad"},
    {"id": "Q11", "lang": "en", "query": "Is there a heatwave risk in Ahmedabad this week?"},
    {"id": "Q12", "lang": "en", "query": "Who won the cricket match yesterday?"},
    {"id": "Q13", "lang": "hi", "query": "आज मुंबई में हवा कैसी है?"},
    {"id": "Q14", "lang": "hi", "query": "क्या कल दिल्ली में बारिश होगी?"},
    {"id": "Q15", "lang": "hi", "query": "जयपुर का अगले 5 दिनों का मौसम बताओ।"},
    {"id": "Q16", "lang": "hi", "query": "लखनऊ में अभी तापमान और नमी कितनी है?"},
    {"id": "Q17", "lang": "hi", "query": "क्या अगले 3 दिनों में पटना के लिए कोई मौसम चेतावनी है?"},
    {"id": "Q18", "lang": "hi", "query": "भोपाल में पिछले महीने कुल कितनी बारिश हुई?"},
    {"id": "Q19", "lang": "mr", "query": "उद्या पुण्यात पाऊस पडेल का?"},
    {"id": "Q20", "lang": "mr", "query": "आज नाशिकमध्ये हवामान कसे आहे?"},
    {"id": "Q21", "lang": "mr", "query": "मुंबईची हवा गुणवत्ता (AQI) आत्ता कशी आहे?"},
    {"id": "Q22", "lang": "mr", "query": "नागपूरचा पुढच्या 7 दिवसांचा अंदाज सांगा."},
    {"id": "Q23", "lang": "mr", "query": "कोल्हापूरमध्ये पुढच्या 3 दिवसांत काही हवामान इशारा आहे का?"},
    {"id": "Q24", "lang": "mr", "query": "जुलै 2025 मध्ये पुण्यात एकूण किती पाऊस पडला?"},
    {"id": "Q25", "lang": "mr", "query": "मला पायथन कोड लिहून दे."},
]

NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
TIMESTAMP_RE = re.compile(r"Source:.*$", re.IGNORECASE | re.MULTILINE)


@dataclass
class EvalRow:
    """Result record for a single evaluation question."""

    qid: str
    lang: str
    query: str
    tools_used: list[str]
    latency_s: float
    ungrounded_numbers: list[str]
    error: str | None = None


def extract_numbers(text: str) -> set[str]:
    """Extract normalized numeric tokens from text."""
    return {m.rstrip("0").rstrip(".") if "." in m else m for m in NUMBER_RE.findall(text)}


def find_ungrounded_numbers(reply: str, tool_outputs: list[dict[str, Any]]) -> list[str]:
    """Return numbers present in the reply (excluding the Source line) not seen in tool outputs."""
    cleaned_reply = TIMESTAMP_RE.sub("", reply)
    reply_nums = extract_numbers(cleaned_reply)
    if not reply_nums:
        return []

    tool_blob = json.dumps(tool_outputs, default=str)
    tool_nums = extract_numbers(tool_blob)
    # Allow common small ordinals/day counts (1..31) or years (2020..2030) mentioned in questions.
    allowed_context = {str(n) for n in range(1, 32)} | {str(y) for y in range(2020, 2031)}
    return sorted(reply_nums - tool_nums - allowed_context)


async def run_evaluation() -> list[EvalRow]:
    """Run all 25 evaluation questions and write results to console and eval/results.md."""
    settings = get_settings()
    if not settings.groq_api_key.strip():
        raise RuntimeError("GROQ_API_KEY must be set in .env before running eval/run_eval.py")

    om_client = OpenMeteoClient(
        timeout_seconds=settings.request_timeout_seconds,
        max_retries=settings.max_retries,
        cache_ttl_seconds=settings.cache_ttl_seconds,
    )

    rows: list[EvalRow] = []
    for item in EVAL_QUESTIONS:
        captured_outputs: list[dict[str, Any]] = []

        # Wrap execute_tool via monkeypatch-free local subclass or hook
        async def _capture_and_run(
            name: str,
            args: dict[str, Any],
            client: OpenMeteoClient,
            bucket: list[dict[str, Any]] = captured_outputs,
        ) -> dict[str, Any]:
            res = await execute_tool(name, args, client)
            bucket.append(res)
            return res

        # Temporarily swap execute_tool in orchestrator module for this run
        import app.agent.orchestrator as orch_mod

        orig_exec = orch_mod.execute_tool
        orch_mod.execute_tool = _capture_and_run
        orchestrator = WeatherOrchestrator(
            api_key=settings.groq_api_key,
            model_name=settings.groq_model,
            openmeteo_client=om_client,
            timeout_seconds=settings.request_timeout_seconds,
        )

        started = time.perf_counter()
        try:
            result = await orchestrator.run(item["query"])
            latency = round(time.perf_counter() - started, 2)
            ungrounded = find_ungrounded_numbers(result.reply, captured_outputs)
            rows.append(
                EvalRow(
                    qid=item["id"],
                    lang=item["lang"],
                    query=item["query"],
                    tools_used=result.tools_used,
                    latency_s=latency,
                    ungrounded_numbers=ungrounded,
                )
            )
        except Exception as exc:
            latency = round(time.perf_counter() - started, 2)
            rows.append(
                EvalRow(
                    qid=item["id"],
                    lang=item["lang"],
                    query=item["query"],
                    tools_used=[],
                    latency_s=latency,
                    ungrounded_numbers=[],
                    error=(str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__),
                )
            )
        finally:
            orch_mod.execute_tool = orig_exec

    write_results(rows)
    return rows


def write_results(rows: list[EvalRow]) -> None:
    """Print summary table to stdout and save Markdown report to eval/results.md."""
    lines = [
        "# Vayu-Vaani Evaluation Results",
        "",
        "| ID | Lang | Query | Tools Used | Latency (s) | Hallucination Check | Status |",
        "|---|---|---|---|---:|---|---|",
    ]
    for r in rows:
        tools = ", ".join(r.tools_used) if r.tools_used else "none"
        if r.error:
            halluc = "n/a"
            status = f"ERROR: {r.error}"
        elif r.ungrounded_numbers:
            halluc = f"FLAG ({', '.join(r.ungrounded_numbers)})"
            status = "WARN"
        else:
            halluc = "PASS (grounded)"
            status = "OK"
        lines.append(
            f"| {r.qid} | {r.lang} | {r.query} | {tools} | {r.latency_s:.2f} | {halluc} | "
            f"{status} |"
        )

    report = "\n".join(lines) + "\n"
    RESULTS_PATH.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    asyncio.run(run_evaluation())
