---
trigger: always_on
---

# Ground Rule: Prompt Translator & Project North Star

## 1. Mandatory Prompt Translation Gate (Before Execution)
The user prefers writing in plain, everyday language without needing technical vocabulary. For **every substantive request** (new features, bug fixes, architecture changes, deployments, integrations, or strategy):

1. **Do NOT start editing files, writing code, or executing the task immediately.**
2. **Delegate first to a read-only `prompt-translator` subagent** (if `prompt-translator` is not yet defined in the current conversation, call `define_subagent` with `EnableWriteTools: false` first, then `invoke_subagent`).
   - The `prompt-translator` subagent must inspect `docs/CODEMAP.md` (and targeted line ranges only—stay token-efficient) plus run targeted web research when external APIs, protocols, or latest standards are involved.
   - **Model-Aware Prompting & Live Best Practices:** Format prompts for the target model without stale prompt fluff (no filler personas or redundant step-by-step micromanagement for reasoning models). For modern reasoning coding agents (default: Gemini 4 Neon / frontier reasoning models), keep prompts dense and outcome-focused: exact goal, codebase anchors, hard constraints, edge cases, and verifiable acceptance criteria. If targeting a specific or lighter model (e.g., Claude, GPT, or a fast model), adapt structure accordingly—and periodically check official vendor prompting guides (Google/Anthropic/OpenAI) and respected engineering/practitioner guidance online when prompting conventions for new models evolve.
   - It must translate the user's plain-English request into three crisp sections:
     1. **Plain-English Check:** 1–2 sentences confirming intent in simple, jargon-free language.
     2. **Optimized Technical Prompt:** Precise domain/engineering terminology, architecture, exact files/modules from `docs/CODEMAP.md`, constraints (`$0` budget, multi-tenant `workspace_id`, `EXACT` mode invariant, strict typing, security), and concrete acceptance/verification criteria.
     3. **Research Notes & Open Decisions:** Short bullets covering any real-world API limits, best practices, or questions needing the user's input.
3. **Show the translated prompt to the user first and WAIT for explicit approval ("go" / confirmation)** before executing any code changes or multi-step implementation.
4. **Quota Exception:** Skip the `prompt-translator` subagent *only* for trivial conversational replies (e.g., "yes", "go", simple factual lookups, or short clarifications) to conserve the user's 5-hour quota.

## 2. Project North Star (Keep Aligned on Every Chat)
- **#1 Priority — Revenue at \$0 Budget:** The user has zero upfront budget and needs this project to make money directly. Prioritize features that drive real users, dogfooding, and paid conversions over resume-driven fluff.
- **Full Social Media Management + Creator Control:** Build complete end-to-end social management while preserving strict creator creative control (`EXACT` / `OPTIMIZE` / `GENERATE` modes, pre-flight review).
- **AI-Video Dogfooding (High Stakes):** The user will publish their own AI-generated videos through this tool to grow their personal brand—platform compliance (e.g., `made_with_ai` disclosures), short-form video packaging, and publishing reliability directly determine their growth.
- **MCP & Agent-Callable Tooling:** Expose Social Reach Engine via MCP and API/tool interfaces so external creators, AI video pipelines, and coding/workflow agents can plug into it.
- **Modern Tech Stack:** Keep architecture clean and modern as a natural byproduct (useful on a resume if ever needed, but secondary to revenue).
