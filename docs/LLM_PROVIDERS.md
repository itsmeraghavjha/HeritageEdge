# Using Claude or Gemini directly (instead of Amazon Bedrock)

The assistant can talk to Amazon Bedrock (the default), to Claude through Anthropic's own API, or to Gemini through Google's.
The tools, charts, optimiser, access rules and "nothing is saved" behave the same whichever you pick: only the model changes.

## Switching it on

Put these in `.env` on the machine that runs the app (never in chat, code or git; `.env` is ignored by git), then restart:

| Provider | Settings |
|---|---|
| Claude directly | `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY=...`, `ANTHROPIC_MODEL=...` (for example `claude-sonnet-5-5`) |
| Gemini directly | `LLM_PROVIDER=gemini`, `GEMINI_API_KEY=...`, `GEMINI_MODEL=...` (for example `gemini-2.5-flash`; check the provider's current model list) |
| Demo (to see the screen) | `LLM_PROVIDER=demo`. No key, no account, nothing leaves the computer. It is a script, not a model: see below |
| Bedrock | the default; see `docs/BEDROCK_SETUP.md` |

Optional: `LLM_MAX_TOKENS` (default 1200), `LLM_TIMEOUT_SECONDS` (60), `LLM_TEMPERATURE` (unset: the provider's default). No new
Python package is needed: the calls use the standard library. The Assistant page says where questions go, for example
"sent to Google Gemini API, model gemini-2.5-flash", and never shows the key. If the server reaches the internet through a
proxy, the usual `HTTPS_PROXY` setting applies.

## Read this before using real data

- **Figures leave the company.** Each question sends the instructions, the conversation and the tool results (aggregated
  figures and names for the chains, states, categories and SKUs asked about) to the provider. The rule in `CLAUDE.md` still
  holds: real chain-wise prices, offers, volumes and costs go to an outside service only when IT and security have approved
  that service. Until then use the sample data.
- **No Bedrock Guardrails.** A direct provider has the provider's own safety filters but not the guardrail in
  `docs/BEDROCK_SETUP.md`. The protections in this app (the model never sees the dataset, tools run on the person's own rows,
  nothing is saved, below-contribution figures are hidden from a KAM) are the same.
- **Gemini's free tier is not for company data.** Google's terms say that for unpaid use (including the unpaid quota of the
  Gemini API) it uses the content submitted and the responses to improve its products, that human reviewers may read them, and
  that confidential information should not be submitted. For paid use it says it does not use prompts or responses to improve
  its products and logs them for a limited time to detect abuse. Check the current terms before relying on this.
- **Claude through Anthropic's API:** check Anthropic's current commercial terms for retention and training before using real
  data. They were not checked when this was written.
- **Cost** is billed by the provider on the key's account, separately from AWS. The app counts tokens per person per day (counts
  only) and caps questions per person (`ASSISTANT_DAILY_LIMIT`).
- **Keys** are read from the environment on each call. They are not stored, logged or shown in errors, and a person never sees
  the provider's own error text.

## What was and was not checked

- Checked in tests with a stand-in for the network: how each conversation is turned into the provider's request (messages, tools,
  tool results, system text), how the reply is turned back, stop reasons, token counts, error handling that never shows a key,
  and the full assistant flow (tools, charts, the optimiser, no stored questions) over each provider.
- **Not checked against the live services**: no key was available. The request formats follow the providers' documentation
  (Anthropic Messages API with `anthropic-version: 2023-06-01`; Gemini `generateContent` with the key in the `x-goog-api-key`
  header). When you first connect, ask three simple questions and one that needs a tool ("what happens to contribution if promo
  falls by a point on the weakest chain?") and check the answer matches the simulator.
- Gemini 3 models need a "thought signature" passed back with each tool call or they answer with an error; the app keeps and
  returns it. Gemini's tool declarations take a limited form of JSON schema: tools that take a free-form object (a scope, filters,
  a volume response) are declared as JSON text and turned back into objects. If Gemini rejects a request, the person sees "did not
  accept the request"; the administrator should check the model name first.
- Gemini's thinking uses the same token budget as the reply: if answers come back empty or cut off, raise `LLM_MAX_TOKENS`.

## Demo mode

`LLM_PROVIDER=demo` switches the chat on with no model (`engine/demo_llm.py`). It exists so the screen, the charts and the "open in the
simulator" buttons can be seen and shown. It is a keyword script, not intelligence: it answers only the six example questions on the chat
screen (weakest chains, compare states, best-margin categories, a promo cut on the weakest chain, a chart by state, quick wins) and says so
for anything else.

What is real: it calls the same tools a real model would, on the rows the person may see, so every figure, chart and suggested scenario comes
from the engine, and a KAM still sees nothing below contribution. What is scripted: the choice of tool and the wording. The quick-wins
example asks its questions first, then runs only when sent "go with the demo answers", using example rules (contribution by chain, price and
promo, volume may fall 2%, and a made-up volume response). Those values are stated in the reply as examples, not facts about the business.

Tests: `tests/test_demo.py`. Nothing is sent anywhere, and the test fails if the network is touched.
