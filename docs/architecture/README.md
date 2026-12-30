# Linkwise system design documents

These documents describe Linkwise-owned Rust mail forwarding, modem
interoperability, and AI-assisted station control. The software design
identifies the implemented P2P bench components and the proposed service
integration.

## Document set

- [Strategic roadmap](../roadmap/README.md) — December 2026 evidence review, release sequence and requirement checks.

- [System architecture](system-architecture.md) — context, stakeholders,
  viewpoints, components, deployment, data flow, decisions, and traceability.
- [Software design](software-design.md) — layered runtime, component
  responsibilities, typed software ports, transaction flows, session/PTT
  state machines, data model, and deployment design, with PlantUML sources.
  See [Rust mail forwarding](software-design.md#rust-mail-forwarding) for
  the current direction and delivery boundaries.
- [Requirements and use cases](requirements-and-use-cases.md) — prioritized
  system requirements, actors, use cases, and proposed verification methods.
- [Station integration status](station-integration-status.md) — implemented
  station and modem boundaries, verified cases, and remaining release gates.
- [Application compatibility](application-compatibility.md) — proposed versioned
  host adapters, shared modem ownership, OSI mapping and VarAC qualification.
- [VarAC chat implementation plan](varac-chat-plan.md) — proposed Rust terminal
  client, modem integration, mixed-peer qualification, and documentation gates.
- [Winlink link inventory and tracking](winlink-link-tracking-design.md) — the
  definitions, data model, counters, MCP tools, refresh strategy, and acceptance
  checks for managing gateway/channel opportunities and actual session history.
- [HF Sounder implementation plan](hf-sounder-plan.md) — autonomous campaigns,
  the passive survey worker, known BW500 probes and station prerequisites.
- [RF and AI link-management simulation](rf-agent-simulation-design.md) — the
  proposed fidelity ladder, agent/truth isolation, scenarios, baselines,
  metrics, and validation gates for evaluating link-selection decisions.
- [Adaptive network implementation plan](adaptive-network-implementation-plan.md)
  — proposed durable multi-hop overlay, contact scheduling, simulator, dependency
  decisions, implementation milestones, and measurable release gates.
- [Adaptive network research and evidence](adaptive-network-research-and-evidence.md)
  — standards, deployments, implementation options, and an audit of existing
  Linkwise test data and its limits for global-network calibration.
- [MCP interface design](mcp-interface-design.md) — proposed resources, tools,
  schemas, errors, and control contracts, including policy-gated PTT key-up
  and always-available key-down.
- [NIAP evaluation-readiness plan](niap-evaluation-readiness.md) — proposed
  scope, engineering phases, evidence and acceptance criteria.
- [Safety, security, and reliability](safety-security-reliability.md) — safe
  states, hazards, invariants, authorization, leases, and failure handling.
- [Architecture whitepaper source](../whitepaper/linkwise-architecture-whitepaper.tex)
  — stakeholder-oriented narrative and system overview in LaTeX.

## Status and change policy

All statements about capabilities not present in the source tree are proposals.
Requirements with provisional timing or quality values are marked `TBD`; they
must be replaced by measured values before they become acceptance criteria.
Architecture decisions are marked `Proposed` until confirmed by implementation
and review. The evidence ledger and modem research status remain in
[`../../lab-notes/lab-notes.tex`](../../lab-notes/lab-notes.tex).

## Template survey

The [`acq-latex-templates` source revision](https://github.com/8r4n/acq-latex-templates/tree/fef160e37542fd7bc8e62de81404a83b8634a396)
was cloned at commit `fef160e` and surveyed. Its Software Architecture
Description (SAD), Software Design Description (SDD), and Software Requirements
Specification (SRS) structures informed the viewpoint, component, traceability,
and qualification organization in this document set. The repository's
`dodacqdoc` class and acquisition-specific marking conventions were not reused;
the whitepaper uses a standalone `article` class.
