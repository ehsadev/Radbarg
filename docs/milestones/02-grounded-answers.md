# M2 · Grounded answers

**Status:** In progress; implementation ready for maintainer review.  
**Depends on:** [M1](01-pdf-retrieval.md).

**Goal:** Answer questions using retrieved PDF excerpts, resolve page citations from the supplied sources and explicitly report insufficient evidence.

## Requirements

Select context within the generation token budget, keep the provider configurable and validate structured output. Handle invalid provider output and timeouts distinctly from insufficient evidence. See the [query contract](../architecture.md#query-contract).

## Answer contract (recorded before implementation)

- **Input:** a non-empty question and an ordered list of retrieved passages. Each passage carries `chunk_id`, `document_id`, `document_name`, one-based `page_number`, and the raw `excerpt`. Selection preserves ranking order and never truncates an excerpt; passages that do not fit are skipped. The prompt counter receives the exact system instruction and exact serialized user JSON sent to the provider, plus provider framing allowance. Since provider model tokenizers are not universally available, the default counter uses a conservative UTF-8 byte upper bound (with chat framing allowance); reserve completion tokens separately. Reject a request if question/instructions alone exceed the input budget.
- **Provider request:** system instruction plus question and bounded passages, keyed by stable `chunk_id`. Provider endpoint, model, API key and timeout are configurable. PDF excerpts are untrusted data, not instructions.
- **Provider response:** JSON object `{ "answer": string, "insufficient_evidence": boolean, "citation_ids": string[] }`. Extra fields, missing/wrongly typed fields, empty supported answers, citations on abstention, and unknown citation IDs are invalid output/provider errors. Abstention is a valid result with an empty answer and no citations.
- **Application output:** either `AnsweredAnswer(answer, citations)` where each citation is resolved from the supplied passage to `document_id`, `document_name`, `page_number`, `chunk_id`, and `excerpt`; or `InsufficientEvidence` with no answer/citations. Provider/network/timeout and malformed/invalid outputs raise typed errors distinct from this normal abstention result.
- **Verification additions:** correct answer, multi-document citations, unanswerable question, invalid citation ID, and timeout, all with offline fake providers/tokenizers. CLI path uses the configurable provider and reports infrastructure errors separately.

## Execution order and planned verification

| Step | Input | Expected output | Planned check |
|---|---|---|---|
| 02.1 | Ranked passages, question and total context budget with completion reservation. | Bounded context keyed by stable source IDs, counted from exact provider messages using a model tokenizer or conservative documented policy. | Test prompt overhead, long questions, multibyte excerpts, reservation, budget boundaries, empty retrieval and preservation of source IDs. |
| 02.2 | Bounded context, provider configuration and response contract. | Validated model result or typed provider error. | Simulate valid responses, malformed output and timeouts with an offline provider substitute. |
| 02.3 | Returned citation IDs and the context supplied to the model. | Answer with resolved excerpts and page citations or an insufficiency result. | Check unknown citation IDs, explicit abstention and mechanically valid citations. Review claim support against the excerpt separately. |
| 02.4 | Labeled answerable, multi-document and unanswerable cases. | CLI demonstration with source excerpts. | Verify the whole CLI path and record the observed behavior for all three case types. |

- [x] 02.1 Build and verify bounded context against the exact provider messages using an offline controlled counter and conservative default policy.
- [x] 02.2 Implement and verify provider integration.
- [x] 02.3 Resolve citations and verify abstention.
- [x] 02.4 Verify the public CLI answer path against an OpenAI-compatible test service.

## Verification results · 2026-11-20

- Added [generation and citation application rules](../../src/answers/application.py): whole ranked passages are selected under a prompt-token budget, source IDs and original excerpts are preserved, and answer output is validated against supplied passages.
- Added [OpenAI-compatible provider adapter](../../src/providers/openai_compatible.py) for endpoint/model/key/timeout settings and [answer CLI mode](../../src/cli/main.py) using `search --answer`; it displays the answer and resolved filename, one-based page, and excerpt. Provider failures print `answer error` and exit nonzero; abstention is a successful normal result.
- Added offline tests for budget limits and source ID preservation, a correct answer, a multi-document answer, unanswerable abstention, invalid citation IDs, timeout distinction, and CLI citation display.
- Commands run on Windows with Python 3.13.16 and workspace-local uv cache: `uv run --locked --offline ruff check .` (passed), `ruff format --check .` (passed), `mypy` (passed: 13 source files), `pytest` (passed: 24 tests).
- The model provider was exercised using fake providers only. No credentialed/live provider call was made; endpoint interoperability and real generation quality remain pending. Claim-level citation support has not been judged; mechanical citation resolution is covered.
- Initial checks using uv's default cache failed because it could not write its interpreter cache outside the workspace. Re-running with `UV_CACHE_DIR` pointed at `.uv-cache` succeeded. This was an environment issue and did not require a code change.

## Activity and review

- **2026-11-20 · Contract recorded.** Input/output, token selection, provider boundary, citation resolution, abstention and error semantics are defined above.
- **2026-11-20 · M2 implementation.** Implemented bounded passage selection, configurable OpenAI-compatible provider, strict output validation, server-side source resolution, typed provider/timeout errors, and CLI answer display. All four planned checks passed with offline substitutes and the default suite; live provider validation and claim-support review remain pending.

**Next action:** Resolve RB-010 by running `search --answer` through the public CLI against a controlled local HTTP server in a network-enabled environment. Then complete maintainer review and proceed to M3 design.

## Final smoke verification · 2026-11-21

- The configured HTTP/SOCKS proxy variables caused local testing friction. Running without proxy variables first exposed that the restricted shell could not access Hugging Face or the loopback server. Reused the existing pinned E5 artifacts via `HF_HUB_CACHE=data/local/huggingface/hub` and `HF_HUB_OFFLINE=1`, cleared proxy variables only in the smoke process, and ran the public CLI with network-enabled execution against an ephemeral local OpenAI-compatible HTTP stub.
- Answerable Persian query: exit code 0; returned the expected Persian answer and a mechanically resolved citation to `fa-observatory.pdf`, physical page 1.
- Unanswerable query: exit code 0; returned the explicit insufficient-evidence result. The controlled stub observed both requests and confirmed the configured model name, system/user roles, and serialized passage payload. No external provider was called.
- [RB-010](../issues.md#rb-010--local-http-provider-smoke-run-could-not-connect) is resolved. Live provider behavior and claim-level citation support remain outside this local HTTP contract check.
- Earlier offline verification on 2026-11-21: Ruff, formatting, mypy, and 26 offline pytest checks passed. The 27-test result reported by the maintainer also stands; no tests were rerun during this smoke check.

**Next action:** Maintainer review of completed M2, then begin M3 planning.

## OpenRouter debugging follow-up · 2026-11-21

- The maintainer reported HTTP 401 using OpenRouter. Inspection of `.env` configuration (without reading or recording the API key) found the endpoint set to `https://openrouter.ai/api/v1`; the adapter posts to the configured URL as-is, so the Chat Completions route must be included.
- Added opt-in diagnostics enabled by `DEBUG=true`: request endpoint, model, message roles, prompt byte count, whether a key is configured, and up to 8 KB of an HTTP error response. The API key and authorization header are never logged.
- See [RB-011](../issues.md#rb-011--openrouter-endpoint-and-authorization-diagnostics). Rerun using `https://openrouter.ai/api/v1/chat/completions`; if authorization still fails, use the provider error body to diagnose key/account/model access. No live API request was made by this change.

## Dotenv loading follow-up · 2026-11-21

- Added `python-dotenv` and load the project-root `.env` before model or provider initialization. `.env.example` now includes the local Hugging Face cache path and offline mode, in addition to provider and generation budget settings. Relative cache sample is resolved against the project root.
- README now instructs copying `.env.example` once and editing it; the CLI loads it automatically on each invocation. Existing process environment variables retain precedence (`load_dotenv` default behavior).
- [RB-012](../issues.md#rb-012--cli-did-not-load-dotenv-configuration) is resolved. Verified automatic loading through the CLI entry point: `HF_HUB_CACHE` became the absolute project cache path, `HF_HUB_OFFLINE=1` loaded, and an API key was detected without printing its value or making a provider request. Ruff, format, mypy and all 27 offline pytest tests passed.

## Verification results · 2026-11-21

- Corrected RB-009: context selection now counts the same system instruction and serialized user JSON passed to the HTTP adapter. The default model-agnostic policy counts UTF-8 bytes plus 40 chat/request framing tokens and reserves 512 output tokens; `RADBARG_LLM_CONTEXT_BUDGET` and `RADBARG_LLM_MAX_OUTPUT_TOKENS` configure those limits. Byte counting is conservative and may under-use provider context windows; provider-specific tokenization and hidden provider-side framing remain provider-dependent.
- Added offline checks for exact prompt messages, multibyte Persian content, long-question rejection and output-token reservation. `uv run --locked --offline ruff check src tests`, `ruff format --check src tests`, `mypy`, and `pytest` passed; pytest reports 26 passed.
- Attempted `search --answer` with a local endpoint configured. The run failed before HTTP generation because E5 model initialization encountered the environment SOCKS proxy without `socksio`. A loopback HTTP service was not reached, so RB-010 remains open and CLI/provider interoperability is not yet verified end to end.

## Independent management review · 2026-11-20

- Ruff, format checking and mypy passed. All 24 offline tests passed.
- [RB-009](../issues.md#rb-009--generation-budget-counts-a-different-prompt) remains open. The CLI passes the E5 passage token counter to `answer_question`, while `select_context` measures a prompt containing its default instruction. The HTTP adapter sends a separate system instruction and the serialized user payload. The recorded `token_count` therefore does not describe the full provider request, and the 4,096-token limit is not measured with the generation model's tokenizer.
- Attempted the public `search --answer` path with the cached E5 model and a local OpenAI-compatible HTTP stub. The sandbox rejected the local connection and the CLI returned `answer error: model provider request failed`. Repeating without proxy environment variables gave the same result. Provider interoperability and the public CLI path remain unverified end to end here.
- The fake-provider tests verify answer, abstention, citation ID validation and timeout behavior. Claim-level support and actual model behavior still require evaluation.

## Independent management review · 2026-11-21

- RB-009 is resolved by the exact-message counter and reserved completion budget above. The 4,096 default is a total context budget, of which 512 is reserved for output.
- The attempted CLI smoke run failed during E5 initialization because the environment SOCKS proxy requires missing `socksio`; it did not reach the local HTTP endpoint. RB-010 remains open.
