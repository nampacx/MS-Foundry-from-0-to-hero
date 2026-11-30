# 🧪 11 · How datasets and evaluations work in Foundry

> 💡 **TL;DR:** A **dataset** is a versioned file of test inputs. An **evaluation** defines *what to score* (data schema + evaluators). A **run** executes it against a **target** (model or agent), saved responses, or live **traces**, and returns per-item scores with reasons plus a pass rate per evaluator. Use the pass rate as a **quality gate** before you ship a new agent version.

| Concept | What it is | SDK |
|---|---|---|
| Dataset | versioned JSONL/CSV in the project | `project.datasets.upload_file(name, version, file_path)` |
| Evaluation | schema + evaluators (`testing_criteria`) | `openai.evals.create(...)` |
| Run | one execution | `openai.evals.runs.create(eval_id, data_source=...)` |
| Output items | scores, labels, reasons | `openai.evals.runs.output_items.list(...)` |

Hands-on: [10 · datasets and evals](../notebooks/10_datasets_and_evals.ipynb) · [11 · RAG three ways](../notebooks/11_rag_three_ways.ipynb), section 5 · [12 · conversation and trace evals](../notebooks/12_conversation_and_trace_evals.ipynb) · advanced: [A1 · evals for agents that act](../notebooks/advanced/01_advanced_evals.ipynb).

---

## 🗺️ The big picture

```mermaid
flowchart LR
  D[Dataset<br/>query · response · ground_truth] --> R
  AG[Agent / model<br/>target] --> R
  TR[Traces<br/>Application Insights] --> R
  E[Evaluation<br/>schema + evaluators] --> R{▶Run}
  R --> S[Items: score · label · reason]
  S --> P[Pass rate per evaluator]
  P --> G[Quality gate in CI]
```

---

## 1 · Data sources

| Source (`data_source.type`) | You provide | Foundry does |
|---|---|---|
| `azure_ai_target_completions` + `azure_ai_agent` / `azure_ai_model` target | queries | calls the target for every row, then scores the answer |
| `jsonl` | queries **and** responses | scores what you already have |
| `azure_ai_trace_data_source_preview` 🧪 | conversation ids or an agent filter | reads spans from Application Insights, scores conversations |

## 2 · Evaluators

| Family | Examples (`builtin.*`) | Needs a judge model |
|---|---|---|
| Quality | `coherence`, `fluency` | ✅ |
| RAG | `groundedness`, `relevance`, `retrieval` (section 4) | ✅ |
| Agent | `task_adherence`, `intent_resolution`, `task_completion` | ✅ |
| Tool usage | `tool_call_accuracy`, `tool_selection`, `tool_input_accuracy`, `tool_output_utilization`, `tool_call_success` (section 3) | ✅ |
| Conversation level | `customer_satisfaction`, `output_quality` 🧪, `tool_use_quality` 🧪 | ✅ |
| Safety | `violence`, `hate_unfairness`, `sexual`, `self_harm` | ❌ (service model) |
| Classic metrics | `f1_score`, `bleu_score`, `rouge_score` | ❌ |

Each result has a **score**, a pass/fail **label** (score vs. threshold) and, for LLM judges, a **reason**. `data_mapping` connects evaluator inputs to dataset fields (`{{item.query}}`) or to the target's output (`{{sample.output_text}}`, `{{sample.output_items}}`).

## 3 · Checking tool usage

A good answer can hide a bad process: the wrong tool, a wrong argument, a tool result the agent ignored. The tool evaluators score the **tool calls**, not the text.

> 🧪 **Ran on a live project** in [advanced chapter A1](../notebooks/advanced/01_advanced_evals.ipynb), on an agent with three function tools. The facts below are from that run unless a line says Microsoft Learn.

| Question | Evaluator (`builtin.*`) | Score, passes from |
|---|---|---|
| Were the calls right overall: tool, arguments, no repeats? | `tool_call_accuracy` | 1–5, from 3 |
| Did the agent pick the tools it needed, and no others? | `tool_selection` | pass / fail |
| Are all arguments correct (type, format, required, grounded)? | `tool_input_accuracy` | pass / fail |
| Did the agent use the tool results correctly in its answer? | `tool_output_utilization` | pass / fail |
| Did the calls run without a technical error? | `tool_call_success` | pass / fail |
| Did the agent take the expected steps in the expected order? | `task_navigation_efficiency` | pass / fail, no judge model |

The judge needs two inputs:

| Input | What it is | Where it comes from |
|---|---|---|
| the tool calls | the calls **and their results** | a `messages` field in saved rows: `tool_call` and `tool_result` items. `{{sample.output_text}}` has no tool calls |
| `tool_definitions` | name, description and JSON Schema `parameters` of every tool the agent had | a row field (`{{item.tool_definitions}}`). An agent target offers `{{sample.tool_definitions}}`; trace items carry `tool_definitions` |

Where the tools run decides which run type can score them:

| Tools run | Saved rows from your own loop | Agent target | Traces |
|---|---|---|---|
| in **your** code (function tools) | ✅ calls and results are in the rows | ❌ the response ends at the `function_call`; every judge skips it as an "intermediate response" | ⚠️ the calls are there, the results are not: `tool_call_success` fails on every conversation |
| in Foundry (MCP, file search) | ✅ | ❓ not run here | ❓ not run here |

So for function tools, run the loop yourself, save each run as a row and score the rows. With [`criterion()`](../notebooks/stark_helpers.py):

```python
with_tools = {"messages": "{{item.messages}}", "tool_definitions": "{{item.tool_definitions}}"}
criteria = [criterion("tool_use_quality", "tool_use_quality", with_tools),
            criterion("expected_steps", "task_navigation_efficiency",
                      {"messages": "{{item.messages}}", "expected_actions": "{{item.expected_actions}}"},
                      judge=False, params={"matching_mode": "in_order_match"})]
run = oai.evals.runs.create(eval_id=..., data_source=rows_source(rows), extra_body={"evaluation_level": "turn"})
```

A run over rows with `messages` must name its level in `extra_body`; without it the run fails with `evaluation_level is required`. [`conversation_row()` and `rows_source()`](../notebooks/stark_actions.py) build the rows and the data source.

- **One call instead of five:** `tool_use_quality` 🧪 batches the first five evaluators into one judge call. It is a composite like `output_quality`: it passes only when every applicable part passes. [`show_scores()`](../notebooks/stark_evals.py) shows the overall verdict and lists the failed parts.
- **A fixed path:** `task_navigation_efficiency` compares the agent's calls with a list you write (`expected_actions`). `matching_mode` is `exact_match`, `in_order_match` or `any_order_match`. It is a deterministic check, so it costs no judge call. It errors on an empty list, so it cannot check "no tool must be called": do that in code.
- **No calls, no verdict:** when a run made no tool call, `tool_use_quality` is skipped as not applicable. That is not a pass.
- **Test the evaluators:** add rows with a known mistake. In the run, a row that called the right tool and then reported a wrong value passed every check on the calls; only `tool_output_utilization` caught it.
- **Tool support differs** (Microsoft Learn): function tools, MCP and file search are supported. Azure AI Search, Code Interpreter and web search have limited support: avoid the tool evaluators and `groundedness` for agents that call them. Chapter 11 saw the same for `groundedness` ([rag.md](rag.md)).
- **Action safety:** `prohibited_actions` 🧪 and `sensitive_data_leakage` 🧪 errored on every row outside a red-teaming run. `task_adherence` 🧪 judged the runs against the agent's own instructions and caught an action taken without the required confirmation.

## 4 · Checking RAG accuracy

"Is the RAG answer right?" is four questions. Ask them in this order, because a later score means little when an earlier one fails.

| Order | Question | Evaluator (`builtin.*`) | Needs ground truth |
|---|---|---|---|
| 1 | Did retrieval bring context that helps? | `retrieval` | ❌ |
| 2 | Does the answer say only what the context supports? | `groundedness` | ❌ |
| 3 | Does the answer address the question? | `relevance` | ❌ |
| 4 | Does the answer match the expected one? | `f1_score`, `response_completeness` 🧪 | ✅ `ground_truth` |

Questions 1 to 3 need no expected answers, so they work on any question. [Chapter 11](../notebooks/11_rag_three_ways.ipynb), section 5, runs them over all three RAG variants. [rag.md](rag.md), section 5, has the mappings, and says where `groundedness` gets its context when the run asks an agent.

Question 4 is accuracy in the strict sense, and it needs a `ground_truth` field per row:

| Evaluator | Compares | Used here |
|---|---|---|
| `f1_score` | words shared by `response` and `ground_truth`. No judge model, so a correct answer in other words scores low | ✅ [chapter 10](../notebooks/10_datasets_and_evals.ipynb), over [eval-with-responses.jsonl](../data/eval-with-responses.jsonl) |
| `response_completeness` 🧪 | whether the answer covers what `ground_truth` says, read by a judge. It scores a correct refusal fairly when the expected answer says "refuse" | ✅ [advanced chapter A1](../notebooks/advanced/01_advanced_evals.ipynb), over rows with `messages` |
| `document_retrieval` | the retrieved documents with relevance labels you wrote per query (`retrieval_ground_truth`). Returns search metrics such as NDCG, no judge model | ❌ not used, ❓ not run |

`groundedness` and `response_completeness` are two halves: the first fails an answer that says **too much** (something the context does not support), the second one that says **too little** (it misses part of the expected answer).

## 5 · Conversation level

Turn-level scores miss repeated failures and unresolved problems. With `extra_body={"evaluation_level": "conversation"}` the judge reads the whole `messages` array. Dataset example: [data/conversations.jsonl](../data/conversations.jsonl).

## 6 · Quality gates and continuous evaluation

[assert_pass_rate()](../notebooks/stark_helpers.py) raises when a pass rate falls below a threshold: run it in CI after deploying an agent version.

For live traffic, an **evaluation rule** 🧪 repeats an evaluation on its own (`project.evaluation_rules.create_or_update`). [Advanced chapter A1](../notebooks/advanced/01_advanced_evals.ipynb), section 5, creates all three kinds; the last column is what its live run showed.

| Rule | Trigger | Scores | In the live run |
|---|---|---|---|
| scheduled, over traces | a timer (hourly, daily) | a sample of the agent's recent traces | fired once at creation (`skipped`: no traces yet), then each hour: 8 of 10 sampled conversations scored |
| scheduled, over a dataset | a timer | the agent's answers to a fixed list of queries | ❓ created, first run not observed |
| continuous | every completed response | that response, capped by `max_hourly_runs` | one run per response, but not within minutes: the responses were about an hour old. ❓ The usual delay was not measured |

Rules run as the project's managed identity, which needs *Azure AI User* on the Foundry resource ([rbac.bicep](../infra/modules/rbac.bicep)). A rule runs until you delete it, and each run costs judge calls. The scores chart on the agent's **Monitor** tab.

> ⚠️ **Judge cost and bias:** every AI-judged score is a model call. Use a stable judge deployment (`STARK_JUDGE_MODEL`) so scores stay comparable between runs, and read the `reason` field instead of trusting the number blindly.

> ⚠️ **Preview / unverified:** trace evaluation is preview and needs a recent `azure-ai-projects`. The code follows the Microsoft Learn samples and ran on a live project. Preview APIs can still change. A trace run reads Application Insights as the project's managed identity, which needs **Reader** on that resource ([rbac.bicep](../infra/modules/rbac.bicep)).

---

## 🪜 Walkthrough: prove an agent, fix it, prove it again

Code from [chapter 10](../notebooks/10_datasets_and_evals.ipynb).

**Step 1. Write test inputs.** One JSON object per line, for example `{"query": "..."}` in [data/eval-queries.jsonl](../data/eval-queries.jsonl).

**Step 2. Upload them as a dataset.**

```python
dataset = project().datasets.upload_file(name="stark-eval-queries", version="1", file_path="data/eval-queries.jsonl")
```

**Step 3. Define the evaluation.** The schema says what a row looks like; each criterion is one evaluator with a `data_mapping`:

```python
TestingCriterionAzureAIEvaluator(type="azure_ai_evaluator", name="coherence", evaluator_name="builtin.coherence",
    initialization_parameters={"model": JUDGE},
    data_mapping={"query": "{{item.query}}", "response": "{{sample.output_text}}"})
```

**Step 4. Run it against agent version 1.** Use `azure_ai_target_completions` with `target = {"type": "azure_ai_agent", "name": ..., "version": ...}`, then `wait_eval_run(...)` and `pass_rates(run)`.

**Step 5. Read the reasons, not only the number.** [`show_scores()`](../notebooks/stark_evals.py) shows one row per query and one column per evaluator, then the full `reason` of every failed result. ([`eval_scores()`](../notebooks/stark_helpers.py) returns the same as a DataFrame.)

**Step 6. Fix the agent, run again.** Create version 2 with better instructions, run the same evaluation, compare the pass rates side by side (the chapter builds a small table; the portal has **Compare**).

**Step 7. Add a gate.** `assert_pass_rate(strict_run, minimum=0.75)` raises if quality dropped.

**Step 8. Clean up.** Delete evaluations, vector stores and agents (last cell of the chapter).

---

## 🙈 Common mistakes

| Mistake | What happens | Do this |
|---|---|---|
| mapping `response` to `{{sample.output_text}}` for agent evaluators | they cannot see the tool calls | the chapter maps `{{sample.output_items}}` for `task_adherence` and `intent_resolution` |
| forgetting the judge model | LLM-judged evaluators fail 🔎 | set `initialization_parameters={"model": JUDGE}` ([`model("judge")`](../notebooks/stark_helpers.py)) |
| changing the judge between runs | scores are not comparable | keep one judge deployment |
| trusting the pass rate alone | a pass can hide a bad answer | read the `reason` field |
| a handful of test rows and a "100 %" claim | too small to mean much | grow the dataset, include hard cases |
| scoring tool usage from `{{sample.output_text}}` or without `tool_definitions` | the judge sees no calls, or cannot tell which tools existed | score rows with `messages` and `tool_definitions` (section 3) |
| scoring a function-tool agent with an agent target | the response stops at the tool call and the row is skipped | run the loop yourself and score the rows (section 3) |
| reading `task_completion` as "did the right thing" | it passed an action taken without permission and failed a correct refusal | add `task_adherence` and a rule in code ([chapter A1](../notebooks/advanced/01_advanced_evals.ipynb)) |
| reading `groundedness` as accuracy | a grounded answer can still be incomplete or miss the question | add `relevance`, and a ground-truth check where you have expected answers (section 4) |
| evaluating only single turns | repeated failures stay hidden | add conversation-level runs ([chapter 12](../notebooks/12_conversation_and_trace_evals.ipynb)) |
