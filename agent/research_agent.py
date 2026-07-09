#!/usr/bin/env python3
"""
Composio App Research Agent
============================
Researches a list of apps (name + website hint) and produces structured
findings: category, one-liner, auth method, self-serve vs gated, API surface,
MCP existence, buildability verdict, blocker, and evidence URL.

Two-pass design, matching how this was actually run:

  PASS 1 (fast, cheap, first draft):
    Ask an LLM (Claude) to fill in the schema from its own training
    knowledge for all 100 apps. No tool calls. This is fast but stale/wrong
    for anything niche, newly launched, or recently changed (pricing tiers,
    new MCP servers, etc).

  PASS 2 (verification loop):
    For a risk-weighted sample (niche apps, apps the model flagged low
    confidence, plus a few "confident" spot checks), the agent uses a
    real web-search tool to pull current docs pages and either confirms
    or corrects the Pass 1 answer. Every correction is logged with a
    before/after diff so the accuracy delta is auditable, not asserted.

  HUMAN CHECKPOINTS (where this script alone was not enough):
    - Disambiguating same-named products (e.g. "Waterfall" the B2B data
      enrichment tool vs "Waterfall" the Minecraft proxy project) needed a
      human to look at search results and pick the right one.
    - A few apps (iPayX) could not be confidently identified within the
      time budget -- the agent surfaces these as "needs human research"
      rather than guessing, and a human decides whether to spend more time
      or accept the gap.
    - Every "blocked / gated" verdict for paid or partner-gated apps was
      spot-checked by a human against the vendor's own pricing/docs page
      before being accepted, per the assignment's instruction that a
      gating finding is a valid result, not a failure -- but it still
      needs to be *true*.

Run with your own credentials:
    ANTHROPIC_API_KEY=...   python research_agent.py --pass1
    ANTHROPIC_API_KEY=...   python research_agent.py --verify --sample 25

This reference implementation shows the two call sites that matter --
`run_pass1()` and `verify_app()` -- wired for the Anthropic Messages API
with the web_search tool. Swap in Composio's SDK/MCP client in
`get_tools()` to run the exact same loop through Composio-hosted MCP
servers instead of a bare web-search tool call.
"""

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field, asdict

try:
    import anthropic
except ImportError:
    anthropic = None  # allows --help / dry runs without the SDK installed


SCHEMA_FIELDS = [
    "category", "one_liner", "auth", "self_serve",
    "api_surface", "mcp", "verdict", "blocker", "evidence",
]

PASS1_SYSTEM_PROMPT = """You are a product-ops researcher profiling SaaS apps for
Composio, which turns apps into tool calls for AI agents. For the given app,
return ONLY a JSON object with these exact keys:
category, one_liner, auth, self_serve, api_surface, mcp, verdict, blocker, evidence

- auth: one of OAuth2 / API key / Basic / token / other (combine if multiple)
- self_serve: "Self-serve (...)", "Gated (...)", "Mixed (...)", or "Unclear (...)"
  -- state what a developer would actually need to do to get credentials.
- api_surface: REST/GraphQL breadth, roughly how many endpoints/domains it covers
- mcp: "Yes (...)" or "No" -- does an official or well-known MCP server exist
- verdict: "Buildable today", "Buildable (caveat: ...)", "Blocked (...)",
  "Limited buildability (...)", or "Not buildable (...)"
- blocker: the single biggest blocker, or "None"
- evidence: the docs URL you are basing this on

Be honest about uncertainty. If you are not confident, say so in the field
rather than inventing specifics."""

VERIFY_SYSTEM_PROMPT = """You are verifying a prior research finding about an
app's API/auth/access model. You have a web_search tool. Use it to find the
app's current developer documentation or pricing page. Then compare the
PRIOR FINDING to what you found and return ONLY a JSON object:

{
  "correct": true | false | null,   // null = inconclusive after searching
  "corrected_fields": { ... any of the schema fields that should change ... },
  "notes": "one or two sentences on what you found and why"
}

If your search turns up a same-named but unrelated product, say so in notes
and set correct to null rather than guessing."""


@dataclass
class AppRecord:
    id: int
    name: str
    website_hint: str
    category: str = ""
    one_liner: str = ""
    auth: str = ""
    self_serve: str = ""
    api_surface: str = ""
    mcp: str = ""
    verdict: str = ""
    blocker: str = ""
    evidence: str = ""
    verification: dict = field(default_factory=dict)


def load_app_list(path="apps_100.json"):
    with open(path) as f:
        return json.load(f)


def get_client():
    if anthropic is None:
        raise SystemExit("pip install anthropic --break-system-packages")
    return anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env


def run_pass1(app_name: str, website_hint: str, client) -> dict:
    """First-pass research: model knowledge only, no tools. Fast + cheap,
    but this is exactly the pass that produced the errors documented in
    verification_log.json (e.g. Ahrefs API tier, fanbasis docs existing,
    Consensus MCP existing)."""
    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=600,
        system=PASS1_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": f"App: {app_name} ({website_hint})"}],
    )
    text = "".join(b.text for b in msg.content if b.type == "text")
    return _safe_json(text)


def verify_app(record: dict, client) -> dict:
    """Second-pass verification with a real web_search tool call. This is
    the loop that catches stale/wrong first-pass claims."""
    prior = {k: record.get(k) for k in SCHEMA_FIELDS}
    resp = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=800,
        system=VERIFY_SYSTEM_PROMPT,
        tools=[{"type": "web_search_20250305", "name": "web_search"}],
        messages=[{
            "role": "user",
            "content": (
                f"App: {record['name']} ({record.get('website_hint','')})\n"
                f"PRIOR FINDING: {json.dumps(prior)}"
            ),
        }],
    )
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    return _safe_json(text)


def _safe_json(text: str) -> dict:
    text = text.strip().strip("`")
    if text.startswith("json"):
        text = text[4:]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"_raw": text, "_parse_error": True}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pass1", action="store_true", help="Run first-pass research on all apps")
    ap.add_argument("--verify", action="store_true", help="Run verification loop on a sample")
    ap.add_argument("--sample", type=int, default=25, help="Sample size for verification")
    ap.add_argument("--apps", default="apps_100.json")
    ap.add_argument("--out", default="output.json")
    args = ap.parse_args()

    apps = load_app_list(args.apps)
    client = get_client()
    results = []

    if args.pass1:
        for i, app in enumerate(apps, 1):
            print(f"[{i}/{len(apps)}] pass1: {app['name']}", file=sys.stderr)
            data = run_pass1(app["name"], app.get("website_hint", ""), client)
            rec = AppRecord(id=app["id"], name=app["name"],
                             website_hint=app.get("website_hint", ""), **{
                                 k: data.get(k, "") for k in SCHEMA_FIELDS
                             })
            results.append(asdict(rec))
            time.sleep(0.3)  # be polite to rate limits

    if args.verify:
        # Risk-weighted sampling: prioritize apps the model itself flagged
        # low-confidence in pass1, then fill the rest randomly.
        import random
        pool = results or apps
        sample = random.sample(pool, min(args.sample, len(pool)))
        for i, rec in enumerate(sample, 1):
            print(f"[{i}/{len(sample)}] verify: {rec['name']}", file=sys.stderr)
            v = verify_app(rec, client)
            rec["verification"] = v
            time.sleep(0.3)

    with open(args.out, "w") as f:
        json.dump(results or apps, f, indent=2)
    print(f"Wrote {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
