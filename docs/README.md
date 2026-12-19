# Constructicon documentation

[Project overview](../README.md) Â· [Quick start](../README.md#quick-start) Â· [Glossary](ARCHITECTURE.md#glossary) Â· [Open issues](https://github.com/sushiHex/constructicon/issues) Â· [Milestones](https://github.com/sushiHex/constructicon/milestones)

Constructicon turns a proposed workflow into a validated execution plan and records
what happened. To see that lifecycle first, [run the two-file example](../README.md#quick-start)
twice. The second run replays the recorded result.

## Choose a starting point

| I want toâ€¦ | Start here | Then explore |
| --- | --- | --- |
| Review a Python change locally | [Credential-free walkthrough](CHANGE_REVIEW.md) | [Review a bounded file batch](CHANGE_REVIEW.md#review-a-bounded-file-batch) |
| Build a workflow | [Components and graphs](CONTRIBUTING.md#authoring-components-and-graphs-l3l4) | [Discover available components](ARCHITECTURE.md#agent-authoring-and-introspection) |
| Connect an agent | [Control through MCP](../README.md#agent-control-through-mcp) | [Durable control plane](ARCHITECTURE.md#durable-control-plane) |
| Understand a paused run | [Parking and waking](ARCHITECTURE.md#parking-and-waking) | [Journal](ARCHITECTURE.md#journal) |
| Make a first contribution | [Maintenance rehearsal](CONTRIBUTING.md#rehearse-a-maintenance-contribution) | [Extension guides](CONTRIBUTING.md) |
| Resume work in a new session | [Contributor instructions](../AGENTS.md) | [Session checklist](WORK_TRACKING.md#fresh-agent-sessions) and [recent handoff](AGENT_HANDOFF.md) |

## Follow a run through the code

Read the [invariants](INVARIANTS.md) before changing behavior. The
[architecture](ARCHITECTURE.md) explains how the layers fit together.

1. **Author.** The [SDK](../src/constructicon/sdk/) builds the same [graph](ARCHITECTURE.md#the-graph-ir) as raw JSON. The [core contracts](../src/constructicon/core/) define its types.
2. **Admit and execute.** The [runtime](../src/constructicon/runtime/) validates the graph, seals the execution manifest and [runs the workflow](ARCHITECTURE.md#live-execution).
3. **Inspect and control.** The [API](../src/constructicon/api/) exposes durable commands, run details and [channels](ARCHITECTURE.md#channels).
4. **Verify effects.** The [substrate](../src/constructicon/substrate/) implements persistence, executors and [effects](ARCHITECTURE.md#effects). Follow [registry and release](ARCHITECTURE.md#registry-and-release) to see what permits promotion.

## Check what has been proved

| Question | Evidence and limits |
| --- | --- |
| What should a change pass? | [Delivery policy](WORK_TRACKING.md#delivery-policy), [failure tests](ARCHITECTURE.md#non-negotiable-failure-tests) and [test suites](../tests/) |
| What does Linux CI establish? | [M8 runner qualification](M8_CI.md) and [implementation record](plans/handoffs/M8-implementation-record.md) |
| How do I prepare an operator run? | [Operator procedures](../scripts/ops/README.md), [preparation coverage](operator-preparation.md) and [Codex evidence checker](codex-operator-checker.md) |
| How does the M9 selector trial work? | [Offline comparison](m9-offline-comparison.md) and [installed trial guide](plans/handoffs/M9-model-selector-guide.md) |
| Can a model review source directly? | [Offline source review](AGENT_HANDOFF.md#offline-source-review-589), [document framing](SOURCE_REVIEW_FRAMING.md), [launch identity](CLAUDE_SOURCE_REVIEW_LAUNCH_IDENTITY.md) and [live readiness in #589](https://github.com/sushiHex/constructicon/issues/589) |

The local Python walkthrough uses scripted advice. The source-review rehearsal
exercises a separate path. Neither authorizes sending source to a vendor.

## Find a decision or pick up work

- **Current work.** Use [work tracking](WORK_TRACKING.md) to check ownership and dependencies. Compare [ready issues](https://github.com/sushiHex/constructicon/issues?q=is%3Aissue%20is%3Aopen%20label%3Aready) with [open pull requests](https://github.com/sushiHex/constructicon/pulls) before starting.
- **Design decisions.** Check the [architecture decision index](adr/README.md) for status and rationale. The [design notes](designs/) cover [executor authentication](designs/EXECUTOR_AUTHENTICATION.md), [run permits](designs/RUN_PERMIT.md), [self-improvement](designs/SELF_IMPROVEMENT.md) and [revision units](designs/REVISION_UNITS.md).
- **Historical context.** The [planning archive](plans/README.md) preserves plans and implementation records. The [earlier handoff](AGENT_HANDOFF_ARCHIVE_2026-12-09.md) records prior experiments and their limits.
