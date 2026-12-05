# 06 · Operations runbook

## Daily routine (about 10 minutes, one person)

1. **Morning (by 10:00 IST):** open the Status page. Triage any new `scraper-broken` issue: assign it, or fix it with `playbooks/fix-scraper.md`.
2. **Evening (after 19:00 IST):** run `make india-update` from a machine in India. It pulls, runs every manual source, re-runs any automatic source that is stale or has not succeeded for two days (`pipelines/run.py --catch-up`), recomputes all derived measures, and pushes the data straight to `main` (validation has already run; revisions over a series' threshold still open a `large-revision` issue). Nothing to merge. If a source fails, the rest still publish and the failure shows on the Status page.
3. **If a briefing PR is open:** review and merge it (see `07-editorial-policy.md`). Unmerged drafts expire after 24 h.

## Release days

For CPI, GDP, IIP, PLFS, the MPC decision and trade, follow `playbooks/release-day.md`. In short: confirm the series updated, eyeball the chart, spot-check against the press release, then review the release-note PR.

## When a scraper breaks

- The data on the site stays at the last good value and the series shows a stale badge. **Nothing is broken publicly**, just late.
- Typical causes: the agency changed the file layout, the URL pattern changed, a foreign-IP block, or the site is down.
- If the site is just down, wait one cycle. If the layout changed, follow `playbooks/fix-scraper.md`, using the archived raw file as a new fixture.

## Revisions

Revisions are normal (GDP, IIP, EPFO revise often). The pipeline stores every vintage. Revisions above a series' `revision_alert` open a `large-revision` issue. Confirm against the press release and close it. Don't "fix" revisions by hand. A stored value whose note says it is provisional, a live quote or a snapshot (`core/validate.is_provisional`: Yahoo's still-open New York bars, RBI home-page rates read during the day) is expected to change, so replacing it opens no issue; the next final value still does.

## A published value looks wrong

Sometimes a publisher's feed carries an obvious error, e.g. a value attached to the wrong period. Don't edit the CSV. Add an `exclude` entry to the series yaml: `{period, added, reason}`, with the evidence in `reason`. The value is then never published, and the series page shows it under "Values left out". If a run already stored it, the row stays in the CSV as a record, but every reader (the site, downloads, derived measures, bot commit messages, the latest period in meta and status) skips it (`store.load_series`; `stored=True` gives the full CSV). Removing the entry publishes a stored row again. Series only, not panels. Report it to the publisher if possible, and remove the entry once they fix the feed. Example: `plfs_ur_quarterly_urban`, April–June 2019.

**A wrong date in the future.** Validation rejects daily, weekly and fortnightly values dated after today (+1 day), so the series fails and an issue opens instead of the value being stored. If one was stored before that check existed, a plain `exclude` would also drop the real value when that day comes, so add the `vintage` it was stored on: `{period, vintage, added, reason}` hides only that row. When the real value for the period arrives it is stored as an ordinary revision, so the misdated row is kept in `data/revisions/`, and the entry lapses: it matches nothing and the series page stops listing it (remove it at leisure). `make check` fails if a vintage matches no stored or replaced row, so a typo can't hide nothing silently. Use a vintage entry only for a value dated in the future: for a wrong value at a real past period, a source that keeps sending it would store it again under a new vintage, so exclude the whole period. Example: `gsec_10y_yield`, 30 November 2026 (RBI's home page dated the 30 October yields "November 30" on 3 November).

## Base-year changes

When an agency rebases (as in 2026 for GDP, CPI and IIP):
1. Create new series ids for the new base and keep the old ones (mark them `discontinued: <date>`).
2. Build or refresh `<id>_linked` using the documented splice method.
3. Point pages at the new or linked ids, and add a note on the page.

## Manual queue etiquette

- Run it from India, on a normal residential or office connection.
- Don't run it more than twice a day (be polite to government servers).
- The shared HTTP helper waits at least one second between calls to the same host
  (`POLITE_DELAY` in `pipelines/core/http.py`). Transient failures retry with
  exponential backoff; there is no backoff sleep after the final failed attempt.
  A bot-challenge page (RBI's file server, see `03-data-sources.md`) is waited out for up to
  3 minutes per host per run, then the source fails with `BotChallenge`. If a
  `scraper-broken` issue shows that error, nothing in the parser is wrong: the next run usually
  gets through. Re-run the bot later instead of changing code.

## Monthly

- Check the Actions minutes used (Status page).
- Archive `data/raw/` from the month as a GitHub Release asset (`make archive-raw`).
- Refresh `registry/calendar/` from the official calendars (MoSPI ARC, OEA ICI/WPI ARC, RBI MPC schedule, Commerce SDDS calendar). Check the coming month's dates for public holidays (the build only shifts weekends) and confirm any `estimated: true` dates you can. Extend each file so it always covers at least the next three months. At the start of each financial year, add the new ARC files and MPC schedule.

## Scheduling

GitHub's own cron starts jobs hours late and sometimes skips them (measured Oct-Nov 2026: the
07:30 email ran at 13:45-15:30 IST, evening bots 3-6 hours late). Since 2026-11-02 a Cloudflare
Worker (`scheduler/`, deployed by `.github/workflows/scheduler.yml`) fires every 5 minutes and
starts whichever workflows are due at that IST time (table `SCHEDULE` in `scheduler/worker.js`),
through the GitHub API with a fine-grained token (`GITHUB_TOKEN` secret on the Worker:
this repo only, Actions read and write; set by the maintainer in the Cloudflare dashboard; it
expires, so renew it and paste the new one in the same place). The workflows keep their
`schedule:` lines as a backup; a duplicate run is harmless. To change a time, edit both.

See the schedule, the next run of each job and whether the token works:
https://indiamacrofinance-scheduler.bishmaykbarik.workers.dev/schedule. Past runs: GitHub → Actions
(runs started by the Worker show as "workflow_dispatch"; late backups as "schedule").

## Live status dashboard

https://indiamacrofinance-scheduler.bishmaykbarik.workers.dev (linked from the site's Status
page). A terminal-style board, served by the same Worker, that shows at a glance whether
everything is working: the pipeline (scheduler → bots → build + deploy → site) with running
workflows glowing and their current step, every source under its bot with its agency, series
count and freshness, an activity log of workflow runs and bot commits, the next dispatches,
the upcoming releases and open issues. Read-only: it starts nothing.

How it works (three files):
- `pipelines/build/status_map.py` writes `site/public/status-map.json` on every site build:
  bots → sources (from `registry/bots.yaml` and each source's series), agency, link and the
  health of their series (same rules as the Status page). Served at
  https://indiamacrofinance.pages.dev/status-map.json.
- `scheduler/worker.js` → `GET /api/status` asks GitHub for the last 40 runs, 30 commits, open
  issues and the steps of running jobs, adds the schedule and the status map, and caches the
  answer for 15 s in memory so every viewer shares one GitHub snapshot (about 4 calls per 15 s
  whatever the audience; the token allows 5,000 an hour). The map is re-read every 5 min.
- `scheduler/dashboard.html` is the page. It polls `/api/status` every 15 s, stops while its tab
  is hidden, and redraws; countdowns tick every second. Changes show within about 15-30 s.

Changing it: a new bot or source appears by itself (it reads `bots.yaml`). A new bot also needs
a box in `NODES`/`BOTS` at the top of the page's script. Test locally with
`cd scheduler && npx wrangler@4 dev --var SITE:http://localhost:8765` while serving `site/public`
on port 8765 (`python3 -m http.server 8765`); without a token it uses GitHub's anonymous limit
(60 calls an hour, enough for a few minutes of testing). `node scheduler/test.mjs` checks the
schedule maths and the status shaping. Deploys with the Worker (push to `scheduler/`).
Limits: Workers' free tier is 100,000 requests a day (one tab open all day uses about 5,800).

## Secrets

Kept in GitHub Actions secrets only: `LLM_API_KEY`, `NEWSLETTER_API_KEY`, `CLOUDFLARE_API_TOKEN`. Never in code, the registry, issues or chat logs.

## Newsletter

**What goes out (since 2026-11-02):** one email a day on the rupee: how it moved, which drivers account for the move (pipelines/build/rupee.py, the same analysis as the site's `/rupee/` page), what is left unexplained, and the background. Written automatically through the API (below). The manual routine still works for a day the maintainer wants to write it themselves.

**The daily routine (about five minutes):**
1. `make morning-pack`: pulls the latest data and writes `newsletter/packs/<date>.md` (the writing rules plus every fact as a token, e.g. `{{cpi_headline_inflation.latest}} = 5.54%`) and saves those exact facts to `newsletter/drafts/<date>.facts.json`.
2. Have an AI write the email from the pack. In Claude Code, type `/morning`: it does steps 1-4, shows you the preview, and pushes only after you say yes. Elsewhere, paste the pack into the chat and save the reply as `newsletter/drafts/<date>.md`.
3. `make morning-check`: the briefing checker rejects any number typed outside a token and any unknown token, and writes a preview (`newsletter/packs/<date>.preview.md`). Fix and repeat until it passes.
4. Commit and push the draft and its `.facts.json`. The `newsletter-send` workflow re-checks it, fills in the values from the saved facts (so the email matches what you checked, even if the data moved since), sends it through Buttondown, and archives it in `data/newsletter/morning/`. `data/newsletter/sent.json` stops a second send that day; only today's draft (India time) is sent.

No draft that day means no email. Optional subject: front matter `subject: "..."` at the top of the draft (tokens allowed).

**One-time setup (maintainer):**
1. Create a free Buttondown account (free for the first 100 subscribers; the plan assumes at most one email a day). Note your username.
2. Buttondown → Settings → API: copy the key into the GitHub repo secret `BUTTONDOWN_API_KEY` (repo Settings → Secrets and variables → Actions). Never paste it into chat, issues or files.
3. In `site.config.yaml`, set `newsletter.buttondown_username` and `newsletter.enabled: true`, then push. The signup box appears on the home and About pages; sign-ups confirm by email (double opt-in).
4. Subscribe yourself, confirm, and do the routine above once.

**API mode (in use since 2026-10-29):** with `newsletter.writer: "api"` and an `ANTHROPIC_API_KEY` secret, the 07:30 IST `newsletter-morning` workflow first fetches the latest rupee and market data (`pipelines.run yahoo_markets nsdl_fpi_daily`, not committed), then writes and sends the email by itself (`morning auto`: two retries on checker failure, then the fixed template in `registry/newsletter/morning.md`). The rupee email (2 Nov 2026 preview): about 9,500 input + 4,000-8,000 output tokens per attempt on `claude-opus-5-5` (`newsletter.llm_model`); each email's usage is logged in its archive file. The markets bot also runs at 07:00 IST Mon-Sat and hourly on weekdays, so the site's rupee page stays current.

**Send today's email now:** `make morning` (or `gh workflow run newsletter-morning.yml`, or Actions → newsletter-morning → Run workflow). It sends only if no email went out today (`data/newsletter/sent.json`). Preview without sending: `uv run python -m pipelines.newsletter.morning auto --preview /tmp/email.md`.

**Held sign-ups:** Buttondown's spam filter ("firewall", buttondown.com/settings/firewall, set to "Accept and mark as blocked") can hold a sign-up. The reader is told it is under review and that the maintainer will take care of it. Check Buttondown → Subscribers for anyone marked **Blocked** every few days and unblock real people; Buttondown then sends their confirmation email. `.github/workflows/newsletter-status.yml` lists subscribers (masked) with their status.

**The weekly digest** (`digest.py`, `newsletter.yml`) still exists but runs only by hand, as a Buttondown draft, because the morning email uses the free plan's one-email-a-day allowance.

## Twice a year: RBI's Monetary Policy Report (April and October)

Copy `registry/mpr/<previous>.yaml` to `registry/mpr/<yyyy-mm>.yaml` and enter the new report's
Table V.2 (assumptions), Table V.3 (RBI's baseline projections) and the risk scenarios in
section V.4, with page numbers. The Money page ("RBI's outlook") shows the newest file. Then
check the rebuilt inflation measures (`tests/sources/test_cpi_underlying.py`) and the
transmission table against the new report's Tables IV.1, IV.2 and II.7; a mismatch beyond
rounding means MoSPI revised indices or RBI changed a definition. If MoSPI revised indices,
re-run `scripts/estimate_cpi_item_weights.py`.

