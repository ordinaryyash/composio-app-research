# Composio App Research Agent — 100-app buildability study

This repo contains the research agent, raw data, and verification log behind
the case study HTML page.

## What's here

- `agent/research_agent.py` — the two-pass research agent (Pass 1: LLM
  knowledge-only draft. Pass 2: web-search-verified correction loop). Wired
  for the Anthropic Messages API; swap `get_tools()`/the tool block for
  Composio's SDK or MCP client to run the identical loop through
  Composio-hosted connectors instead.
- `agent/apps_100.json` — the 100-app input list (id, name, evidence/docs URL).
- `agent/output_pass2_example.json` — the actual Pass-2 (verified) output
  for all 100 apps, i.e. what `research_agent.py --pass1 --verify` produces.
- `agent/verification_log_example.json` — the audit trail: for each app
  sampled during verification, the prior (Pass 1) finding, what was found on
  a live search, whether Pass 1 was correct, and why.
- `data/pass1_all.json` — the unverified first-pass draft, kept for
  before/after comparison.
- `data/patterns.json` — the computed cross-app pattern analysis (auth
  distribution, self-serve vs gated by category, blocker themes, MCP
  coverage) that feeds the case study's headline findings.
- `site/case_study.html` — the single self-contained deliverable page.

## How to run it yourself

```bash
pip install anthropic --break-system-packages
export ANTHROPIC_API_KEY=sk-ant-...

# Pass 1: first draft for all 100 apps, no tools, model knowledge only
python agent/research_agent.py --pass1 --apps agent/apps_100.json --out pass1_output.json

# Pass 2: verify a risk-weighted sample with real web search
python agent/research_agent.py --verify --sample 25 --apps agent/apps_100.json --out verified_output.json
```

To run the identical loop through Composio's own MCP/SDK instead of a bare
`web_search` tool call, replace the `tools=[...]` block in `verify_app()`
with a Composio-hosted MCP server connection (e.g. a Composio-managed
web-search or browser-use toolkit) — the prompt/schema contract stays the
same, only the tool transport changes.

## How this was actually built (honest account)

1. **Pass 1** was generated from the researcher's/model's existing knowledge
   of these 100 products — fast, no tool calls, and wrong wherever a product
   is niche, recently changed pricing/API tiers, or shipped a new MCP server
   since the knowledge cutoff.
2. **Pass 2** ran real web searches against a risk-weighted sample: every
   app the first pass flagged as low-confidence or unfamiliar, plus a
   handful of "confident" spot-checks on major platforms (Slack, Notion,
   Otter, DealCloud) to make sure the sample wasn't cherry-picked toward
   apps expected to be wrong.
3. **Corrections were applied individually**, each with a before/after diff
   recorded in `verification_log_example.json` — not a blanket re-write.
4. **One app (iPayX) was left flagged "inconclusive"** rather than guessed,
   because search results returned multiple same-named, unrelated products
   and a confident identification wasn't reachable in the time available.
   This is disclosed on the case study page, per the assignment's
   instruction to say so when an app "defeats" the research.

## Where a human was needed

- Judgment calls on ambiguous gating language ("contact sales" vs a genuine
  free-tier signup button) — the agent flags these, a human makes the final
  self-serve/gated call.
- Disambiguating identically-named products in search results.
- Deciding when "inconclusive" is the honest answer rather than spending
  more search budget chasing a low-confidence lead.
- Final read-through of all 100 rows for internal consistency before
  publishing the case study.
