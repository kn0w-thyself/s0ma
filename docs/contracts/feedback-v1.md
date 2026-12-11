# s0ma feedback contract — `s0ma-feedback@1` (feedback-v1)

**Status:** Frozen contract — owner-ratified 2026-08-27
**Re-frozen:** in place as revision r7 on 2026-12-10, on the owner's
instruction: a machine gets its feedback token with no key and no account
(keyless feedback, stage 1). Every passage r7 changed is marked *(r7)*, and
§13's r7 row lists them. Governing PRD clauses from r7: `references/s0ma-prd.md`
v1.25, FR-FB-5 and the NFR-6 feedback exception as amended; ADR-004 with its
Amendment 1.
**Date:** 2026-08-27
**Applies to:** the beta feedback function shipping in 0.19.0 across
`s0ma-dsl` (engine + CLI), `s0ma-mcp` (tools + prompt), and the kn0wthyself
control plane (`account.kn0wthyself.ai`). `s0ma-core` is untouched.
**Governing ADR:**
[`ADR-004`](../adr/ADR-004-feedback-architecture.md)
**Governing PRD clauses:** `references/s0ma-prd.md` v1.9 — §7.7 (FR-FB-1..12),
NFR-6 narrow feedback exception, NFR-8, INV-6, INV-9
**Owner decisions frozen here:** FD-1, FD-2, FD-3, FD-8, FD-9, FD-11, and the
owner walkthrough adjustments A-1, A-2, A-3
**Source of record:** `plans/s0ma-release-pipeline-feedback-1.md` §5.1–§5.8 and
§5.12, and `plans/notes/feedback_function_notes.md` (the owner's product notes)

## 0. Authority and scope

Per the AGENTS.md authority order this document is a **frozen contract**
(authority level 4): it sits below the owner's current instruction and an
owner-approved plan (1), the PRD (2), and the versioned DSL spec (3), and above
executable tests, implementations, READMEs, and guides. It is authoritative
over the plan section it was copied from: once this file exists,
`plans/s0ma-release-pipeline-feedback-1.md` §5 is that plan's *draft* of this
contract, and this file governs.

No milestone may rename a surface, change a wire format, add a persisted field,
loosen a cap, or alter a redaction rule below without owner review and a
versioned re-freeze recorded in §13. A green gate is evidence, not permission.

**Section numbering mirrors the source plan:** contract §N freezes plan §5.N.
Frozen text is reproduced with its original cross-references intact, so a
"§5.N" appearing inside it resolves to §N of this document (`§5.5` → §5,
`§5.3` → §3, `§5.1.4` → §1.4). §9, §10, and §11 are deliberately *not* frozen
here and say so. References written as plain "§N" are this document's own.

**Spelling (INV-1):** the product is `s0ma` — lowercase s, digit zero, m, a — in
every identifier, config key, document, and user-visible string in this
contract's scope.

---

## 1. Recorded refinements of the owner's notes (plan §5.1)

These are deliberate, recorded refinements of
`plans/notes/feedback_function_notes.md`; the notes remain binding wherever
this contract does not refine them.

1. The envelope gains one optional free-prose field `details` (≤ 8000 chars)
   — the CLI's interactive compose needs a place for prose that is not
   expected/actual/reproduction.
2. `prepare_feedback` is **pure** (no draft write, no network) so its
   `readOnlyHint=true` is honest (the notes flagged this exact honesty risk).
   Drafts are written by `submit_feedback` on decline/failure and by the CLI.
3. No `--anonymous` flag anywhere: submissions are pseudonymous by design
   (notes trust rule 6 — never claim anonymity the system cannot prove).
   Operator-side pseudonym-first display (FD-9) is the privacy mechanism.
4. INV-5 determinism governs **emitted artifacts**; feedback runtime state
   (draft ids, idempotency keys, pseudonyms) requires randomness by design.
   ADR-004 records this boundary so executors do not over-apply INV-5.
5. Consent rows: MVP writes one `feedback_consents` row per submission
   (`mode='per_submission'`, `approval_method` ∈
   `{'mcp_elicitation','cli_tty'}`) in the same transaction — satisfying the
   notes' `consent_id NOT NULL` without building standing-consent machinery.
6. The server **rejects** on detected sensitive content
   (`SENSITIVE_CONTENT`), never rewrites — preserving hash continuity
   (notes §7.4).

---

## 2. Endpoints (plan §5.2)

All endpoints live on the existing Cloudflare control plane and sit behind the
established D-5 structured-error contract.

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /api/feedback/token` *(r7)* | **none:** no `Authorization` header at all | The keyless mint. Body empty or `{}` (a `pseudonym` key is accepted as on the keyed path; a client built to r7 sends no body). Creates a device (§2.2) and mints its token. 200: `{ok, token, token_prefix, expires_ts, scopes}`, the keyed path's shape exactly, with no key saying how the token was minted; plaintext shown once; hash-at-rest. A header that is present but unusable (`Bearer` with nothing after it, a bad key) stays on the keyed path below and answers `INVALID_KEY` 401 as before, so a broken released client never becomes a device by accident. Limits and order of checks: §2.4. Logs one `entitlement_events` row of kind `feedback_token` with `account_id` NULL and detail `issued_device:<token_prefix>`, and nothing about the address or the device id. |
| `POST /api/feedback/token` | `Bearer <license-key>` (entitled: `free_tester`/`active`) | Exchange for a scoped feedback token. Body `{"pseudonym": "<opaque-id>"}` optional. 200: `{ok, token, token_prefix, expires_ts, scopes}` — plaintext shown once; hash-at-rest. Rate: 5/hr/key. Logs `feedback_token` event. |
| `POST /api/feedback` | `Bearer <feedback-token>` (scope `feedback:write`), either kind *(r7)* | Submit one envelope. Headers: `Idempotency-Key: <client-uuid>` (required), `Content-Type: application/json`. Body: `s0ma-feedback@1` envelope. 200: receipt (§5.3). Same key replays the original receipt with `"replayed": true`. Rate: 10/hr/token, 30/day/account (+ existing IP limits). *(r7)* The daily limit is per reporter, an account or a device (§2.3); a device token also meets the pause switch and the global report cap of §2.4. |
| `GET /api/feedback` | `Bearer <feedback-token>` (scope `feedback:write`), either kind *(r7)* | List the caller's own reports (matched by recomputing `reporter_id` from the token's account): newest-first, ≤ 100 rows of `{feedback_id, received_ts, category, impact, summary, status}`. Rate: 30/hr/token. *(r7)* For a device token, `reporter_id` is recomputed from the device (§2.3). |
| `DELETE /api/feedback/<id>` | `Bearer <feedback-token>` (scope `feedback:delete-own`), either kind *(r7)* | Deletes exactly ONE own report (ownership = `reporter_id` recompute match; 404 otherwise, non-enumerating) per FD-1 semantics. 200 `{ok, feedback_id, status:"deleted"}`. Rate: 30/hr/token. |
| `GET /admin/feedback` (+ `POST /admin/feedback/update`) | Cloudflare Access (like `/admin/`) | Inbox: list/filter/detail/status transitions/notes-as-events/deletion honoring. |

*(r7)* The keyed exchange in the second row is unchanged line for line. It is
served for released clients only: no client built to r7 sends it, and none
asks for, reads, sends or names a license key, or behaves differently by how
its token was minted. The three content endpoints take a token of either kind
(§2.2) and answer as before, apart from what §2.4 adds for device tokens.

### 2.1 Error codes

Error codes (all `{ok:false, code, remediation}` + correct HTTP status):
`INVALID_TOKEN` 401 · `NOT_ENTITLED` 403 · `SCHEMA_INVALID` 400 ·
`PAYLOAD_TOO_LARGE` 413 · `SENSITIVE_CONTENT` 422 · `RATE_LIMITED` 429
(+ `Retry-After`) · `NOT_FOUND` 404 · `BAD_REQUEST` 400. New codes join the
D-5 matrix; the installer/docs troubleshooting tables gain rows at FB-M10.
*(r7)* One code is added, `FEEDBACK_PAUSED` 503, and it is the only one.

Tabulated for implementers:

| Code | HTTP | Raised when |
|---|---:|---|
| `INVALID_TOKEN` | 401 | Missing/malformed/unknown/expired/revoked bearer token, or a token lacking the required scope |
| `NOT_ENTITLED` | 403 | Token-exchange caller's account is not `free_tester`/`active` *(r7: also an account token's account on any feedback endpoint, as r2 item 2 already said; never for a device token, which has no account)* |
| `SCHEMA_INVALID` | 400 | Envelope fails schema tag, enum, cap, or context-allow-list validation |
| `PAYLOAD_TOO_LARGE` | 413 | Serialized body exceeds 32 KB |
| `SENSITIVE_CONTENT` | 422 | Server-side sensitive screen matched; response names the offending **type**, never the value |
| `RATE_LIMITED` | 429 | Any limit in the table above, or a keyless limit of §2.4 *(r7)*; response carries `Retry-After` |
| `NOT_FOUND` | 404 | Unknown feedback id, or an id owned by another reporter (non-enumerating) |
| `BAD_REQUEST` | 400 | Missing `Idempotency-Key`, wrong content type, malformed JSON |
| `FEEDBACK_PAUSED` *(r7)* | 503 | The pause switch of §2.4 is on and the request is a keyless mint or a `POST /api/feedback` with a device token. No `Retry-After`: a pause has no known end. The remediation says the report is kept as a draft on the person's machine and names the public issue tracker, `https://github.com/kn0w-thyself/s0ma/issues`. A client that receives it keeps the draft, shows the remediation, and neither mints nor retries. |

Deletion never returns 403 for a wrong owner: ownership failure and
non-existence are indistinguishable by design.

### 2.2 Feedback token format

Feedback token format: `s0ma_fb_` + base64url(32 B), display prefix = first
12 chars. Hash-at-rest identical to the license-key discipline (H2/D-3).
Multiple live tokens per account allowed (per-device); revocation:
account-level revocation revokes its feedback tokens too.

Expiry is 180 days (FD-3). The license key is exchanged for this token once and
**never** accompanies an envelope (FD-4, FR-FB-5).

*(r7)* **A token belongs to an account or to a device.** The format, the
display prefix, hash-at-rest and the scopes are the same for both.

- An **account** token is minted by the keyed exchange, which only released
  clients use. It keeps the fixed 180-day expiry above and the entitlement
  check on every request (r2 item 2).
- A **device** token is minted by the keyless mint (§2). A device is its
  identifier, `dv_` followed by 32 random lowercase hex characters, made at
  mint and held only on its token row. Nothing else is stored about it: no IP
  address, no user agent, no installation pseudonym, no account. A device
  token has no entitlement check, because there is no account. Its expiry
  slides: when the token's `last_used_ts` stamp is written (at most once every
  15 minutes), `expires_ts` is also set to 180 days from then. A device in use
  keeps its identity, and with it its report list; one unused for 180 days
  expires.

**When a client mints.** A client built to r7 mints only inside something the
person asked for: when the person has approved a report and the machine has
no usable token, when a stored token is refused while that approved report is
being sent (next paragraph), or when the person asks for a token outright. It
sends the keyless mint with no `Authorization` header and no body, never
sends the installation pseudonym there (r6 item 2 still applies), stores the
token as §8 says, and then sends. Nothing is requested at installation, in the
background, or before approval, and `prepare_feedback` stays pure (§1.2).
Listing or deleting never mints: with no token it makes no request at all.

**When a token is refused.** A client does not judge a token by its local
`expires_ts`; the control plane is the authority. When the sending of an
approved report with a token that came from the token file is refused with
`INVALID_TOKEN` (401) or `NOT_ENTITLED` (403), whichever kind the token is,
the client mints a device token once, stores it, and sends the same report
once more, keeping its `Idempotency-Key`. It never tells the person why the
old token was refused. The replacement and the one retry apply to a report
being sent, never to a list or a delete: a list or a delete refused that way
makes no token request and no retry, and the client says that the service no
longer recognizes this machine, that reports sent from it earlier can no
longer be listed or deleted from here, and that the next report the person
approves is sent as usual.
A request refused at authentication stores nothing, so the retry cannot meet
the cross-reporter refusal of r4 item 5, with one exception: an earlier
attempt under the old token was stored but its answer was lost. If the retry
meets that 400, the client says the report was most likely received and keeps
the draft. A token from `S0MA_FEEDBACK_TOKEN` is never replaced: its refusal
is reported as it arrived. `FEEDBACK_PAUSED` is never a reason to mint (§2.1).

### 2.3 Identity at rest (FD-9)

Identity at rest (FD-9): the CP holds a Wrangler secret
`FEEDBACK_REPORTER_SECRET` (local dev: `.dev.vars`); `reporter_id` = first
16 hex chars of HMAC-SHA256(secret, account_id). Feedback content rows carry
`reporter_id` always and `account_id` only when `contact_ok=1`; the tokens
table keeps its account linkage (it IS the auth layer — FD-9 unlinks
content, not authentication).

Binding implementation notes:

- The HMAC key is the secret's raw UTF-8 bytes; the message is the decimal
  ASCII rendering of `account_id` with no padding, prefix, or separator
  (e.g. account `41` → message bytes `b"41"`).
- `reporter_id` is the first 16 characters of the lowercase hex digest
  (64 bits of the 256-bit MAC).
- Bare account numbers and unkeyed hashes of account numbers are **rejected**:
  small integers enumerate trivially under an unkeyed digest.
- Ownership checks (`GET /api/feedback`, `DELETE /api/feedback/<id>`) recompute
  `reporter_id` from the authenticated token's account and compare; they never
  read `account_id` off a content row.
- Rotating `FEEDBACK_REPORTER_SECRET` resets reporter continuity: reports
  written before the rotation stop matching the same reporter afterwards. That
  is an accepted, documented consequence (ADR-004).

*(r7)* **A device's `reporter_id`.** The same secret and the same 16
characters, with the message chosen by the kind of token:

| Token | HMAC message (UTF-8 bytes) | Example |
|---|---|---|
| account | the decimal account id, no padding, prefix or separator (unchanged) | account `41` is `b"41"` |
| device | `device:` followed by the device identifier | `b"device:dv_0f1e2d3c4b5a69788796a5b4c3d2e1f0"` |

An account's message is digits only, and a device's always begins with
`device:`, so the two can never be the same bytes, and an account's
`reporter_id` and a device's can be equal only by 64-bit chance. Nothing new is
configured. Ownership checks recompute `reporter_id` from the authenticated
token's account or device, as before, and still never read an identity off a
content row. Content rows never carry the device identifier; they gain
`reporter_kind` (`account` or `device`, §6.2), which tells the team a report
came from a device and lets §2.4's report cap count exactly. `contact_ok: true`
sent with a device token (possible only from a released client reading the
same token file) is stored as `0` with `account_id` NULL, not refused: there is
no account to link. Rotating the secret resets continuity for devices exactly
as for accounts. The tokens table now links each token to its account or its
device, and is still the auth layer.

### 2.4 Keyless limits and the pause switch *(r7)*

Every limit above stands. Added, for keyless mints and device tokens only:

| Limit | Value | Window | Counted |
|---|---:|---|---|
| Keyless mints per IP address | 10, approximate | 24 h, fixed, aligned to the UTC day | by the shared rate limiter, the address hashed as it already is |
| Keyless mints, everyone together | 500 | 24 h, rolling | exactly, from the tokens table (`FEEDBACK_KEYLESS_DAILY_MINTS`) |
| Reports sent with device tokens, everyone together | 300 | 24 h, rolling | exactly, from the reports table, checked after validation and the sensitive screen, just before the insert (`FEEDBACK_KEYLESS_DAILY_REPORTS`) |

The two global numbers are owner settings that move without a code change. A
cap that is reached answers `RATE_LIMITED` 429 with a true `Retry-After`; for
the per-address cap that is the rest of the current UTC day, because the
shared limiter counts in fixed windows, while the two caps for everyone
together count the last 24 hours exactly and so roll. The per-address cap is
approximate: the shared limiter counts in memory first and writes to the
database in batches, so across restarts and instances somewhat more than 10
mints from one address can pass. The two caps for everyone together are exact
counts, and they are the bound that holds. The report cap is
checked after validation so that a flood of invalid bodies cannot spend the
day's allowance for real reports.

**The pause switch.** `FEEDBACK_KEYLESS_PAUSED`, an owner setting, off
(`"false"`) by default. While it is `"true"`, a keyless mint and a
`POST /api/feedback` with a device token answer `FEEDBACK_PAUSED` 503 (§2.1).
Listing and deleting with a device token keep working: pausing intake never
stops anyone withdrawing a report. Account tokens are untouched. Turning it on
loses nothing: drafts stay on people's machines and can be sent once it is
off.

**Order at the mint.** The per-IP burst guard (the existing 30 per 60 seconds),
then the pause switch, then the per-IP daily cap, then the global daily cap,
then the mint.

---

## 3. Envelope, canonical serialization, and receipt (plan §5.3)

### 3.1 Envelope `s0ma-feedback@1`

Envelope `s0ma-feedback@1` — the notes §8 shape plus `details`:
required `schema`, `category`, `impact`, `summary` (≤ 400 chars);
optional `expected` (≤ 2000), `actual` (≤ 2000), `details` (≤ 8000),
`reproduction` (≤ 10 steps × 500 chars), `context` (≤ 4 KB JSON: the §5.5
allow-list only), `privacy` `{profile:"metadata_only", includes_source:false,
includes_transcript:false, redacted:{<type>:<count>...}}`. Total serialized
body ≤ 32 KB. **Canonical serialization for hashing:** UTF-8 JSON,
`sort_keys=True`, separators `(",", ":")`; hash = `"sha256:" + hex`. The
envelope carries **no** account identity, email, license key, or trusted
approval flag (server-side facts only). Client `User-Agent`:
`s0ma-feedback/<version>`.

| Field | Required | Type | Cap |
|---|:--:|---|---|
| `schema` | yes | string | exactly `s0ma-feedback@1` |
| `category` | yes | string | one of §8 `category` |
| `impact` | yes | string | one of §8 `impact` |
| `summary` | yes | string | ≤ 400 chars |
| `expected` | no | string | ≤ 2000 chars |
| `actual` | no | string | ≤ 2000 chars |
| `details` | no | string | ≤ 8000 chars |
| `reproduction` | no | string[] | ≤ 10 entries, each ≤ 500 chars |
| `context` | no | object | ≤ 4 KB serialized; keys ⊆ §5 allow-list |
| `privacy` | no | object | `{profile, includes_source, includes_transcript, redacted}` |

Character caps count Unicode code points. The 32 KB body cap is measured on the
UTF-8 bytes of the transmitted body and is checked **before** JSON parsing on
the server. An unknown top-level key is `SCHEMA_INVALID`, not an ignored field.

### 3.2 Canonical serialization and hashing — binding implementation notes

The frozen sentence in §3.1 is the rule. These notes pin the details that make
a Python and a TypeScript implementation byte-identical; they add precision and
change nothing:

1. Keys are sorted at **every** object depth, ascending by Unicode code point.
   Every key in this contract is ASCII, so a JavaScript `Array.prototype.sort()`
   (UTF-16 code-unit order) and Python's `sort_keys=True` (code-point order)
   agree; a non-ASCII key is `SCHEMA_INVALID` and can never arise.
2. Separators are exactly `,` and `:` — no whitespace anywhere, no trailing
   newline.
3. Non-ASCII characters are emitted **literally as UTF-8**, never as `\uXXXX`
   escapes. In Python that means `ensure_ascii=False`; JavaScript's
   `JSON.stringify` already does this. Getting this wrong is the single most
   likely cause of a cross-language hash mismatch — §3.3 gives the fingerprint.
4. Array order is authored order and is never sorted.
5. `payload_sha256` is `"sha256:"` + the lowercase hex SHA-256 of those UTF-8
   bytes.
6. The hash covers the envelope alone. Transport headers (`Idempotency-Key`,
   `Authorization`), the `approval_method` request field, and every
   server-derived fact are outside it.

Reference implementations (both MUST reproduce §3.3):

```python
import hashlib, json

def canonical_bytes(envelope: dict) -> bytes:
    return json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")

def payload_sha256(envelope: dict) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(envelope)).hexdigest()
```

```ts
function canonicalize(v: unknown): unknown {
  if (v === null || typeof v !== "object") return v;
  if (Array.isArray(v)) return v.map(canonicalize);
  const out: Record<string, unknown> = {};
  for (const k of Object.keys(v as object).sort()) {
    out[k] = canonicalize((v as Record<string, unknown>)[k]);
  }
  return out;
}

export function canonicalJson(v: unknown): string {
  return JSON.stringify(canonicalize(v));
}

export async function payloadSha256(v: unknown): Promise<string> {
  const bytes = new TextEncoder().encode(canonicalJson(v));
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  const hex = [...new Uint8Array(digest)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  return "sha256:" + hex;
}
```

### 3.3 Cross-language test vector (normative)

Both the `s0ma-dsl` implementation (FB-M4) and the control-plane implementation
(FB-M2) MUST reproduce this vector exactly. It carries an em dash (U+2014) so
that a wrong `ensure_ascii` setting fails the test rather than passing silently.

Input envelope (authored key order deliberately unsorted):

```json
{
  "schema": "s0ma-feedback@1",
  "category": "friction",
  "impact": "minor",
  "summary": "check named the rule but not the declaration to edit.",
  "expected": "A declaration-level remediation — name the field to edit.",
  "context": {
    "s0ma_version": "0.19.0",
    "os": "macos",
    "python": "3.13",
    "cohort": "beta"
  },
  "privacy": {
    "profile": "metadata_only",
    "includes_source": false,
    "includes_transcript": false,
    "redacted": {"paths": 1}
  }
}
```

Canonical serialization (one line, no trailing newline):

```text
{"category":"friction","context":{"cohort":"beta","os":"macos","python":"3.13","s0ma_version":"0.19.0"},"expected":"A declaration-level remediation — name the field to edit.","impact":"minor","privacy":{"includes_source":false,"includes_transcript":false,"profile":"metadata_only","redacted":{"paths":1}},"schema":"s0ma-feedback@1","summary":"check named the rule but not the declaration to edit."}
```

| Property | Value |
|---|---|
| Canonical byte length (UTF-8) | `400` |
| Em dash byte sequence | `e2 80 94` (present literally; never `—`) |
| `payload_sha256` | `sha256:70265543186546875ad5b349b0ef581023add017b13c161fbac4d43597169d46` |

Negative control — the same envelope serialized with ASCII escaping
(`ensure_ascii=True`, the Python default) produces
`sha256:72e528051e50ba44a03d3609982215b808ce4371688b0096c1611500dec4d287`.
An implementation reporting that digest has bug (3) above, not a content
difference.

### 3.4 Receipt `s0ma-feedback-receipt@1`

Receipt `s0ma-feedback-receipt@1`:
`{schema, ok:true, feedback_id:"fb_<opaque>", received_ts:<epoch-ms>,
payload_sha256:"sha256:<hex>", status:"received"}` (+ `replayed:true` on
idempotent replay). Hash continuity invariant: approved = transmitted =
stored = receipt (notes trust rule 4).

```json
{
  "schema": "s0ma-feedback-receipt@1",
  "ok": true,
  "feedback_id": "fb_9f3c1e0a7b5d2648c1a0f4e7b9d3a250",
  "received_ts": 1787850000000,
  "payload_sha256": "sha256:70265543186546875ad5b349b0ef581023add017b13c161fbac4d43597169d46",
  "status": "received"
}
```

A client MUST NOT tell the user that feedback was received without a receipt
carrying a matching `payload_sha256` (notes §3.5).

---

## 4. Vocabulary (plan §5.4, FD-8)

- `category`: `bug` · `friction` · `idea` · `documentation` ·
  `diagnostic_quality` · `agent_behavior` · `performance` ·
  `privacy_or_trust` · `other`
- `impact`: `blocked` · `degraded` · `minor` · `idea`
- `status`: `received` · `triaged` · `needs_information` · `planned` ·
  `resolved` · `closed` · `duplicate` · `deleted`
- `channel`: `mcp` · `cli` (`web` reserved)

These lists are closed. Adding or renaming a member is a contract re-freeze
(§13) plus a D1 `CHECK`-constraint migration, never an incidental change.

---

## 5. Context allow-list (plan §5.5) — nothing else enters `context`

`s0ma_version` + per-distribution versions (absent → null) ·
client `{name, version}` when the host exposes them (MCP `clientInfo`;
CLI: null) · MCP protocol version (mcp channel only) · `python` (major.minor)
· `os` family (`macos`/`linux`/`windows`) · `architecture` ·
`surface` `{kind, name}` · `diagnostic_codes[]` · outcome (`success`/
`failure`) · duration **bucket** · cohort (`beta`) · `pseudonym` (the random
installation id — never a hardware fingerprint; stored at
`~/.s0ma/installation_id`, rotatable by deleting the file).

The allow-list is enforced twice: the client builds `context` from this list
only (it never copies a caller-supplied map through), and the server rejects an
envelope whose `context` keys are not a subset of it (`SCHEMA_INVALID`).
Excluded by construction, and never addable without a PRD amendment: source
code, file contents, prompts, conversation transcripts, raw stdout/stderr,
stack traces, git remotes, repository or organization names, account email,
license keys, and hardware identifiers.

---

## 6. D1 schema (plan §5.6) — `kts-website-3/migrations/0005_feedback.sql`

```sql
CREATE TABLE feedback_submissions (
  id                   TEXT PRIMARY KEY,            -- "fb_" + hex(16 random bytes)
  schema_version       TEXT NOT NULL,               -- "s0ma-feedback@1"
  reporter_id          TEXT NOT NULL,               -- FD-9: 16-hex keyed HMAC of account_id; never the raw id
  account_id           INTEGER REFERENCES accounts(id),  -- NULL unless contact_ok=1 (FD-9)
  created_ts           INTEGER NOT NULL,            -- client-declared, bounded ±48h of received_ts
  received_ts          INTEGER NOT NULL,            -- server epoch-ms
  channel              TEXT NOT NULL CHECK (channel IN ('mcp','cli','web')),
  category             TEXT NOT NULL CHECK (category IN ('bug','friction','idea','documentation','diagnostic_quality','agent_behavior','performance','privacy_or_trust','other')),
  impact               TEXT NOT NULL CHECK (impact IN ('blocked','degraded','minor','idea')),
  summary              TEXT NOT NULL,
  payload_json         TEXT,                        -- exact approved envelope; NULL after deletion (FD-1)
  payload_sha256       TEXT NOT NULL,
  consent_id           TEXT NOT NULL REFERENCES feedback_consents(id),
  idempotency_key      TEXT NOT NULL UNIQUE,
  contact_ok           INTEGER NOT NULL DEFAULT 0,
  status               TEXT NOT NULL DEFAULT 'received',
  retention_expires_ts INTEGER,
  deleted_ts           INTEGER
);
CREATE INDEX idx_feedback_status   ON feedback_submissions(status, received_ts);
CREATE INDEX idx_feedback_reporter ON feedback_submissions(reporter_id, received_ts);
CREATE INDEX idx_feedback_category ON feedback_submissions(category, received_ts);

CREATE TABLE feedback_consents (
  id              TEXT PRIMARY KEY,                 -- "fc_" + hex(16 random bytes)
  reporter_id     TEXT NOT NULL,                    -- FD-9: no account linkage on consent rows
  policy_version  TEXT NOT NULL,                    -- privacy/consent copy version, e.g. "beta-1"
  mode            TEXT NOT NULL CHECK (mode IN ('per_submission','standing')),
  scopes_json     TEXT,                             -- NULL for per_submission (MVP)
  approval_method TEXT NOT NULL CHECK (approval_method IN ('mcp_elicitation','cli_tty')),
  granted_ts      INTEGER NOT NULL,
  expires_ts      INTEGER,
  revoked_ts      INTEGER,
  install_pseudonym TEXT
);

CREATE TABLE feedback_events (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ts            INTEGER NOT NULL,
  feedback_id   TEXT NOT NULL,
  event         TEXT NOT NULL,                      -- received|triaged|status_changed|note|duplicate|contact_requested|deletion_requested|deleted
  detail        TEXT                                -- operator notes ride here; the envelope is never mutated
);
CREATE INDEX idx_feedback_events ON feedback_events(feedback_id, ts);

CREATE TABLE feedback_tokens (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id   INTEGER NOT NULL REFERENCES accounts(id),
  token_hash   TEXT NOT NULL UNIQUE,
  token_prefix TEXT NOT NULL,                       -- first 12 chars, display-safe
  scopes       TEXT NOT NULL,                       -- CSV: "feedback:write,feedback:delete-own"
  created_ts   INTEGER NOT NULL,
  expires_ts   INTEGER NOT NULL,
  revoked_ts   INTEGER,
  last_used_ts INTEGER,
  install_pseudonym TEXT
);
CREATE INDEX idx_feedback_tokens_account ON feedback_tokens(account_id);
```

`feedback_attachments` is deliberately **not** created (FD-11).

### 6.1 Retention and deletion semantics (FD-1)

- Submissions are retained 24 months, then purged; `retention_expires_ts` is
  written at insert and is the enforced boundary.
- Local drafts expire after 30 days (§8).
- Deletion — self-serve or operator — sets `payload_json = NULL`,
  `status = 'deleted'`, and `deleted_ts`, and appends a `deleted` event. The
  minimal audit skeleton retained is the row's `id`, its timestamps, and
  `payload_sha256`. The envelope is never mutated in place; deletion is the only
  operation that removes it.
- `feedback_consents` carries standing-consent columns (`mode`, `scopes_json`,
  `expires_ts`, `revoked_ts`) so FD-10 lands post-MVP without migration churn.
  MVP writes only `mode='per_submission'`.

### 6.2 Devices *(r7)*, quoted from `kts-website-3/migrations/0009_feedback_devices.sql`

SQLite cannot make `feedback_tokens.account_id` nullable in place, so the
migration rebuilds the table by copy and rename. Ids, hashes, expiry and
revocation are copied as they are, so every live token keeps working. Exactly
one of `account_id` and `device_id` is set on every row. There is no devices
table. On content rows, `reporter_id` is now the keyed HMAC of an account or a
device (§2.3), never the raw id of either.

```sql
CREATE TABLE feedback_tokens_new (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id   INTEGER REFERENCES accounts(id),   -- set for an account token
  device_id    TEXT,                              -- set for a device token: "dv_" + 32 hex
  token_hash   TEXT NOT NULL UNIQUE,
  token_prefix TEXT NOT NULL,
  scopes       TEXT NOT NULL,
  created_ts   INTEGER NOT NULL,
  expires_ts   INTEGER NOT NULL,
  revoked_ts   INTEGER,
  last_used_ts INTEGER,
  install_pseudonym TEXT,
  CHECK ((account_id IS NULL) <> (device_id IS NULL))   -- exactly one owner
);
INSERT INTO feedback_tokens_new
  (id, account_id, device_id, token_hash, token_prefix, scopes,
   created_ts, expires_ts, revoked_ts, last_used_ts, install_pseudonym)
SELECT id, account_id, NULL, token_hash, token_prefix, scopes,
       created_ts, expires_ts, revoked_ts, last_used_ts, install_pseudonym
  FROM feedback_tokens;
DROP TABLE feedback_tokens;
ALTER TABLE feedback_tokens_new RENAME TO feedback_tokens;
CREATE INDEX idx_feedback_tokens_account ON feedback_tokens(account_id);
CREATE INDEX idx_feedback_tokens_device  ON feedback_tokens(device_id);
CREATE INDEX idx_feedback_tokens_device_created
  ON feedback_tokens(created_ts) WHERE device_id IS NOT NULL;

-- Which kind of principal sent a report: tells the team a report came from a
-- keyless device, and lets the global daily cap count exactly.
ALTER TABLE feedback_submissions
  ADD COLUMN reporter_kind TEXT NOT NULL DEFAULT 'account'
  CHECK (reporter_kind IN ('account','device'));
CREATE INDEX idx_feedback_device_received
  ON feedback_submissions(received_ts) WHERE reporter_kind = 'device';
```

`install_pseudonym` is carried over as it was, and is never written for a
device.

---

## 7. Redaction profile v1 (plan §5.7) — deterministic, ordered, idempotent

Applied by `s0ma_dsl.feedback.redact` to every free-text field
(`summary`/`expected`/`actual`/`details`/`reproduction[*]`), in this order,
with stable per-type numbering (`<PATH_1>`, `<PATH_2>`, …) and a counts map
for the `privacy.redacted` report; re-running on redacted output is a no-op:

1. s0ma keys/tokens: `s0ma_test_[A-Za-z0-9_-]+`, `s0ma_fb_[A-Za-z0-9_-]+`
   → `<SECRET_REDACTED>`
2. Known secret formats: `AKIA[0-9A-Z]{16}`, `ghp_[A-Za-z0-9]{36,}`,
   `github_pat_\w+`, `sk-[A-Za-z0-9_-]{20,}`, `xox[baprs]-[A-Za-z0-9-]+`,
   `Bearer\s+\S{16,}`, PEM blocks (`-----BEGIN … KEY-----`),
   `eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}` (JWT) → `<SECRET_REDACTED>`
3. Env-var secret assignments *(re-frozen r5 — the keyword prefix is
   optional, so a variable named exactly the keyword is caught)*:
   `\b(?:[A-Z][A-Z0-9_]*)?(KEY|TOKEN|SECRET|PASSWORD|
   CREDENTIAL)[A-Z0-9_]*\s*=\s*\S+` → name kept, value `<SECRET_REDACTED>`
4. Emails → `<EMAIL_n>`
5. URLs and git remotes (http/https/ssh/git@) → `<URL_n>`
6. Absolute paths, POSIX and Windows (`/Users/...`, `/home/...`, `/private/...`,
   `[A-Za-z]:\\...`, `\\\\server\...`) → `<PATH_n>`; a path whose final
   segment is load-bearing may keep the basename as `<PATH_n:basename>`
7. Home-dir username leakage outside paths (the literal current username as a
   standalone token) → `<USER>`
8. Hardware/host identifiers: UUIDs, MAC addresses, hostnames matching the
   local hostname → `<HOST_ID_n>`
9. High-entropy strings: length ≥ 20, Shannon entropy ≥ 4.5 bits/char, not
   already a placeholder → `<SECRET_REDACTED>`
10. Stack-trace shapes (`File "...", line N` / `at ... (...:N:N)`) → the
    frame is collapsed to `<TRACE_FRAME>` (raw traces are excluded-by-default
    content, not context)

The adversarial corpus (FB-M5) is the executable definition; rules are
versioned as `redaction_profile: "v1"` inside ADR-004 and the contract doc.

### 7.1 Notes for implementers

- Rule 3's pattern is line-wrapped above for page width only. The wrap is **not**
  part of the pattern; the pattern (as re-frozen by r5) is:
  `\b(?:[A-Z][A-Z0-9_]*)?(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)[A-Z0-9_]*\s*=\s*\S+`
- Numbering is per type and per redaction pass, assigned in first-appearance
  order across the envelope's fields in the §3.1 field order, with
  `reproduction[*]` walked in index order. The same value appearing twice keeps
  the same placeholder number.
- Idempotency is a property test, not a comment: re-running `redact` over its
  own output must be a fixed point, and no rule's regex may match anywhere in
  any output.
- Rule 9's false-positive bound is documented with the implementation:
  identifiers of ≤ 19 characters are never touched by the entropy rule.
- The module declares `REDACTION_PROFILE = "v1"`. Changing, adding, reordering,
  or removing a rule requires a re-freeze under §13 — the profile string is the
  version handle.
- The server runs a **detection-only** port of rules 1–5 and rejects with
  `SENSITIVE_CONTENT` naming the matched type. It never rewrites an approved
  envelope (§1.6, notes §7.4): rewriting would break hash continuity.

---

## 8. Local state layout (plan §5.8) — client machines

`~/.s0ma/` (0700, created on demand; Windows `%USERPROFILE%\.s0ma`,
permissions best-effort and documented):
`feedback-token` (0600 JSON: `{token, token_prefix, expires_ts, cp_host}`) ·
`installation_id` (0600, random 16-byte hex pseudonym) ·
`feedback-drafts/fbd_<8-hex>.json` (0600; envelope + idempotency key +
created ts; 30-day expiry purged on any drafts-listing access) ·
`feedback-receipts.jsonl` (0600; append-only log of successful submissions
from this machine — `{feedback_id, ts, category, summary60, payload_sha256}`
— the offline source for `s0ma feedback list`, labeled "recorded on this
machine"). Never inside a project tree; never committed; not governed by
INV-5 (§5.1.4).

`S0MA_FEEDBACK_TOKEN` overrides the token file (FD-3). An OS keychain is
deferred. This directory is user-scoped runtime state, deliberately outside
every project tree — it is the only write the NFR-6 narrow feedback exception
permits.

*(r7)* `feedback-token` keeps its four keys. A client writes it after a keyless
mint exactly as it did after an exchange. It does not refuse to use a stored
token because the file's `expires_ts` has passed: a device token's expiry
slides on the control plane, so the local value goes stale, and the control
plane is the authority (§2.2). A token from `S0MA_FEEDBACK_TOKEN` is never
replaced; a refusal of it is reported as it arrived.

---

## 9. CLI surface — NOT frozen here

The `s0ma feedback …` command family is specified in
`plans/s0ma-release-pipeline-feedback-1.md` §5.9 and implemented by FB-M7. It
is a consumer of this contract, not part of it; its user-facing copy is bound by
§12.

## 10. MCP surface — NOT frozen here

`prepare_feedback`, `submit_feedback`, and the `feedback` prompt are specified
in `plans/s0ma-release-pipeline-feedback-1.md` §5.10 and implemented by
FB-M8/FB-M9. Their count budget is governed by the FD-5 revision in
[`0.14.0-schema-and-surface-budget.md`](0.14.0-schema-and-surface-budget.md)
§10. Their user-facing copy is bound by §12.

## 11. Claude Code skill — NOT frozen here

The `/s0ma-feedback` skill is specified in
`plans/s0ma-release-pipeline-feedback-1.md` §5.11 (FD-7) and implemented by
FB-M9/FB-M10. It is a thin alias route into the same mechanics: no new
transport and no new consent path.

---

## 12. User-facing voice and recognition rules (plan §5.12; owner adjustments A-1..A-3, 2026-08-27)

- **A-2 — Voice.** Every user-facing string — CLI output, elicitation
  labels, agent-relayed copy, prompt copy, docs — is written for
  intelligent non-programmers. The word "payload" never appears in
  user-facing text: say **"feedback data"** or **"feedback report"**.
  (Technical identifiers — schema field names like `payload_sha256`, code,
  logs, this plan — are exempt.) The canonical confirmation line is
  `Send exactly this feedback data? [y/N]`.
- **A-1 — Recognition disambiguation.** When a user expresses feedback
  intent WITHOUT naming s0ma or kn0wthyself ("I have some feedback", "send
  feedback about this"), the agent must first confirm the feedback is about
  s0ma before starting the journey — users may have other tools that also
  collect feedback. Mentions that name s0ma/kn0wthyself, the
  `/s0ma-feedback` skill, and the MCP prompt are unambiguous and need no
  confirmation. This rule lives in the recognition instruction (FB-M9.T2),
  the `feedback` prompt copy, and the scaffolded AGENTS.md rule.
- **A-3 — Multi-report management.** Users may accumulate many reports, so
  the report functions handle plurality explicitly: `s0ma feedback list`
  (server-backed own-report listing; offline falls back to the local
  receipts log), bare `delete` deletes nothing, `delete <receipt-id>`
  deletes exactly one, and `delete --all` is the only bulk path — preview
  list + explicit `Delete all N feedback reports? [y/N]` confirmation, then
  per-id deletion. Receipts are appended to `feedback-receipts.jsonl` so
  ids remain findable after the conversation scrolls away.

Two further product rules bind every surface that renders copy:

- **Contact permission (FD-2).** `contact_ok` defaults to `false` and is asked
  during approval with exactly:
  `May kn0wthyself contact you about this report? [y/N]`
  *(r7)* Retired from clients built to r7. They never ask this question, on
  any machine, and always send `contact_ok: false`: the question offered to
  link a report to the email behind an account, a device has none, and a
  client that asked it only on account tokens would be acting on how its
  token was minted. Released clients keep their question, and the control
  plane keeps honoring their answer on account tokens (§2.3 says what happens
  on a device token). The `s0ma-feedback-submission@1` wrapper keeps its
  optional `contact_ok` key unchanged.
- **Pseudonymous, never anonymous (FR-FB-11).** Product language says
  *pseudonymous*, *locally redacted*, or *content-minimized*. No surface claims
  anonymity, and no `--anonymous` flag exists (§1.3).

*(r7)* A third rule binds the same surfaces:

- **No key, account or entitlement in feedback copy.** Feedback copy on every
  surface never says license, key, account or entitlement. A machine that
  cannot send is told so in plain words, with the public issue tracker as the
  other way to reach the team.

---

## 13. Change control

- This contract is versioned by its filename and its `s0ma-feedback@1` /
  `s0ma-feedback-receipt@1` schema tags. A wire-format change bumps the schema
  tag and re-freezes this document; the old tag stays readable for as long as
  stored rows carry it.
- A change to §4 vocabulary, §5 allow-list, §6 DDL, §7 redaction rules, or the
  §3.3 test vector requires owner review, an ADR-004 amendment where the
  rationale moves, and a new revision row below.
- The redaction profile's version handle is `REDACTION_PROFILE = "v1"`. Rule
  edits change it.
- Nothing in the deferred set may be built without a new owner decision:
  standing automatic consent, background submission, source/transcript/log
  inclusion, R2 attachments, Queues, issue-tracker automation, public boards,
  remote telemetry, AI-only redaction, clustering, contact automation
  (notes §13.2).

| Revision | Date | Change |
|---|---|---|
| feedback-v1 | 2026-08-27 | Initial freeze. Copies `plans/s0ma-release-pipeline-feedback-1.md` §5.1–§5.8 and §5.12 verbatim; adds the §3.2 cross-language serialization notes, the §3.3 normative test vector, the §2.1/§2.3/§6.1/§7.1 implementer tables and notes, and §9–§11 not-frozen-here markers. Owner-ratified with FD-1..FD-13 and PRD v1.9. |
| feedback-v1 r7 | 2026-12-10 | Keyless feedback, stage 1, re-frozen in place on the owner's instruction of 2026-12-10 ("let the service issues a feedback token with no key and no account"), with PRD v1.25 and ADR-004 Amendment 1. **Changed:** (1) §2: a keyless mint, `POST /api/feedback/token` with no `Authorization` header, beside the keyed exchange, which is unchanged and served for released clients only; the content endpoints take a token of either kind. (2) §2.1: one new code, `FEEDBACK_PAUSED` 503; `NOT_ENTITLED` is never raised for a device token. (3) §2.2: a token belongs to an account or a device; a device is `dv_` + 32 hex with nothing else stored; a device token has no entitlement check and its expiry slides; when a client mints, and what it does when a token is refused (while sending an approved report: mint once, send once more, never say why; for a list or a delete: no mint and no retry; never replace `S0MA_FEEDBACK_TOKEN`). (4) §2.3: a device's `reporter_id` message is `device:` + the device id, which cannot be an account's message; `contact_ok: true` with a device token is stored as `0`. (5) New §2.4: three keyless limits and the pause switch `FEEDBACK_KEYLESS_PAUSED`, and the order of checks at the mint. (6) New §6.2: migration 0009, quoted. (7) §8: the token file is written after a keyless mint as after an exchange, and its `expires_ts` is not a reason to refuse a stored token. (8) §12: FD-2's contact question is retired from clients built to r7, which always send `contact_ok: false`, while released clients keep it and the server keeps honoring it; feedback copy names no license key, account or entitlement. **Unchanged:** the envelope `s0ma-feedback@1` and §3.1 to §3.3 (its fields, caps, canonical serialization, hash rule and test vector), hash continuity, the `s0ma-feedback-submission@1` wrapper of r3, the `s0ma-feedback-receipt@1` receipt of §3.4, the §4 vocabulary, the §5 context allow-list, redaction profile v1 (§7), every existing limit, and the token format and scopes. |
| feedback-v1 r6 | 2026-08-28 | Wave-4 gate clarifications (both sides verified in agreement; no wire change): (1) every `*_ts` in this contract is **epoch-milliseconds** — `expires_ts` included (CP emits `Date.now()+180d·ms`; the client reads ms). (2) Enrollment sends an empty body by default — the installation pseudonym is NOT sent at token exchange (sending it would let the CP join pseudonym→account, weakening exactly what FD-9 protects); the pseudonym travels only inside approved envelopes. (3) Client duty on receipt-hash mismatch: a 200 receipt whose `payload_sha256` differs from the approved envelope's is reported as a failure (`HASH_MISMATCH`), never as "received" (§3.4's MUST). (4) Client-side transport codes (`TIMEOUT`, `NETWORK_UNREACHABLE`, `INVALID_RESPONSE`, `SERVER_ERROR`, `HASH_MISMATCH`) are client-local and never originate from the server. |
| feedback-v1 r5 | 2026-08-28 | Wave-3 gate (defect re-freezes + admin rulings): (1) **§7 rule 3 is re-frozen** — the original pattern's leading `[A-Z]` consumed the keyword's first letter, so a variable named exactly the keyword (`PASSWORD=hunter2`, `TOKEN=abc`) was never caught. Rule 3 is now `\b(?:[A-Z][A-Z0-9_]*)?(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)[A-Z0-9_]*\s*=\s*\S+` (name kept, value → `<SECRET_REDACTED>`), binding on the dsl redactor AND the CP sensitive screen. (2) **FD-1 deletion also blanks the denormalized `summary` to `''`** on both delete paths (the DDL's NOT NULL survives; free text does not) — deletion now leaves id/timestamps/hash/status/events only. (3) The CP screen's placeholder neutralization must SUBSTITUTE (never delete) placeholders — deleting `<SECRET_REDACTED>` would let rule 3's `\S+` bind the next word and refuse correctly-redacted text — and must recognize the `<PATH_n:basename>` form. (4) Admin triage is `POST /admin/feedback` (Pages one-file-one-path routing); `functions/admin/feedback/update.ts` re-exports it so the §2 path also answers. (5) An admin identity reveal appends a `contact_requested` audit event. (6) Redaction numbering policy pinned as implemented: per-type first-appearance order, same value → same placeholder, pre-existing placeholders seed the counters; counts are occurrences by type. |
| feedback-v1 r4 | 2026-08-27 | Wave-2 gate close-out (FB-M2 rulings ratified): (1) `s0ma_version` STAYS in the context allow-list (r3's spelling list accidentally omitted it; §5 prose and the §3.3 vector carry it; it resolves to the s0ma-dsl lockstep version). (2) `contact_ok` is the only optional wrapper key (absent → `false`, FD-2); the other five are required. (3) `GET /api/feedback` responds `{ok, count, reports:[…]}` and omits `status='deleted'` rows — deletion is visible as absence; clients (FB-M6/M7) must match. (4) An idempotent replay reports the row's CURRENT status (a deleted report is never re-announced as "received"). (5) A cross-reporter `Idempotency-Key` is 400, never another reporter's receipt. (6) Correctly redacted text can never be refused: the server's sensitive screen neutralizes the §7 placeholders. (7) The 30/hr delete ceiling stands; a bulk `delete --all` beyond it must degrade gracefully (report progress + when to retry), never bypass. (8) Prod prerequisite: `FEEDBACK_REPORTER_SECRET` must be set (Wrangler secret) before the endpoints go live; a missing secret is a hard 500, never an unkeyed-digest fallback. |
| feedback-v1 r3 | 2026-08-27 | Wave-2 gate: the **submission wrapper** is pinned (FB-M4 found the gap: the envelope is a closed schema, yet the server needs per-request facts that are not feedback content). The `POST /api/feedback` body is `{"schema":"s0ma-feedback-submission@1","envelope":{…s0ma-feedback@1…},"channel":"mcp"\|"cli","created_ts":<epoch-ms client clock>,"approval_method":"mcp_elicitation"\|"cli_tty","contact_ok":<bool>}` — unknown wrapper keys are `SCHEMA_INVALID`; the envelope stays closed; the ≤ 32 KB cap applies to the whole body; **`payload_sha256` is computed over the canonical ENVELOPE only** (hash continuity binds exactly what the user approved — the feedback data — never the transport metadata). Also pinned, matching the dsl engine (FB-M4): context allow-list key spellings `s0ma_core`/`s0ma_dsl`/`s0ma_mcp`/`s0ma_studi0`/`client`/`surface`/`mcp_protocol_version`/`python`/`os`/`architecture`/`diagnostic_codes`/`outcome`/`duration_bucket`/`cohort`/`pseudonym`; `os` family adds `other`; `duration_bucket` values `<1s`/`1-5s`/`5-30s`/`30s-2m`/`>2m`. |
| feedback-v1 r2 | 2026-08-27 | Wave-1 gate clarifications (orchestrator, filling gaps the freeze left unpinned; no wire-format tag change): (1) `scopes` is a JSON **array** everywhere on the wire (exchange response and any future surface); the CSV form is the D1 at-rest encoding only. (2) Token validity additionally requires the token's **account to be entitled at request time** (`free_tester`/`active`) on every feedback endpoint — `NOT_ENTITLED` 403 otherwise — so account-level revocation stops existing feedback tokens immediately; license-key *rotation* deliberately does NOT revoke feedback tokens (they are account-scoped, not key-scoped). (3) The hourly/daily rate ceilings are enforced against rolling windows; the shared limiter gains an optional `windowMs` (FB-M2) rather than per-endpoint counters. |
