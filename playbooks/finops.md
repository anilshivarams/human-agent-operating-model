# FinOps Playbook (Multi-Cloud, Advisory)

A practical governance playbook for controlling cloud spend across **Azure (primary)**, **GCP**, and **Huawei Cloud** without compromising reliability or delivery speed.

## Order of Optimization Levers

Always execute levers in this sequence so commitments are never purchased on top of waste:

1. **Allocate:** Assign ownership to every resource before optimizing.
2. **Kill idle and orphaned resources:** Remove unattached disks, orphaned public IPs, stale snapshots, and unused load balancers.
3. **Schedule non-production:** Shut down or scale down dev, test, and staging compute outside working hours.
4. **Rightsize with SLO headroom:** Tune VM SKUs, Kubernetes node pools, and managed database tiers using 30 to 90 day P95 utilization, preserving failover headroom.
5. **Storage and snapshot lifecycle:** Enforce automated tiering (hot -> cool -> archive) and retention policies on object storage, logs, and backups.
6. **Egress and network paths:** Audit cross-region transfers, NAT gateway throughput, and private endpoint routing to eliminate avoidable egress fees.
7. **Commitments last:** Lock in discounts only after steady-state usage is clean.

## Core Governance Standards

- **Tagging and Allocation:** Require `team`, `service`, `environment`, `cost_center`, and `owner` tags on all billable resources (enforced via Azure Policy, GCP resource labels, and IaC pipeline checks). Target **>95%** of total spend allocated.
- **Commitment Discipline:** Baseline steady-state compute on a **30 to 90 day floor**, target **70 to 85% coverage** via Azure Reservations / Savings Plans, GCP Committed Use Discounts, or Huawei Cloud Reserved Instances, and review utilization and coverage monthly.
- **SLOs Are Hard Constraints:** Never trade an availability incident or latency regression for a cost saving. Every rightsizing proposal includes rollback steps and P95/P99 headroom verification.
- **Unit Economics:** Track cost per transaction, cost per active tenant, or cost per API call alongside gross spend so healthy business growth is never mistaken for waste.
- **Agent Unit Economics:** In the weekly audit, measure cost per independently accepted agent task, including retries and human review, using the [outcome review](../docs/outcome-review.md).
- **Anomaly Triage:** Flag daily spend variance above **15%** (or an absolute spike above team budget threshold) for investigation within 24 hours. Investigate root cause first; never auto-terminate production workloads.

## Agent Action Boundaries

| Activity | Agent Authority | Gate / Approval |
|---|---|---|
| Read billing exports, tag compliance, and utilization metrics | Autonomous (Tier 0) | None |
| Draft rightsizing PRs, orphaned-resource cleanup lists, and monthly FinOps digests | Autonomous draft / PR (Tier 1) | Quality Gate `PASS` |
| Apply non-prod shutdown schedules via IaC | Supervised (Tier 1/2) | Quality Gate + PR approval |
| Delete data-bearing volumes, resize prod databases, or purchase commitments | Human-only sign-off (Tier 2) | Full Triple Gate + Explicit Human `YES` |
