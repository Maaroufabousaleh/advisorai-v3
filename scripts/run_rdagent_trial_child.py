"""Bounded RD-Agent trial child: proposal -> CoSTEER coding -> local eval.

Runs INSIDE the isolated rdagent==1.0.0 venv (pandas==2.2.3 pinned).
Env (set by the launcher, dummy keys only):
  LITELLM_CHAT_MODEL / LITELLM_EMBEDDING_MODEL  openai/<proxy-alias>
  OPENAI_API_BASE=<loopback LiteLLM proxy>/v1, OPENAI_API_KEY=<dummy>
  LITELLM_MAX_RETRY=1 (recorded; rdagent-internal retry loops still exist
  upstream of this setting and are disclosed in the evidence doc)
  FACTOR_CoSTEER_DATA_FOLDER_DEBUG / _DATA_FOLDER / _PYTHON_BIN / _MAX_LOOP=1

Chain (upstream rdagent 1.0.0, no docker/qrun anywhere):
  QlibFactorHypothesisGen.gen          (1 chat call: hypothesis)
  QlibFactorHypothesis2Experiment.convert (1 chat call: <=5 FactorTasks)
  FactorCoSTEER.develop(max_loop=1, with_knowledge=True)
  (MultiProcessEvolvingStrategy requires queried knowledge; the RAG
  embeddings route to the local server, $0, counted separately.)
      implement_one_task per task (1 chat each) -> FactorFBWorkspace.execute
      (local subprocess `python factor.py`, sqlite-free, no docker)
      -> FactorEvaluatorForCoder chain (LLM output-format/code/final calls)
  Shared spike evaluator (run_i7_rdagent_spike.evaluate_factor) scores
  search + step windows; manual-grid baseline from the same spike module.

The QlibFactorRunner/qrun step is deliberately NOT run (assignment bound:
no docker/qrun); quality evidence is the shared evaluator comparison.
Writes one JSON result file to argv[1]. Nothing credentialed is read here.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MAX_TASKS = 5


def _load_spike():
    spec = importlib.util.spec_from_file_location(
        "rdagent_spike", REPO / "scripts" / "run_i7_rdagent_spike.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SyntheticFactorScenario:
    """Minimal rdagent Scenario over the spike's synthetic daily_pv.h5.

    Duck-types the base Scenario surface actually used by the proposal
    generators and CoSTEER prompts (background/source_data/interface/
    simulator/rich_style_description/experiment_setting/
    get_scenario_all_desc/get_runtime_environment).
    """

    background = (
        "A factor is a per-instrument per-day variable that may explain "
        "future returns. One factor = one static formula over past daily "
        "price/volume data, with all hyperparameter windows stated exactly."
    )
    _interface = (
        "Write Python code in factor.py with a main function "
        "calculate_<function_name>() called under if __name__ == '__main__'. "
        "No try-except blocks. Read daily_pv.h5 from the current directory: "
        "a pandas DataFrame indexed by (datetime, instrument) with columns "
        "$close, $open, $high, $low, $volume (daily, bdate_range). Compute "
        "the factor using ONLY rows at or before each timestamp (no future "
        "data). Save result.h5 in the current directory: a pandas DataFrame "
        "with MultiIndex (datetime, instrument) and exactly ONE column "
        "named after the factor, float64 values."
    )
    _source = (
        "daily_pv.h5 in the working directory: MultiIndex (datetime, "
        "instrument), columns $close/$open/$high/$low/$volume. "
        "30 synthetic instruments S00..S29, 600 business days from "
        "2020-01-02. $close is the only informative price series; the "
        "other price columns equal $close and $volume is constant."
    )
    simulator = (
        "Factors are scored out-of-sample style: mean daily Spearman rank "
        "IC vs next-day returns and compounded top-quintile long-only "
        "returns net of 5bps per unit turnover, on a search window and a "
        "later step window. No look-ahead is tolerated."
    )
    rich_style_description = "Synthetic-panel RD-Agent factor trial (bounded, <=5 proposals)."
    experiment_setting = (
        "Search window rows [63,399), purge row 399, step window rows "
        "[400,599). Label: next-day return. Costs 5bps/unit turnover."
    )

    @property
    def source_data(self) -> str:
        return self._source

    def get_source_data_desc(self, task=None) -> str:
        return self._source

    @property
    def interface(self) -> str:
        return self._interface

    @property
    def output_format(self) -> str:
        return (
            "pandas DataFrame, MultiIndex (datetime, instrument), one "
            "float64 column named after the factor, saved as result.h5."
        )

    def get_scenario_all_desc(self, task=None, filtered_tag=None, simple_background=None) -> str:
        return (
            f"Background:\n{self.background}\nSource data:\n{self._source}\n"
            f"Interface:\n{self._interface}\nOutput format:\n{self.output_format}\n"
            f"Simulator:\n{self.simulator}\nExperiment setting:\n{self.experiment_setting}"
        )

    def get_runtime_environment(self) -> str:
        return f"Python {sys.version.split()[0]} with pandas and numpy; code runs as `python factor.py`."


def _write_daily_pv(close_wide, debug_dir: Path, all_dir: Path) -> None:
    import pandas as pd

    long = close_wide.stack()
    long.index.names = ["datetime", "instrument"]
    df = pd.DataFrame(index=long.index)
    df["$close"] = long.values
    df["$open"] = long.values
    df["$high"] = long.values
    df["$low"] = long.values
    df["$volume"] = 1.0
    for folder in (debug_dir, all_dir):
        folder.mkdir(parents=True, exist_ok=True)
        df.to_hdf(folder / "daily_pv.h5", key="df")
        (folder / "README.md").write_text(_source_readme(), encoding="utf-8")


def _source_readme() -> str:
    return SyntheticFactorScenario._source + "\nIndex names: datetime, instrument.\n"


def main() -> int:
    out_path = Path(sys.argv[1])
    work_dir = Path(sys.argv[2])
    t0 = time.perf_counter()
    result: dict = {"status": "failed", "phases": {}}

    spike = _load_spike()
    close_df, nxt, _symbols = spike.make_fixture()
    cands = spike.candidate_factors(close_df)
    manual = spike.run_manual_loop(cands, nxt)
    result["manual_baseline"] = {
        "best": manual["best"],
        "search_best_ic": manual["search"][manual["best"]]["mean_rank_ic"],
        "step": manual["step"],
        "planted_search_ic": manual["search"]["mom10_div_vol20"]["mean_rank_ic"],
        "planted_step": spike.evaluate_factor(
            cands["mom10_div_vol20"], nxt, spike.STEP_START, spike.NDAYS - 1
        ),
        "wall_s": manual["wall_s"],
    }
    debug_dir = work_dir / "factor_data_debug"
    all_dir = work_dir / "factor_data"
    _write_daily_pv(close_df, debug_dir, all_dir)
    os.environ.setdefault("FACTOR_CoSTEER_DATA_FOLDER_DEBUG", str(debug_dir))
    os.environ.setdefault("FACTOR_CoSTEER_DATA_FOLDER", str(all_dir))
    os.environ.setdefault("FACTOR_CoSTEER_PYTHON_BIN", sys.executable)
    os.environ.setdefault("FACTOR_CoSTEER_MAX_LOOP", "1")
    os.environ.setdefault("FACTOR_CoSTEER_FILE_BASED_EXECUTION_TIMEOUT", "120")

    from rdagent.components.coder.factor_coder import FactorCoSTEER
    from rdagent.core.proposal import Trace
    from rdagent.oai.backend.litellm import LITELLM_SETTINGS
    from rdagent.oai.llm_conf import LLM_SETTINGS
    from rdagent.scenarios.qlib.proposal.factor_proposal import (
        QlibFactorHypothesis2Experiment,
        QlibFactorHypothesisGen,
    )

    result["rdagent_settings"] = {
        "chat_model": LITELLM_SETTINGS.chat_model,
        "embedding_model": LITELLM_SETTINGS.embedding_model,
        "llm_max_retry": LLM_SETTINGS.max_retry,
        "litellm_max_retry": LITELLM_SETTINGS.max_retry,
        "llm_chat_stream": LLM_SETTINGS.chat_stream,
        "litellm_chat_stream": LITELLM_SETTINGS.chat_stream,
    }

    scen = SyntheticFactorScenario()
    trace = Trace(scen)

    t_phase = time.perf_counter()
    hypothesis = QlibFactorHypothesisGen(scen).gen(trace)
    result["phases"]["hypothesis_s"] = round(time.perf_counter() - t_phase, 2)
    result["hypothesis"] = {
        "hypothesis": str(getattr(hypothesis, "hypothesis", ""))[:2000],
        "reason": str(getattr(hypothesis, "reason", ""))[:1000],
    }

    t_phase = time.perf_counter()
    exp = QlibFactorHypothesis2Experiment().convert(hypothesis, trace)
    result["phases"]["hyp2exp_s"] = round(time.perf_counter() - t_phase, 2)
    tasks = list(exp.sub_tasks)[:MAX_TASKS]
    result["proposals_total_from_llm"] = len(exp.sub_tasks)
    result["proposals_bounded"] = len(tasks)
    exp.sub_tasks = tasks
    exp.sub_workspace_list = [None] * len(tasks)
    result["proposals"] = [
        {
            "factor_name": t.factor_name,
            "description": str(t.factor_description)[:500],
            "formulation": str(t.factor_formulation)[:500],
        }
        for t in tasks
    ]

    t_phase = time.perf_counter()
    coder = FactorCoSTEER(scen=scen, max_loop=1, with_knowledge=True, knowledge_self_gen=True)
    developed = coder.develop(exp)
    result["phases"]["costeer_s"] = round(time.perf_counter() - t_phase, 2)

    feedback = getattr(developed, "prop_dev_feedback", None)
    rows = []
    for i, (task, ws) in enumerate(zip(tasks, developed.sub_workspace_list, strict=True)):
        row: dict = {"factor_name": task.factor_name}
        if feedback is not None and i < len(feedback) and feedback[i] is not None:
            fb = feedback[i]
            row["rdagent_final_decision"] = bool(getattr(fb, "final_decision", False))
            row["value_generated"] = bool(getattr(fb, "value_generated_flag", False))
            row["execution_feedback_head"] = str(getattr(fb, "execution_feedback", ""))[:300]
            row["value_feedback_head"] = str(getattr(fb, "value_feedback", ""))[:500]
            row["final_feedback_head"] = str(getattr(fb, "final_feedback", ""))[:500]
        try:
            _log, gen_df = ws.execute()
        except Exception as exc:  # noqa: BLE001 - record, never hide
            row["execute_error"] = f"{type(exc).__name__}: {exc}"[:300]
            rows.append(row)
            continue
        if gen_df is None:
            row["generated_df"] = None
            rows.append(row)
            continue
        col = str(gen_df.columns[0])
        wide = (
            gen_df[col]
            .unstack("instrument")
            .reindex(index=close_df.index, columns=close_df.columns)
        )
        row["generated_df"] = {"column": col, "nonna": int(wide.notna().sum().sum())}
        row["search"] = spike.evaluate_factor(wide, nxt, spike.WARMUP, spike.SEARCH_END)
        row["step"] = spike.evaluate_factor(wide, nxt, spike.STEP_START, spike.NDAYS - 1)
        rows.append(row)
    result["generated"] = rows
    result["status"] = "completed"
    result["wall_s"] = round(time.perf_counter() - t0, 2)
    out_path.write_text(
        json.dumps(result, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        tb = traceback.format_exc()
        # Best-effort failure record; stdout copy is scrubbed by the launcher.
        try:
            out = Path(sys.argv[1])
            payload = {"status": "failed", "failure_traceback_tail": tb[-2000:]}
            if out.is_file():
                prev = json.loads(out.read_text(encoding="utf-8"))
                prev.update(payload)
                out.write_text(
                    json.dumps(prev, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8"
                )
            else:
                out.write_text(
                    json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8"
                )
        except Exception:
            pass
        print(tb[-3000:], file=sys.stderr)
        raise SystemExit(1) from None
