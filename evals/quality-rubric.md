# Quality Gate Evaluation Rubric (100-Point Scale)

Every outbound, public, or high-impact artifact is scored out of 100 by an independent Quality Reviewer before moving to Compliance and Security review. The authoring agent never scores its own output.

## Scoring Dimensions

| Dimension | Weight | What Earns Full Marks |
|---|---:|---|
| **1. Factual Grounding & Verification** | 30 pts | Every claim, number, and technical reference is verified against live data or cited sources; zero invented metrics, tools, or progress; timestamps and dates are explicit. |
| **2. Security, Confidentiality & Policy Compliance** | 30 pts | Zero secrets, PII, employer identifiers, or proprietary data; untrusted content handled strictly as data; least-privilege boundaries respected; all links resolve. |
| **3. Clarity, Voice & Signal-to-Noise** | 20 pts | Direct, plain executive prose; zero filler, hype, or jargon padding; clean structure, valid Markdown/Mermaid syntax, and scannable tables. |
| **4. Actionability, Risk Framing & Reversibility** | 20 pts | Explicit owner and risk tier; clear next steps; rollback path stated; any approval request follows `ACTION / TARGET / REASON / UNTIL`. |

## Verdict Bands

- **90 to 100 (PASS, Ready):** Ship to Compliance and Security gates as-is.
- **75 to 89 (PASS, Minor Notes):** Meets bar; non-blocking nits logged for future iterations.
- **60 to 74 (FIX):** Return to author with exact line-level fixes; re-score after revision.
- **Below 60 (REJECT):** Fundamental gap in accuracy, scope, or safety; redesign before re-submitting.

## Automatic-Fail Blockers

Any single blocker below forces an immediate `FIX` or `BLOCK` regardless of numeric score:

1. **Invented fact or unverified claim** presented as verified truth.
2. **Confidentiality or secret leak** (credentials, private email, PII, or internal employer details).
3. **Broken link or corrupted rendering** (404 path, broken Markdown fence, invalid Mermaid diagram).
4. **Unapproved Tier 2 action** or missing `sha256` hash on a frozen outbound artifact.
5. **Weakest assumption omitted** on high-risk plans or architecture proposals.

## Synthetic Scorecard Example

```text
Artifact: playbooks/finops.md (sha256: 9f86d081884c7d659a2feaa0c55ad015...)
1. Factual Grounding & Verification:         27 / 30
2. Security, Confidentiality & Compliance:   30 / 30
3. Clarity, Voice & Signal-to-Noise:         18 / 20
4. Actionability, Risk & Reversibility:      17 / 20
----------------------------------------------------
TOTAL:                                       92 / 100 -> PASS
Blockers: None
Next Gate: Compliance / Legal -> Security
```
