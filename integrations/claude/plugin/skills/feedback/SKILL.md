---
name: feedback
description: Send feedback about s0ma to the s0ma team — you approve the exact feedback data before anything is sent.
---

# Send feedback about s0ma

Whatever the user typed after `/s0ma-feedback` is their feedback in their own words — seed the draft from it. If they typed nothing, ask ONE short question about what they want reported, then continue.

Invoking this command is itself the statement that the feedback is about s0ma, so it needs no further confirmation. (In ordinary conversation the rule is different: if someone mentions feedback without naming s0ma or kn0wthyself, ask first — other tools collect feedback too.)

Then work the journey on the `s0ma-authoring` MCP server:

1. Draft it concisely from evidence you already have: their own account, the diagnostic codes they hit, the tool or command involved. Leave unrelated source code and unrelated conversation out — never paste a file, a transcript, or a credential into the report.
2. Call `prepare_feedback` with that draft. It saves nothing and sends nothing.
3. Show the user the exact feedback data it returned, and say what its redaction report removed. Any edit of theirs means a fresh `prepare_feedback` call — the report and its fingerprint always travel together, unchanged.
4. Call `submit_feedback` with that report and fingerprint unchanged. The approval form does the asking: never state or assume that the user approved, and never read frustration as consent. Only after a yes does anything leave the machine: the first time, a request for this machine's feedback token, which carries nothing about the user, the machine or the project, and then the report.
5. Relay the outcome plainly. When it sent, give the receipt id. On a refusal, a failure, or in a client with no approval form, give the saved draft id and the one command that finishes it from a terminal: `s0ma feedback submit <id>`.

If the tool says sending is paused, or that it could not reach the s0ma team's feedback service, say so plainly in one sentence, say the report is kept as a draft on this machine, and give the draft id and `s0ma feedback submit <id>` to send it later. The public issue tracker, https://github.com/kn0w-thyself/s0ma/issues, is the other way to reach the team. Say that an issue there is public, never paste the drafted report into an issue yourself, and if they ask for help wording one, leave out anything private. Never look for, read or ask for a secret of any kind.

If the s0ma MCP server is not connected, run `s0ma feedback` in a terminal instead. It is the same journey, and it works in any client.
