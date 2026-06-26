# PortfolioPilot V27 — Implementation Brief

> `docs/REVIEW.md` V27 — a brand-new user signed in to a blank dashboard with a
> Generate button that 404s. V27 gives them a guided first run instead.

**Status:** Shipped (frontend tsc + eslint clean; new routes compile; backend
unchanged — 49 tests still green). Tag `v27` pending the live browser check. Code
on `main`.

**Headline:** a new user is routed to a 4-step **/onboarding** wizard —
**import holdings → pick risk → optional daily digest → generate first report** —
reusing the V26 import flow, the risk selector, the delivery API, and the existing
generate stream. No backend, schema, or graph change.

---

## What was built

```
frontend/src/
├── lib/portfolio.ts                     # NEW shared rowsToPayload + Row/TickerStatus (de-dups editor & importer)
├── components/RiskProfileSelector.tsx   # NEW extracted risk pills (shared by editor + onboarding)
├── components/HoldingsImporter.tsx      # NEW the V26 import flow extracted as one reusable component
├── components/OnboardingGate.tsx        # NEW dashboard gate: no-portfolio → /onboarding (+ shares the fetch)
├── components/TutorialCard.tsx          # NEW dismissible first-run greeting (localStorage)
├── app/onboarding/page.tsx              # NEW the 4-step wizard
├── app/portfolio/import/page.tsx        # CHANGED → thin wrapper around <HoldingsImporter>
├── app/portfolio/page.tsx               # CHANGED → uses shared rowsToPayload + <RiskProfileSelector>
├── app/page.tsx                         # CHANGED → <OnboardingGate>, first-report autostart, <TutorialCard>
└── components/PortfolioOverview.tsx     # CHANGED → "Set up your portfolio →" link; seeds from the gate
```

### How it works
- **Detection (no schema change).** "Has a portfolio" is derived from a real 404
  via `getPortfolioOrNull`. `OnboardingGate` wraps the dashboard: `null` → a new
  user → `window.location.replace("/onboarding")`; a portfolio → render; a *thrown*
  error (401/500/network) → render the dashboard as-is, so a transient blip never
  traps anyone. The wizard mirrors the inverse (portfolio exists → back to `/`), so
  a user is in exactly one state — **no redirect loop possible**.
- **Step 1 — Holdings.** The extracted `<HoldingsImporter>` (CSV / describe-in-words
  → editable preview → save). It stays the **sole writer** (same merge/replace +
  cost-basis-clearing + abort-on-throw logic as V26); for a new user the merge
  reads an empty current and writes a clean first portfolio. `onSaved` advances the
  wizard instead of navigating.
- **Step 2 — Risk.** `<RiskProfileSelector>`; on Continue we re-read the just-saved
  portfolio and re-upsert the *same* holdings with the chosen `risk_profile`
  (import defaults risk to "balanced", so this is what actually captures it) —
  abort-on-throw so holdings are never wiped.
- **Step 3 — Delivery (optional).** A trimmed daily-digest card (email / Telegram)
  gated by `email_set` / `telegram_connected`. **Skip never PUTs** (the backend
  rejects an enabled record with both channels off).
- **Step 4 — First report.** "Generate" sets a one-shot `sessionStorage` flag and
  navigates to `/`; the dashboard consumes it once (delete-before-call + ref +
  `phase==="idle"`, Strict-Mode-safe) and fires the existing `start(userId)`,
  reusing the live pipeline + report UI verbatim.
- **Reuse/DRY:** `rowsToPayload` and the risk pills are extracted to shared modules;
  `/portfolio` and `/portfolio/import` now consume them — ending a real duplication.
  The demo path never mounts the gate, so the guest is unaffected.

---

## Adversarial review → fixes (before commit)

A multi-agent review (4 lenses → verify each) found **0 critical / 0 high** — the
routing/loop logic and the importer extraction verified sound — plus 4 smaller
items, all fixed:
- **MED (a11y):** toggle-button groups (risk pills, import tabs, merge/replace) had
  selection only via color → added `aria-pressed` / `role="group"`.
- **LOW:** the delivery step showed silently-disabled checkboxes if the prefs fetch
  failed → now surfaces a "couldn't load — skip for now" note.
- **LOW:** the dashboard fetched the portfolio twice (gate + overview) → the gate
  now shares its result via context so the overview seeds without a second GET.
- **NIT:** a freshly-added blank importer row showed no hint → added one.

---

## Smoke test

You'll want a signed-in account that has **no portfolio yet** (the demo user has one,
so it won't trigger onboarding — see note below).

1. **Land on `/`** as a no-portfolio user → brief "Loading…", then you're sent to
   **/onboarding** (back button doesn't return to the blank dashboard).
2. **Step 1:** paste `AAPL,10,150` (CSV) *or* switch to "Describe in words" and type
   `10 Apple, 0.5 BTC`; preview, then save → advances to step 2.
3. **Step 2:** pick **Aggressive** → Continue.
4. **Step 3:** click **Skip for now** (no error), or pick a channel if you have one.
5. **Step 4:** **Generate my first report** → lands on the dashboard, the pipeline
   runs and the report streams in (no "No portfolio found" error).
6. **/portfolio** shows the imported holdings and risk = **Aggressive**.
7. Reload `/` → dashboard renders directly (no bounce); dismiss the tutorial card
   and confirm it stays gone next visit.
8. Visit **/onboarding** manually now → redirected straight back to `/`.
9. **/demo** still works and is never redirected to onboarding/login.

*Note:* if you don't have a fresh account handy, you can simulate the no-portfolio
state by deleting your holdings (the editor) — the gate then routes you to
onboarding on the next dashboard load.

---

## Patterns established
99. **Derive first-run state from data, not a flag.** "Needs onboarding" = "has no
    portfolio" (a real 404). No `onboarded` column to desync; deleting all holdings
    correctly re-onboards. Detection lives in one client gate; redirects use
    mutually-exclusive predicates so loops are structurally impossible.
100. **Extract to reuse, keep one writer.** The import flow is one component used by
    both the standalone route and onboarding; it stays the sole writer. Onboarding
    sets risk via a second cheap upsert rather than re-implementing the importer's
    save — reuse without forking correctness-critical logic.

*(Patterns #1–#98 from V1–V26 remain in force.)*

---

## V27 git history
```
feat(v27): onboarding — guided first run for new users (import → risk → delivery → first report)
docs(v27): add V27 implementation brief
(tag) v27 — pending live browser check
```
