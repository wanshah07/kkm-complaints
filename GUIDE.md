# KKM Cosmetic Complaint System — Operating Guide

Everything you do week to week, and everything you change without touching code.

| I want to… | Where | Section |
|---|---|---|
| Work through this week's findings | Dashboard | [1](#1-the-weekly-routine) |
| Add or remove a brand | Google Sheet, `Targets` tab | [2](#2-brands-and-handles) |
| Fix a handle that stopped working | Google Sheet, `Targets` tab | [2](#2-brands-and-handles) |
| Add a platform (TikTok, YouTube…) | Sheet + repo, needs me | [3](#3-adding-a-platform) |
| Fix "login wall" errors | Your PC, Option A | [4](#4-refreshing-the-login-session) |
| Change how far back it reviews | `scraper/config.yaml` | [5](#5-tuning-the-review) |
| Change which Claude model reviews | GitHub variable | [5](#5-tuning-the-review) |
| Skip a Friday, or change the time | `.github/workflows/scraper.yml` | [6](#6-the-schedule) |
| Run it right now | GitHub Actions | [7](#7-running-on-demand) |
| Work out why nothing was found | Run log + Targets panel | [8](#8-troubleshooting) |
| See the overall picture, export CSV / PDF / Word / Google Doc | Dashboard, Overview | [11](#11-overview-routes-and-exports) |
| Route a complaint to another regulator, set up its form | Dashboard, Routes | [11](#11-overview-routes-and-exports) |
| Use it on a phone or tablet (Samsung included) | Dashboard | [11](#11-overview-routes-and-exports) |

**The three places this system lives**

| Piece | Address |
|---|---|
| Dashboard | https://aduan.kkmhalalconsultant.com |
| Database (Google Sheet) | `Complaints`, `Targets` and `Lookups` tabs |
| Code and schedule | https://github.com/wanshah07/kkm-complaints |

---

## 1. The weekly routine

The sweep runs by itself: a brand sweep every night at 04:07 MYT (Sunday to Friday mornings) and the full run Friday 23:30 MYT (section 6). Open the dashboard in the morning.

1. **New** rows are this week's findings. Click one. It moves to **In-Progress** automatically, so you never lose your place.
2. Read the **Violation Reason**. It quotes each failing claim and cites the Annex I part and clause. This is the reviewer's work, not yours to redo, but it is a screen and not a verdict.
3. Check the **screenshot** in the drawer. Most violations here are on the artwork, not in the caption. Confirm the claim is really on screen.
4. **Verify the notification number.** Click *Semak QUEST3+*, search the product, copy the NOT number into **Nombor Notifikasi**. The scraper never guesses this.
5. Edit **Deskripsi Aduan** if you want to sharpen it. It is written in BM and ready to paste. Replace any `[SAHKAN: …]` marker before filing.
6. Tick **Saya telah semak semua maklumat…** and click **Isi borang KKM**. The form opens already filled (see *Filling the KKM form automatically* below). Attach the screenshot, read it through, and press **Submit** yourself. Until the form is set up, click **Copy Deskripsi**, then **Open KKM form**, and paste.
7. Back in the dashboard, click **Mark Complete**. Today's date is stamped into **Tarikh Melapor**.

### Filling the KKM form automatically

The **Isi borang KKM** button opens the KKM complaint form with every answer already in place, using Google's own pre-filled link. It **fills, it never submits**: pressing Submit to a regulator stays your click (section 10).

**It only opens when the complaint is ready.** The panel under the KKM fields lists the checks and the button stays grey until every ✗ is gone and you tick the confirmation:

| Check | Blocks the button? |
|---|---|
| The form template is set up | yes |
| Status is not Complete or Dismissed | yes |
| Post URL, Nama kosmetik, Nombor Notifikasi and Deskripsi Aduan are filled | yes |
| No `[SAHKAN: …]` or `[VERIFY …]` left in Deskripsi, Violation Reason or Remarks | yes |
| Nombor Notifikasi starts with "NOT" and a number | warning only |
| A screenshot is on the row | warning only: you attach it yourself |

**Which account submits.** The KKM form records the Google account it is opened under (*Record … as the email to be included with my response*). The setup reads that account off the form and writes it into the template, and **Hantar sebagai** shows it first as *(akaun templat)*. **Google ignores an e-mail address in the link** (29 Sep 2026: a fill carrying `authuser=<email>` opened under the browser's default account). What Forms honours is the account's *position* in the browser, `/forms/u/N/`, so run the setup bookmark on the form **after switching to the account that must submit**: it reads N from the address and stores it as `kkm_u=N`, and fills then open at `/forms/u/N/`. After *Switch account* the address often shows no `/u/N/` at all (seen 29 Sep 2026), so the bookmark cannot see N. Find it by test instead: open the form at `/forms/u/1/`, `/u/2/`, … and note which number shows the right account at the top, then add `&kkm_u=N` to the end of the TEMPLATE. N changes if you sign out and back in in a different order; if a fill opens under the wrong account, repeat the setup. The one arrangement that cannot drift is a Chrome profile signed in to that account alone, with the dashboard opened from that profile. **If the form asks *Continue current draft?*, do NOT press Continue.** Measured 29 Sep 2026: Continue reloads the form under the browser's DEFAULT account (info@), keeping the answers but changing who submits. The dialog means that account has an unfinished draft saved from an earlier open. Press *Use previous draft* (it stays on the right account), scroll to the bottom, click **Clear form**, close the tab, and press **Isi borang KKM** again. A fill that is submitted leaves no draft behind, so the dialog only comes back after a fill is opened and abandoned. **More than one submitting account.** Every account needs its own position number, because that number, not the e-mail, is what Google uses. Two ways to list them: (1) in **Hantar sebagai**, pick **+ Tambah / kemas kini e-mel…**, type the e-mail, then its number. This is saved in this browser only, and is the right place because the numbers belong to one browser. (2) Add `&kkm_acc=<email>:<N>,<email>:<N>` to the template, so the list appears in any browser. If both give a number, this browser's own entry wins. To find a number, click the profile picture at the top right of google.com: the accounts are listed from 0. An account must be signed in to the browser to have one. **An account with no number is refused**, with the reason in the checklist, because it would open under the default account and be sent by the wrong person. Each account keeps its own drafts, so the *Continue current draft?* rule below applies to each. You can also pick *Pilih akaun pada borang* to use the form's own **Switch account** link. Always glance at the account line at the top of the form before you press Submit. The address is kept only in the template, in Script Properties, never in the dashboard's code, because this repository is public.

**Choice questions.** KKM's options are bilingual, e.g. *Iklan Kosmetik / Cosmetic Advertisement*, while the sheet says *Iklan Kosmetik*. The template carries each choice question's options, and the dashboard ticks the option that starts with the row's value. Failing that, it takes the one option sharing the value's first word, because the live form spells its own option *Kualiti Kosmetiik* (sic). A value that matches no option is left unticked, which you will see on the form. It never picks the wrong box.

**A row marked Complete is blocked** because it has already been filed. If it was marked Complete by mistake, click **Mark In-Progress** first.

The tick is cleared every time you open another row, because a confirmation belongs to one complaint. Whatever is in the drawer when you click is **saved first** and that saved version is what goes into the form. All text goes into the form exactly as saved, including line breaks, `&`, `%`, `+`, accents and em dashes (each is checked by the test). The one exception: if Deskripsi is too long to fit in a link, the checklist warns you before you click, and the whole Deskripsi is copied to the clipboard for you to paste. The rest of the form is still filled.

**Two things it cannot do.** Google cannot pre-fill a **file upload** question, so the screenshot is always attached by hand. And nothing outside your own browser can read the form: it answers *401* to anyone not signed in to Google (checked from a GitHub runner on 26 Sep 2026), which is why the setup below runs in your browser.

**Setting it up (once, and again if KKM changes the form).**

1. Open `https://aduan.kkmhalalconsultant.com/kkm-form-helper.html` and drag **KKM: baca borang** to the bookmarks bar.
2. Sign in to Google and open the KKM form. If you want your own details filled in every time (name, phone, e-mail), type them into the form now. Type nothing about the complaint itself.
3. Click **KKM: baca borang**. A box lists every question, what it will be filled with, and a **TEMPLATE** line. The field matches are guesses from each question's wording, marked *TEKAAN*. Check them, or paste the whole box to Claude to check.
4. In the dashboard, **Shift+click Open KKM form**, paste the TEMPLATE line, and save. *Open KKM form* still opens the blank form; the template only feeds *Isi borang KKM*.

A template is the form's own pre-fill link with the row's values written as `{Column_Name}`, which is a sheet column name with `_` for each space: `{Nama_Kosmetik}`, `{Nombor_Notifikasi}`, `{Jenis_Aduan}`, `{Deskripsi_Aduan}`, `{Post_URL}`, `{Platform}`, `{Brand}`, `{Date}`, `{Violation_Type}`, `{Screenshot_Link}`, `{Today}` for today's date, and `{Akaun}` for the account chosen in *Hantar sebagai* (the live form asks for an e-mail address as a required question of its own). A column the sheet does not have comes out blank and the message names it. A multiple-choice answer only takes if the value matches one of the form's options word for word, which is why the helper prints each question's options.

**If KKM changes the form**, a re-created question gets a new id and would open blank. That is visible rather than wrong, and the fix is to repeat the setup. Only the dashboard at aduan.kkmhalalconsultant.com updates by itself; the copy served from Apps Script picks this up at its next redeploy.

### What the dashboard loads, and what it doesn't

The page used to fetch every field of every row on boot. Two of them dominate: **Extracted Text** (whole captions, routinely 500–2000 characters) and **Violation Reason** (the reviewer's full reasoning, often past 1000). Neither is read in full by the table — the reason shows two clamped lines, the caption isn't shown at all — so most of the payload was bytes nobody looked at, growing with every complaint filed.

Both are now **cut to 300 characters in the list and fetched whole when you open a row**. On a heavy row that is an 83% smaller payload. The drawer is unaffected: opening a row already calls `apiOpen`, which returns the full record, and a clipped caption shows a trailing `…` so it never passes for the whole thing.

**Search still reaches the parts that were cut.** Typing filters what the page holds, as before. When that finds nothing and the query is three characters or more, the sheet is searched directly — every field, every row, **including the archive** — and the count line says `N found in the full log`. It is debounced and only fires on a miss, so ordinary typing costs nothing. That is strictly more than the old search could do: it never saw archived rows at all.

Screenshots in the drawer load with `loading="lazy"`, so a Drive fetch no longer blocks the drawer opening.

**If the log grows past a few hundred live rows**, the next lever is `MAX_ROWS_RETURNED` in `Code.gs` — boot with a page and fetch the rest on scroll. Not needed yet.

### Checking a deployment without opening the browser

Saving in the Apps Script editor publishes nothing — a deployment that never went out looks exactly like one that did, until a caption comes back clipped. **Actions → KKM complaint scraper → Run workflow → `selftest`**: put a word to search for, or `1` to let it pick one. It finishes in seconds, opens no browser, scrapes nothing and writes nothing — `ping`, `list` and `get` are all read-only.

It answers three questions and says which one failed:

| | What it proves |
|---|---|
| **Is the trimmed build live?** | No list field exceeds 300 characters. If one does, the new `Code.gs` never published — *Deploy → Manage deployments → New version*, not just Save. |
| **Does the drawer still get the whole caption?** | Takes a truncated row, fetches it singly, and checks it grew. If it didn't, the drawer would show a clipped caption as though it were complete. |
| **Does the search reach past the cut?** | Takes a word from **beyond character 300** of a full caption, checks it appears in no listed row, then searches for it. A hit can only have come from the sheet. Nothing back means either the deployed `Code.gs` has no query support, or that word genuinely isn't there. |

That third check is worth its own note. Run `35514013100` **passed it without testing anything**: the word was taken from the tail of an already-truncated caption — characters 270–300 of what had been shipped — so the page held it all along and a client-side filter would have found it too. A check that can pass on the wrong evidence is worse than no check, because it buys confidence. The word now comes from the full row fetched in the previous step, and must be absent from every listed row before it is used.

It also prints the list payload in bytes per row, which is the number to watch as the log grows.

### When KKM replies

Paste NPRA's reply into **KKM Feedback** — in the dashboard drawer, or straight into the column in the sheet, whichever is to hand. The moment that cell has anything in it, the row:

1. is marked **Complete**, and
2. gets today's date in **Tarikh Melapor** if you never filled it in, and
3. **leaves the working list.**

It is not deleted and its status is not some new invented state. It moves to the **Archived** tile and chip, where the whole closed file stays searchable. Clear the cell and the row comes straight back.

**Archived is not a Status.** The four statuses are unchanged; archived simply means *KKM Feedback is not empty*. That distinction earns its keep:

| | Meaning |
|---|---|
| **Complete** | Submitted to KKM. **Still waiting for a reply.** Stays in the list. |
| **Archived** | KKM has replied. The file is closed. Out of the list. |

So the list you open on a Saturday morning holds exactly what still needs something from you — including the ones you submitted weeks ago and never heard back on, which is precisely the set that used to get lost.

**Dismissed rows are left alone.** A complaint you chose not to file is not "completed" by someone's answer, so pasting feedback onto a Dismissed row archives it without touching its status.

**Both entry points behave the same.** The dashboard route runs through `updateFields_`; typing into the sheet is caught by an `onEdit` trigger that installs itself — no setup, no extra authorisation, and it writes only the two cells it needs so it can never collide with a scraper insert landing at the same moment.

**Dismiss** is for false positives. The row stays for the record but stops showing as New, and its URL is remembered so it never returns.

**Verdicts you will see**

| Verdict | What it means | Typical action |
|---|---|---|
| Unacceptable | Matches a prohibited claim or presentation | File it |
| `Risky: …` | Depends on substantiation or context | Judge it; often file, sometimes dismiss |

Risky rows only appear because `push_risky` is on. Turn it off in `scraper/config.yaml` if they become noise.

---

## 2. Brands and handles

**All of this is the `Targets` tab in your sheet. Nothing else, no code, no redeploy.**

| Brand | Active | Instagram | Facebook | Threads | Product hints | Notes |
|---|---|---|---|---|---|---|

- **Add a brand**: new row, brand name, tick **Active**, fill the handles you want watched.
- **Pause a brand**: untick **Active**. The row stays, the scraper skips it.
- **Remove a platform for one brand**: clear that cell. Blank is skipped cleanly.
- **Product hints**: comma-separated product lines. Only helps the reviewer name the product in the row. Optional.
- **Type** (optional column): blank or `Brand` for a company's own page. `Doctor` or `KOL` for a person who promotes products — see below.

**Adding a column is not free-form.** Every column that is not `Brand`, `Active`, `Type`, `Product hints` or `Notes` is read as a *platform*, and a platform with no entry in `scraper/config.yaml` is skipped with a warning. Add notes to the `Notes` column; ask me before adding any other column.

### Targets in the dashboard, and each account's status (14 Nov 2026)

You no longer have to open the sheet to manage who is watched. Press **Manage ▾ → Targets** in the dashboard (on a phone: **⋯ → Targets**). The number on **Manage** is how many accounts need attention plus how many pasted TikTok links are still open; it is red when an account needs attention.

- **Add account**: a name, then a handle for each platform it has (Instagram, Facebook, Threads, TikTok). A bare handle, an `@handle` or the profile link all work. Leave *Type* blank for a brand's own page; for a person choose their kind (General Doctor, Dermatologist, Pharmacist…), because the reviewer judges a person promoting a product differently from a brand.
- **Edit**: change handles, type, product hints, notes. The name cannot be changed, because filed complaints carry it; to rename, add a new row and remove the old one.
- **Pause / Resume**: the row stays, the sweep skips it. **Remove** deletes the row from the Targets tab; complaints already filed for it are not touched.
- An own-brand name or handle is refused. The sweep reads the list at the start of every run, so a change counts from the next run.

**Status.** Every account carries one badge:

| Badge | Meaning | What to do |
| --- | --- | --- |
| Live | The profile opens and posts are visible | Nothing |
| Handle changed | Live, but the account now answers to another handle | Press **Use @newhandle**, then Save |
| No posts seen | The profile opens but shows no posts | Check it by hand; it may be new, empty or hidden from our login |
| Not found | The platform says there is no such profile | Correct the handle, or remove the row |
| Private | The profile is private to our login | Remove it, or follow it from the recorded account |
| Could not check | A login wall or soft block, not the account's fault | Nothing; the next check tries again |
| Login refused | Only the public, signed-out view could be read. Our saved login was not accepted for that page (Instagram or Threads; Facebook uses no login, see *Facebook is read through Meta's Ad Library*) | If many accounts on one platform show it, record the session again (section 4) |
| Not checked yet | Added or changed since the last check | Nothing; the next check takes these first |

The line beside the badge says when it was checked and how many posts were seen, and when a sweep last reached the account. The status is written by the **Account check** (Actions → *Account check*): it opens each account's profile with the sweep's own code and login, opens **no post**, reviews nothing and files nothing. A 40-minute slice of the accounts checked longest ago runs every day; **Run workflow** with *max_minutes* 150 checks about 250 accounts in one go, and *brand* checks one row straight away. It uses the sweep's login, so it queues behind a running sweep. Each sweep also records when it last reached an account.

A check older than ten days is marked "may be out of date". **Sort** puts the accounts needing attention, or the ones checked longest ago, at the top.

**Every change is logged, and a removal can be undone.** Each add, edit and removal is written to the sheet's `TargetsLog` tab with the row as it was and as it became. After a removal, **Undo: put "…" back** appears under the list and restores the row exactly; its accounts read "Not checked yet" until the next account check.

**One-time deploy:** add `apps-script/Targets.gs` as a new file in the Apps Script editor, re-paste `Code.gs` (it carries four new routes), then Deploy → Manage deployments → New version. Until then the panel shows the list read only and says so, and the account check stores nothing. Status is kept in its own sheet tab, `TargetStatus`; do not add status columns to the Targets tab, because every extra column there is read as a platform.

### The same post is never reviewed twice

The Complaints tab only holds posts that turned out non-compliant. Everything judged clean left no trace, so every week the same compliant posts were scraped, screenshotted and paid for again — and a complaint you had already dealt with could come back around.

A **Reviewed** tab now holds one row per post the scraper has judged, whatever the verdict: URL, brand, platform, verdict, confidence, reviewer, first seen. At the start of a run its URLs are merged into the skip list alongside the complaint URLs; at the end, everything judged this run is appended.

It is a checklist, not a findings record. Nothing in it is a complaint, and dismissing a complaint does not remove it — a dismissed post stays skipped, which is the point.

Three things worth knowing:

- **The ledger is written after the insert, never before.** A post is only marked reviewed once any complaint it produced has actually reached the sheet. A failed insert would otherwise bury the finding permanently.
- **A dry run writes nothing.** Rehearsals do not consume posts.
- **To re-review a post deliberately**, delete its row from the Reviewed tab. It will be picked up on the next run.

**To deploy it**, in the Apps Script editor:

1. **+** next to Files → **Script** → name it `ReviewedLedger`. Paste the contents of `apps-script/ReviewedLedger.gs` from the repo.
2. In `Code.gs`, find `case 'known_urls':` in the action switch and add these two cases directly under it:

   ```js
   case 'seen_urls':     if (!viewer) return deny;
                         return { ok: true, urls: seenUrls_() };
   case 'mark_seen':     if (!machine) return deny;
                         return markSeen_(body.entries || []);
   ```

3. **Deploy → Manage deployments → New version.** Saving alone changes nothing.

The `Reviewed` tab builds itself on first use; `setup()` does not need re-running. Until it is deployed the run logs `no reviewed-post ledger on this deployment` and carries on exactly as before, re-reviewing clean posts. Nothing breaks; it just keeps costing.

### When the reviewer fails, the post is NOT judged (30 Sep 2026)

Runs 60 and 62 reached the model for 65 posts and got prose back for 62 of them: HTTP 200, no JSON object in it. The code fell back to the keyword rulebook, which is fine as a record but is not a review, and the run then did two damaging things with it: it filed 16 rules-only `Risky` rows (confidence 0.4, mostly "the account says Dr"), and it wrote 55 posts to the Reviewed ledger as judged, so no later run would look at them again. A dead reviewer read as a clean sweep.

What happens now:

- **The reply's length and why it ended are logged** when it has no JSON object. Its first 300 characters are printed only by a run on your own computer, because they can quote the post.
- **One reminder is sent** ("reply with ONLY the JSON object"), with the model's own answer kept in the thread so it reformats rather than re-judges.
- **If it still fails, the post is left alone**: not filed, not in the ledger, not marked known. The next run reviews it again. The summary prints `REVIEWER FAILED on N post(s)` with the number of accounts and the first cause, and the run carries a GitHub warning annotation.
- **Deliberate rules-only stays as it was**: `--no-llm` and a missing API key still produce rules-only verdicts, because there nothing was configured to fail.

**A gateway that ignores `response_format` never shows the model the field names** (dry run 63, deepseek-v4-pro, 30 Sep 2026). Every first reply was a prose report; the retry came back with `decision` instead of `verdict` and no `confidence`; and the replies that did parse read as confidence 0.0, below the push threshold, so a genuine Unacceptable would have been filed as a skip. Now both the first request and the reminder spell out the schema's key names, a confidence is parsed from a number, `"0.85"`, `"85"` or `"85%"`, and a reply with no usable confidence counts as a failed review (left unjudged, reported) rather than a silent 0.0.

To re-screen posts already buried by runs 60 and 62, delete today's rows from the `Reviewed` tab (Reviewer column reads `rules-only`) and the 16 `reviewer=rules-only; LLM failed` rows from `Complaints`. Deleting a Reviewed row is the documented way to re-review a post.

### When a handle in the sheet is wrong

A wrong handle costs the whole target, quietly, every run — the profile opens, the grid loads, and every post is discarded as somebody else's. Run `35411935644` lost all of `@drjaynelim_`'s posts that way because the Targets row still read `jaynelim_`. Two different failures, both counted in the run summary under **handles to check in the Targets tab**. Which account, and the handle to use, is in the dashboard's Targets panel, in that account's last-sweep note (the run log is public and names nobody, section 8):

| Reported as | What happened | What the run does |
|---|---|---|
| `RENAMED` | The profile URL redirected: the account answers to a different handle now. | Follows the redirect and **reviews the posts normally**, under the handle it landed on. Nothing is lost. |
| `drift` | No redirect, but **half or more** of the grid belongs to **one** other account. | Reports it. Nothing is reviewed under the other handle, nothing is reassigned. |

**Neither one edits your sheet.** The Targets tab is yours; the Targets panel tells you which row to change and why.

A doctor sharing a clinic's or a brand's post is the ordinary case and is never reported — across the 18–19 September sweep that ran at one or two of six posts per profile. The threshold is deliberately set above that.

Two things that are *not* handle problems, and that no amount of editing will fix:

- **"profile is private to this account"** — the handle is right; the account has not accepted us. Nothing to change in the sheet.
- **"the page's id could not be read from its public page"** (Facebook): the handle is wrong or the page is gone. Open `facebook.com/<handle>` in your browser. A numeric page ID in the Facebook column also works and skips this step.

### TikTok: paste video links in the dashboard (5 Oct 2026)

TikTok cannot be swept by account: a runner is shown an empty post list (measured 5 Oct, and nothing here tries to get round it). A single video page does load, so TikTok works **by link**.

1. Open the dashboard and press **Manage ▾ → TikTok links** (on a phone: the **TikTok** tab in the bottom bar). Paste video links, one per line (`tiktok.com/@handle/video/…`, or a `vm.tiktok.com` / `vt.tiktok.com` short link) and press **Add links**.
2. The scheduled *TikTok link review* workflow (every hour on paper; GitHub starts it a few times a day, and **Run workflow** starts it at once) claims what is waiting (up to ten at a time), reads each video, screenshots it and reviews it.
3. **Nothing is filed by itself.** The panel shows each link as *Waiting → Queued → Reading now* and then:
   - **Unacceptable or Risky** → *Your decision*, with the verdict and product. **Add to database** files it in the main table as a KOL row (Brand = the account's handle, the screenshot included); **Dismiss** drops it.
   - **Acceptable** (or already reviewed) → *Done*, and the row clears itself after 10 minutes.
   - **Error** → **Retry** puts it back in the queue.
4. **History is kept, so nothing is read twice.** Every judged post is in the *Reviewed* tab and every filed one is in Complaints. Pasting a video that is already in either answers "already reviewed" straight away.

A Shopee link, an own-brand link (Valorith / Facerinna) or anything that is not a TikTok video is recorded with its reason and never queued. The sheet's `Links` tab is only the queue's storage; nobody has to open it.

**One-time deploy:** add `apps-script/Links.gs` as a new file in the Apps Script editor, re-paste `Code.gs` (it carries the new `links_*` actions), then Deploy → Manage deployments → New version. Until then the panel says the backend has no Links update yet and the scheduled run stands by quietly.

**If every link errors with "login wall"**, the TikTok cookies in the `PW_STORAGE_STATE_SHOP_B64` secret have expired; they have to be exported again. A link that was claimed by a run that then died is freed automatically after 90 minutes.

### TikTok: accounts in the Targets tab are found automatically (14 Nov 2026)

Pasting links is no longer the only way in. The *TikTok auto discovery* workflow reads TikTok's public **creator embed page** (`tiktok.com/embed/@handle`, the widget any website may show) for every active Targets row with a handle in the **TikTok** column. That page needs no login and names the account's pinned videos plus its **ten newest**. New ones are opened by the same link reader as a pasted link, screenshotted and reviewed.

- **To watch an account:** put its TikTok handle in the Targets tab's `TikTok` column (`ceravemy`, `@ceravemy` or the profile link all work). Nothing else to do. A doctor or KOL row keeps its own Type, so it is judged as a person promoting a product; a brand row is judged as the brand's own page.
- **What happens to a finding:** it is filed like a sweep post, straight into Complaints as **New** (Brand = the Targets row's name, Platform = TikTok), or into *To check* when it needs a look by eye. It does not wait in the Links panel; that panel is only for links you paste. Nothing is submitted to KKM by itself.
- **Limits:** only the ten newest posts of an account are visible at a time, so there is no back-history; from the day a handle is added, the runs every few hours see everything it posts. A run reviews at most 20 new videos and leaves the rest for the next one. A video TikTok hides from a logged-out viewer is reported as not read, not as clean.
- **It is separate from everything else:** its own workflow and queue, no Instagram / Facebook / Threads login loaded, `scraper.yml` untouched, the Links tab not written. Run it by hand from Actions → *TikTok auto discovery* → Run workflow (tick *dry_run* to review without filing, or name one handle).
- **The picture of a TikTok video** is one plain sheet: the video's cover picture, the account, the link, the date and the caption, all read from the video's own page. A photo post shows its slides (up to nine). A video shows one picture, so a claim that is only said or shown later in the video needs your own screenshot. If the page names no cover, TikTok's embed player is tried, then the page itself. A blank page, or one with the "Log in to TikTok" box over the video, is never stored; the row's Remarks then say *no usable screenshot: take one by hand before filing*.
- **To take the picture of a filed row again:** Actions → *TikTok auto discovery* → Run workflow → put up to 100 complaint IDs in *reshoot_ids*. Only the Screenshot Link of an open TikTok row is changed, and only when the new picture is usable. A run of 100 takes about 45 minutes.
- **If the run goes red with "read no account at all"**, TikTok has changed or withdrawn the embed page; pasted links still work, and the dashboard's status strip shows *TikTok accounts* as down. A warning naming one account ("TikTok has no account @…") means the handle in the Targets tab is wrong.

### Watching a doctor or KOL account

A cosmetic advertisement carried by a doctor is a Part 10 s.4.1 problem in itself, so these accounts are worth watching — but the row has to say what it is.

- **Brand** column: the person's name (`Dr Aina`, `Mek Yun`). It labels the sheet row and the complaint.
- **Type** column: `Doctor` or `KOL`.
- Handles: their own account, same as any other row.

With `Type` set, the reviewer is told the account is not the brand: the claims tables apply as usual, plus s.4.1 (doctor / dentist / pharmacist / dermatologist endorsement, or the impression of one — title, white coat, clinic setting, credentials in the bio — is unacceptable for a cosmetic, paid or not) and s.6 (a testimonial must be genuine). Leave `Type` blank for a brand and nothing changes.

#### What a doctor or KOL post is checked for

Any row whose **Type** is not blank, `Brand`, `own` or `Company` is judged as an advertisement carried by a person rather than a brand's own post. Three checkpoints run before any claims assessment, and the reviewer has to say which it found:

1. **Endorsement** — professional standing lent to a cosmetic: their own title or credentials in the post, a clinic setting, scrubs or a white coat, `Dr` in the handle or display name, or wording inviting trust because of who is saying it. Part 10 s.4.1, and it is a breach with or without a claim attached.
2. **Partnership** — a commercial arrangement: `#ad`, `#sponsored`, paid partnership, collab, affiliate or discount code, order link, "gifted", a brand tagged as partner. Recorded whether disclosed or not — an undisclosed one is the more serious finding, and a disclosed one still carries s.4.1 for a health professional.
3. **Product shown** — an identifiable cosmetic: packaging on camera, product held or applied, a legible name on the artwork, a product tag.

An endorsement or undisclosed partnership around an identifiable cosmetic is Unacceptable under s.4.1 **even when every individual claim would pass the Part 8 tables**. A post by such a person showing no identifiable product and making no claim is Acceptable — the prompt says so explicitly, so the reviewer is not pushed into reaching for a finding.

### What happens when a run runs out of time

Found 18 Sep 2026, the expensive way. Run 35293333610 scraped for **three hours**, was cut off by the job's 180-minute ceiling with roughly one target left, and wrote **nothing at all** — no complaints, no ledger, not even a summary. It had not reviewed a single post, because the old order of work was:

```
1. scrape every target      ← the timeout landed here, at ~99%
2. review every post
3. push everything to the sheet
```

Phases 2 and 3 never started, so three hours of scraping went in the bin.

Each target is now scraped, reviewed and filed before the next one is touched. A run that is cut short — by the ceiling, a browser crash, or a cancelled job — keeps every target it had already finished. The log shows a `filed:` line per target rather than one insert at the end:

```
filed: inserted=1 duplicates=0 errors=0
```

The order within a target is still insert first, ledger second: a post is not marked reviewed until any complaint it produced has reached the sheet.

**This does not raise the ceiling.** A list too long for 180 minutes still gets cut off; you just keep what was done and can run the remainder separately. Watch the run summary for which targets appear — anything missing from the list was never reached.

### The standard sweep method

**This is how every sweep runs, and how any new routine should be built.** Settled 18 Sep 2026 after four failed attempts taught each piece.

1. **Batch by target type.** `only_type=brand` first — the brands are the commercial priority and sit at the end of the Targets tab, so an unbatched run reaches them last and the time budget cuts them first. Then `only_type=person` for the doctors and KOLs, as many runs as it takes.
2. **Let each run stop itself.** `max_run_minutes: 100` ends it between targets, clear of GitHub's 180-minute kill (it was 80 until 9 Oct 2026, when the faster reviewer path made the run scrape-bound). A killed run prints nothing; with `flush_every_reviews: 10` it keeps every 10 posts it had judged in the target in flight (they are filed and ledgered as they go), and loses only the last few. `review_concurrency` sends that many posts of one target to the reviewer at a time, in post order. It is 3 (Wan's choice, 9 Oct 2026: a slow gateway then judges about twice as many posts per run). It was briefly 1 the same afternoon after run #131 lost three posts to one gateway stall that timed out all three in-flight calls together (REVIEWER FAILED, fail-safe, re-reviewed by a one-account retry); Wan chose 3 again knowing a stall costs as many posts as there are calls in flight. A run that reports REVIEWER FAILED needs its one-account retry (brand and platform inputs); set the value to 1 if failures become frequent.
3. **File per target, never at the end.** Each target is scraped, reviewed and pushed before the next begins, so a run that stops early keeps everything it finished.
4. **Let the ledger carry the state.** The Reviewed tab records every post judged, so the next run resumes rather than repeating. It also sets the running order: a target we have never judged a post from goes to the front of the list. No manual bookkeeping about who was covered.
5. **Read the not-reached list, then run again.** Repeat until it comes back empty. That is the definition of a completed sweep.

A hundred-odd targets takes three or four runs. Each one is unattended: fire it, read the summary, fire the next.

### Sweeping without an offset: oldest first, with a cap per visit (15 Nov 2026)

The offset method below works, but it has to be carried by hand from run to run, it counts *rows* while a run reports *accounts* reached, and it shifts whenever a Targets row is added, paused or removed. On 15 Nov that skipped four brands between two runs.

Run the sweep with **order = oldest** instead (Actions → *KKM complaint scraper* → Run workflow):

- The sweep records, for every account it reaches, when it was last swept (the *last sweep* line in the Targets panel). With `order = oldest` it visits the accounts **never swept first, then the ones swept longest ago**. There is no offset to remember, any number of runs can follow one another, and editing the Targets tab cannot shift anything.
- **max_open** (try 40) is the most unjudged posts a visit opens on one account, newest first. A first visit to a busy brand page can be hundreds of posts and one page once took 51 of a run's 100 minutes. With a cap the visit moves on, the account is marked "partial", and because every judged post is in the ledger its next visit continues where this one stopped. Leave it blank for no cap.
- `only_type` (brand / person) still narrows the list. `offset` and `skip_unjudged` are ignored in this mode.
- It needs the Targets update deployed (it reads the status tab). Against an older backend it says so and falls back to the old order.

The scheduled Friday sweep still uses the old order until this one has been run for a while.

### Why each run starts where the last one stopped

The ledger saves the *review* cost, not the *visit* cost. Skipping a judged post still means opening the profile and reading its post grid first — roughly 2.5 minutes a target with the pacing on. So while every run walked the sheet from row 1, a sweep barely moved:

| Run | Targets reached | Still unreached | Net progress |
|---|---|---|---|
| 35370699150 | 41 of 97 | 56 | — |
| 35387245421 | 45 of 97 | 52 | **4 targets in 2h 47m** |

Two hours and twenty minutes of each run went on re-confirming work already done. At four targets a run, fifty-two remaining targets is thirteen more runs.

**The fix is the ledger read we already do.** Every judged post URL carries its handle, so the handle *is* the cursor. Before planning, the run sorts the Targets rows: any row whose handles have never appeared in a judged URL goes first, everything else keeps its order behind them. The log says so on every run:

```
sweep order: 52 of 97 target(s) have no judged post yet and go first
```

Nothing new is stored — no sheet column, no Apps Script change, no state file. Consequences worth knowing:

- A row with **several handles** counts as done only when *every* one of them has been judged. A doctor on Instagram and Facebook stays at the front until both have been seen.
- A target that yields **nothing reviewable** — private, wrong handle, every post outside the date window — never enters the ledger, so it stays at the front run after run. That is deliberate. It costs one profile open, and it is exactly the account you want to re-check in case it posts.
- On a **dry run** there is no ledger to read, so the order is the sheet's own.

### Sweeping a long watchlist in batches

A hundred-odd targets at roughly 2.5 minutes each is five to six hours — more than one run can hold. **Run workflow → only_type** splits the list the same way the reviewer does:

| `only_type` | Rows it takes |
|---|---|
| `brand` | Type blank, `Brand`, `own` or `company` — the brands' own pages |
| `person` | everything else — doctors, KOLs, pharmacists, anyone carrying the advertisement |
| *(empty)* | the whole list |

The split is exactly the one that decides whether the endorsement / partnership / product-shown checkpoints apply, so a `person` sweep is precisely the set that gets them.

Run the brands first if they are the commercial priority: they are a short batch and would otherwise sit behind seventy-odd doctor accounts. With the Reviewed ledger deployed, each run skips what earlier runs already judged, so repeated runs drain the list rather than repeating it.

### The two limits, and which one you want to hit

| Limit | Where | What happens |
|---|---|---|
| `timeout-minutes: 180` | `.github/workflows/scraper.yml` | GitHub **kills** the job. Mid-post, no summary, no report, the target in flight wasted. |
| `max_run_minutes: 100` | `run:` in `config.yaml` | The run **stops itself** between targets, files everything, prints the summary and lists what it did not reach. |

The soft budget exists so the hard ceiling is never the thing that ends a run. It is checked **before a target starts**, never inside one, so a target is either done properly or not begun. The 20-minute gap is deliberate: enough for the target in flight to finish and file.

At the start of a run:

```
57 target(s) planned; budget 145 min, so the run stops starting new targets at 02:34 MYT
```

and at the end, if it ran out:

```
  --- not reached this run (12) ---
  The run stopped on its time budget before these. Run again to pick them up;
  with the Reviewed ledger deployed, what was already done is skipped.
    · Dr Nurulain            Instagram
    · dr.yeongbin            Instagram
```

Raise `max_run_minutes` only together with the workflow's `timeout-minutes`, and keep the gap.

### How many targets fit in one run

Roughly **3 minutes per brand × platform**, most of it the deliberate pacing (section 5). Ten targets is about 30 minutes. The workflow stops at 180 minutes, so keep it under about 50 targets, or cut `max_posts_per_profile` / the `pause_*` ranges to fit more. Reviewer cost runs about USD 0.007 per post examined.

The scraper reads this tab at the start of every run. `scraper/config.yaml` is only a fallback used when the sheet cannot be reached.

### Getting a handle right

**You can paste either the bare handle or the full profile URL — the sheet now cleans it up for you.**

| Platform | You can paste | Becomes |
|---|---|---|
| Instagram | `instagram.com/eucerin_my` or `eucerin_my` | `eucerin_my` |
| Facebook | `facebook.com/EucerinMalaysia` or `EucerinMalaysia` | `EucerinMalaysia` |
| Threads | `threads.net/@qvskincare` or `qvskincare` | `qvskincare` |

Easiest: open the profile in your browser, copy the address bar, paste the whole thing into the cell. `sanitizeHandle_()` in `Code.gs` strips the domain, the `@`, the query string (`?hl=en`), and stray path segments (e.g. Instagram's `/popular/…` prefix) down to just the handle, before the scraper ever sees it. A handle with spaces in it is still a display name and will fail: Facebook's page *QV Skincare Malaysia* might live at `facebook.com/QVSkincareMY`, and only the URL tells you which.

If the URL shows a long number instead of a name, that numeric ID works too, paste it as the handle (or the full URL containing it).

**A wrong handle is not silent.** The account's last-sweep note in the Targets panel says `no post links found`, the run log gives the reason beside that account's number, and the account check marks the account in the Targets panel.

### Adding a new brand and taking it live — the whole flow

1. Sheet → `Targets` tab → new row. Type the brand name in **Brand**, tick **Active**.
2. Paste a handle or the full profile URL into **Instagram** / **Facebook** / **Threads** — whichever the brand actually has. Leave the rest blank.
3. Optional: comma-separated product lines in **Product hints**, so the reviewer names the product correctly in the row.
4. That's it — **no code change, no redeploy.** The next run (scheduled or manual) reads the sheet fresh and picks the brand up automatically.
5. To check it immediately rather than waiting for Friday: GitHub → Actions → *KKM complaint scraper* → Run workflow → set **brand** to the exact name you typed → Run. Tick **dry_run** first if you just want to see what it would find without writing to the sheet.
6. Read the run's log/summary (section 8) for that brand's rows: `posts=N  ok` means the handle resolved and it looked at real posts; `profile not available` means the handle is wrong — open the profile in your own browser and re-copy the URL into the cell; `different account: post is by @X, not @Y` means the handle you configured isn't the account actually posting — find the real @handle and update the cell.

A **redeploy** (Apps Script → Deploy → Manage deployments → New version) is only needed when `Code.gs` or `Index.html` itself changes — never for adding, editing or pausing a brand, and never for a new platform column left unconfigured on the scraper side (section 3).

---

### Instagram and Threads without a login (16 Nov 2026)

**If there is no working login, the sweep still reads Instagram and Threads, but only each account's newest posts.** Nothing has to be switched on: it happens by itself when no Instagram login is saved or Instagram has ended it.

| | With a saved login | With no login |
| --- | --- | --- |
| Instagram | the whole grid, back to `min_post_date` | the **6 newest posts**, through the account's public embed |
| Threads | the whole profile | the **4 to 5 newest posts**, as any visitor sees them |
| Facebook | not used | Meta's Ad Library, every running advertisement (never needs a login) |

How Instagram is read with no login: the account's public embed (`instagram.com/<handle>/embed/`, the widget a website shows) lists its six newest posts. Each tile is pressed to learn the post's address; that request is read and stopped, so no login page is ever loaded. The post's own captioned embed then gives the owner, the caption and the picture. The post's date is worked out from its code, which carries the moment it was posted.

What to expect:

- **New posts are covered, history is not.** An account that posts more than six times between two visits loses the ones in between, so with no login the sweep should come round often. A first pass over an account's older posts needs a login.
- **Some accounts cannot be read this way.** An account that does not allow embedding shows nothing in its public embed; the Targets panel says so on that account.
- **A post by another account in the grid** (a collaboration) is not reviewed, as with a login.
- **One post is one row**, whether it was first stored as `/reel/…` by a signed-in visit or as `/p/…` by the embed.
- The run prints a yellow warning *"Instagram was read with no login"*, the status strip shows **limited** for Instagram and Threads with the reason, and such accounts read **Login refused / limited** in the Targets panel with *"No login: the newest N post(s)…"*.

Setting, in `scraper/config.yaml` under `run:`: `instagram_source: auto` (the default: login while it works, public embed otherwise), `login` (never fall back; the run ends red when the login is ended) or `embed` (never use the login).

### Why a status pill can say "old" (and why it no longer should)

The strip at the top shows when each platform was last tested. While a sweep or an account check runs, the status check does not open a second browser on the same login (two at once is what gets a session signed out), so it kept the last result and its time, and a pill older than 14 hours shows **old**. With sweeps running back to back that was most of the day (15 Nov 2026: Instagram and Threads read *old* while both were being read all day). Now, while the login is busy, Instagram and Threads take their state from **the last finished sweep**: *live* with the number of accounts it read and the time it finished, or *down* if Instagram signed the session out during it. If the sweep read none, the old result and its time stay, and the pill goes *old*.

**The "TikTok accounts" pill** (21 Nov 2026) is built from the last finished run of *TikTok auto discovery*. That workflow's cron fires late and not every time, and the status check's own cron does too, so a discovery could finish and the pill still read **old** for hours. The workflow *TikTok status refresh* (`tiktok-status-refresh.yml`) now asks for a fresh measurement the moment a discovery run finishes, whatever its result, so the pill follows the run within a few minutes. It only reads and republishes the dashboard.

### Notification numbers for "Ready to file" (23 Nov 2026)

**Ready to file** needs a notification number (`NOT…`) on the row, and the scraper never invents one. `tools/not_match.py` finds it from Malaysia's open data: data.gov.my publishes every notified cosmetic product (`cosmetic_notifications.parquet`: number, product, company). The tool matches the row's **Nama Kosmetik** to an entry and writes a plan; it never touches the sheet.

Only **confident** matches are written: an *exact* name, or (for a named brand) *strong*, meaning at least 80% of the words are shared, the brand is in the entry, and no form word (gel, cream, serum…) differs. A doctor's or shop's account needs an exact name. Never matched: a name that is a category, a range or several products; a tie between products or companies; one product under several numbers; a product notified **after** the post. Those are listed for a person.

**It runs by itself** (a daily scheduled task in the working session, not a GitHub workflow, because the sheet is written through Composio and the repository has no key for it): it exports the open rows that have a product name but no number (`tools/not_workbench.py`), matches them (`tools/not_match.py`), writes the confident ones and reports how many became Ready to file. 23 Nov 2026, first run: 4,287 rows with a product name and no number, 121 matched confidently (93 exact, 28 strong), all 121 now Ready to file. The other rows stay as they are: 4,133 have no confident entry in the open data (a name that is a category or only a brand, or a product not notified), and 33 are held (a tie, one product under several numbers, or notified after the post).

Each row written gets the number in **Nombor Notifikasi**, a Remarks note (*NOT dipadankan … daripada data.gov.my … sahkan di QUEST3+ sebelum failkan*), and its `[SAHKAN: semak QUEST3+]` marker replaced with the number. **It is still a match, not a verification: check the number on QUEST3+ before you file.** A wrong number in a complaint is worse than a blank one.

### Facebook is read through Meta's Ad Library (15 Nov 2026)

**Facebook pages are no longer opened with a login, and Facebook does not need to be in the recorded session.**

What happened: Facebook ends a recorded login the moment one of GitHub's servers presents it. The cookies were in date (364 days left, recorded the day before) and the first page load cleared them; the page then offered *Continue as <name>*. Recording the session again ends the same way, and a signed-out visit to a brand page offers one to six post links, the first usually a pinned post years old. The check that proved this is **Actions → Facebook login probe** (`tools/fb_probe.py`): it prints cookie names and dates only, never a value.

What is read instead: **Meta's Ad Library**, the public register Meta keeps of every advertisement a page is running. For each Facebook handle in Targets the sweep

1. opens the page's public address once, to read its numeric page ID (a numeric ID in the Facebook column skips this);
2. lists that page's **active advertisements in Malaysia**;
3. hands each advertisement to the reviewer: its full words, the day it started running, and a picture of the advertisement card.

What you get in the sheet:

- **Platform** is still `Facebook`. **Post URL** is `https://www.facebook.com/ads/library/?id=<Library ID>`, which opens for anyone, with no Facebook account. That is the link to give KKM.
- **Date** is the day the advertisement started running. An advertisement that is running today is always reviewed, even if it started before `min_post_date`.
- **Remarks** carry `note: Meta Ad Library: an advertisement <advertiser> is running since <date>, Library ID <n>`.
- Many of these advertisements also run on Instagram: the Library lists one advertisement once, whatever it runs on.

What this does not cover, on purpose: a page's ordinary (unpaid) Facebook posts. Brands post the same material on Instagram, which is swept in full, and an advertising complaint is stronger with proof that the item is a paid advertisement.

The Targets panel shows a Facebook account as **Live** with `N advertisement(s) running in Malaysia`, or `running no advertisement in Malaysia right now`, which is an ordinary answer and not a fault. The status strip's Facebook pill tests the Ad Library, and it is tested even while a sweep is running, because no login is involved.

Settings, in `scraper/config.yaml` under `run:`: `facebook_source: ads` (`page` brings back the old login route, which only works from a machine Facebook accepts the login on), `ad_library_country: MY`, `max_ads_per_page: 60`.

## 3. Adding a platform

Instagram, Facebook and Threads work today. Anything else is a three-part job:

1. **You**: add a column to the `Targets` tab with the platform's name, and fill in handles.
2. **Me**: add an entry to `scraper/config.yaml` describing that platform's profile URL shape and how its post links look.
3. **You**: log into that platform during the next session recording (section 4), otherwise it hits a login wall.

Ask me and I do part two in a few minutes. A column added without part two is ignored with a warning in the log, so nothing breaks.

---

## 4. Refreshing the login session

Instagram and Threads hide most content from visitors who are not logged in. The scraper carries a recorded browser session to get past that. **Facebook is not part of it any more**: it is read through Meta's Ad Library with no login (section 2), so do not log into Facebook while recording. A Facebook login in the file does nothing useful, and a personal one should not sit in an automated scraper. It expires every few weeks; you will know because the run log fills with `login wall`. Instagram can also end a session early: the run then stops sweeping Instagram, ends red and says `Instagram signed the recorded session out` (section 8).

On your Windows PC, in PowerShell:

```
py -m playwright codegen --save-storage=storage_state.json https://www.instagram.com/
```

A browser window opens. In that one window, in order:

1. Log into **Instagram** with the throwaway account.
2. Address bar → `threads.net` → log in → wait for it to load.
3. Visit each brand profile once, so the session looks used.
4. **Close the window.** Closing is what writes the file.

**Easiest way to convert (16 Nov 2026):** download `tools/session_pack.py` (`Invoke-WebRequest https://raw.githubusercontent.com/wanshah07/kkm-complaints/main/tools/session_pack.py -OutFile session_pack.py`) and run `py session_pack.py storage_state.json`. It keeps only the Instagram and Threads logins, checks each login is really in the file, prints how long it lasts (never a value) and copies the text for the secret to the clipboard. If it says *NO LOGIN in the file* for a site, that site was not signed in when the window was closed: record again.

How to know the secret really changed: the status strip's `session_days_left` (and the run log's `browser session for instagram.com valid for N more day(s)`) jumps to about 365 for a login recorded today. A number that does not move means the old secret is still in place.

Or do it by hand:

```
[Convert]::ToBase64String([IO.File]::ReadAllBytes("storage_state.json")) | Set-Clipboard
```

GitHub → repo → **Settings → Secrets and variables → Actions** → `PW_STORAGE_STATE_B64` → **Update** → Ctrl+V → save. Finally:

```
Remove-Item storage_state.json
```

### "Value is too large"

A GitHub secret stops at 48 KB and a session with Facebook in it can exceed that. The bulk is `origins` — the localStorage cache Instagram and Facebook dump into the file. Auth lives in the cookies, so drop the rest:

```
$s = Get-Content storage_state.json -Raw | ConvertFrom-Json
$s.origins = @()
$s | ConvertTo-Json -Depth 20 -Compress | Set-Content storage_state.min.json -NoNewline
$b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes("storage_state.min.json"))
$b64.Length
```

Under 48000 → `$b64 | Set-Clipboard` and paste. Still over, drop cookies for sites that are not watched, then repeat the four lines:

```
$s.cookies = $s.cookies | Where-Object { $_.domain -match 'instagram|facebook|threads' }
```

Or gzip it, which the scraper also accepts (roughly ten times smaller):

```
$in = [IO.File]::OpenRead("storage_state.json"); $out = [IO.File]::Create("storage_state.gz")
$gz = New-Object IO.Compression.GzipStream($out, [IO.Compression.CompressionMode]::Compress)
$in.CopyTo($gz); $gz.Close(); $out.Close(); $in.Close()
[Convert]::ToBase64String([IO.File]::ReadAllBytes("storage_state.gz")) | Set-Clipboard
```

Delete every copy afterwards: `Remove-Item storage_state.json, storage_state.min.json, storage_state.gz -ErrorAction SilentlyContinue`

That file is a live login. Do not leave it on the desktop and do not email it.

**Use a throwaway account, never your own.** Automated browsing can get an account rate-limited or locked.

---

## 5. Tuning the review

### Date range, thresholds, volume

`scraper/config.yaml`, section `run:`

| Setting | Now | What it does |
|---|---|---|
| `min_post_date` | `2024-06-01` | Only posts published on or after this date are reviewed |
| `lookback_days` | `0` (off) | Rolling alternative: only the last N days |
| `max_posts_per_profile` | `350` | Newest posts looked at per brand per platform. Posts already in the sheet or the Reviewed ledger are not opened, and a profile stops after four dated posts in a row older than `min_post_date`, so only new, in-window posts cost time |
| `push_risky` | `true` | Risky verdicts go to the sheet too |
| `min_confidence` | `0.6` | Unacceptable verdicts below this are dropped |

Posts whose date cannot be read anywhere always pass the date filter. Skipping them would create blind spots.

### Pacing (how human the browsing looks)

`scraper/config.yaml`, section `run:`. Each is a `[min, max]` in seconds, waited at random.

| Setting | Default | Waited before |
|---|---|---|
| `pause_between_posts` | `[8, 25]` | each post page after the first |
| `pause_between_profiles` | `[45, 120]` | each brand/platform after the first |
| `pause_after_scroll` | `[1.5, 3.5]` | each scroll on a profile grid |

This is what keeps an account from being restricted: opening a dozen profiles in ninety
seconds reads as a bot. The waits are random, not fixed, because a constant interval is itself
a signature. Defaults turn a two-minute run into roughly fifteen, which does not matter for a
weekly overnight job. Set a pair to `[0, 0]` to disable it, for example when testing one brand
and you want the answer quickly.

If an account does get restricted, raising these will not lift the restriction on its own.
Warm the account first (section 4), then keep the pacing on so it does not happen again.

### AI keys: the list in the Admin panel (2 Jan 2027)

Wan, 2 Jan 2027: *"allow me to add multiple API keys, model and reasoning, make sure got feature fallback if primary ai fail"*. Both keys saved in
GitHub were refused from 27 Dec 2026 and nothing was reviewed for a week. The keys now live in one list on the dashboard: **Manage → Admin**.

- Each entry has a name, provider, API key, model, **reasoning** (Default, Off, Low, Medium, High), web address and an on/off switch. Up to 12.
- **Number 1 is asked first.** If it cannot answer, number 2 is asked, and so on. Use ↑ and ↓ to change the order. No code and no redeploy.
- **Save and test** asks the provider one tiny question, so a bad key or a wrong model name shows at once. The dot shows what happened the last time
  it was asked, by you or by the scraper.
- The scraper reads the list at the start of each run. **Draft for NPRA** uses the same list.

| What goes wrong | What happens to that reviewer |
|---|---|
| Key refused, out of credit, model gone | The next one answers; this one is left out for the rest of the run |
| Rate limited | The next one answers; this one is tried again after 1 minute (or the time the service asks for), longer if it repeats, 5 at most |
| Too slow, provider error | The next one answers; this one is tried again after 5 minutes |
| An answer that is not a usable verdict | The next one answers this post; after 3 in a row it rests for 5 minutes |
| The model does not accept the reasoning setting | It is asked again without it, and **Test** says so |

If nobody on the list answers, the scraper tries the keys saved in GitHub (next section), exactly as before. If those fail too, the post is not filed and not
marked as seen, so a later run reviews it. When a reviewer is only rate limited and nobody else can answer, the run waits for it first, for up to 30 minutes in
total (`run.review_wait_minutes`; 10 in the TikTok runs). Free models have low limits, so a big sweep on one is slower, not incomplete. The `reviewer=` tag in Remarks starts with the name of the reviewer that answered (`Backup:gpt-4.1`).

**Keys.** They are stored in the Apps Script's properties. The page only ever gets the last four characters; only the scraper's token can read a key, and a key
is masked in the run log, which is public. A saved key is never sent to a new web address: change the address and the panel asks for the key again.

**One-time deploy:** re-paste `Code.gs` in the Apps Script editor, then Deploy → Manage deployments → New version. Until then the panel says so, and the scraper
keeps using the GitHub keys. The key you saved in the old panel is the first entry; the scraper starts using the list once you save a change in it.

### Which model reviews (the keys saved in GitHub)

Set the repository **variable** `ANTHROPIC_MODEL` under Settings → Secrets and variables → Actions → Variables.

| Value | USD per reviewed post | When |
|---|---|---|
| `claude-haiku-4-5` | about 0.015 | Default. Cheapest; hedges more on borderline calls |
| `claude-sonnet-5` | about 0.031 | Better judgement on ambiguous claims |
| `claude-opus-5` | about 0.078 | A call you want to be sure of |

No code change, takes effect on the next run. Delete the variable to fall back to the default.
Figures assume no cache hit; a warm cache roughly halves the input side.

**If the model is off, the system changes model by itself** (26 Nov 2026). A model that was retired, is overloaded (529), rate-limited (429),
unreachable or refuses for lack of access is skipped and the next one in the chain answers. Nothing to switch by hand, and the review is
still a real review, not the regex rulebook. The row's `reviewer` tag names the model that actually answered (`anthropic:claude-sonnet-4-6`),
and the run log says `model X on anthropic is off ... trying the next model`.

| Variable | What it is | Default |
|---|---|---|
| `ANTHROPIC_MODEL` | First choice | `claude-haiku-4-5` |
| `ANTHROPIC_MODEL_FALLBACKS` | Next models, in order, comma separated | `claude-haiku-5-5,claude-sonnet-4-6,claude-sonnet-5-5` |
| `OPENAI_MODEL_FALLBACKS` | Same for the OpenAI-compatible gateway | none (model names are the gateway's own) |
| `OPENAI_ALT_MODEL_FALLBACKS` | Same for the second gateway | none |

How it behaves: a model that does not exist or is retired is skipped for the rest of the run (6 hours); one that is only busy is skipped for 5 minutes and then tried again, so the first choice comes back by itself. A bad API key (401) is NOT treated as a model problem, because every model would fail the same way. If every model in the chain is off, the run behaves as it always did: the post is not filed or ledgered, and the row says `LLM failed`. Cheapest first is the right order, because the later ones cost more per post.

### Apify reads Instagram first, Playwright is the fallback (26 Nov 2026)

Wan, 26 Nov 2026: *"jadikan APIFY main dan playwright as fallback"*. The saved Instagram login kept dying (about 8, 16 and 5.5 hours, and on 26 Nov
about 15 minutes after it was recorded, because Instagram does not like a login made at home being used from GitHub's servers). Apify's Instagram
scraper needs no login of ours, so it now reads Instagram FIRST (`scraper/apify_reader.py`, actor `apify/instagram-scraper`).

How a sweep reads an Instagram account now:
1. **Apify** gives the account's newest posts (caption, date, owner, pictures): one run reads a batch of 20 accounts, fetched only as the sweep
   reaches them. In the first probe it answered in 32 seconds for US$0.008 and returned a post 2 hours old.
2. The **evidence picture** is the post's public embed photographed by Playwright (no login), else the picture Apify returned. The Remarks say which.
3. Anything Apify does not serve (no token, plan nearly spent, run failed, two failed runs in a row, this run's budget spent) is read **the old way**:
   the saved login, then the public embed. So an Apify outage never stops a sweep, and a sweep Apify served does not touch the login at all.

| Repository variable (all optional) | Default | What it does |
|---|---|---|
| `APIFY_MODE` | `auto` | `off` = never use Apify (the old behaviour) |
| `APIFY_POSTS_PER_PROFILE` | 6 | posts asked for per account (every post returned is billed, known ones too) |
| `APIFY_NEWER_THAN_DAYS` | 3 | only posts newer than this |
| `APIFY_BATCH` | 20 | accounts per Apify run |
| `APIFY_MAX_USD_PER_RUN` | 0.6 | the sweep stops asking Apify after this much; the rest is read the old way |
| `APIFY_IG_ACTOR` | `apify/instagram-scraper` | the actor |

The secret is `APIFY_TOKEN`. The dashboard strip has an **Apify** pill (live / degraded / down, with the month's usage), and Instagram shows **live**
while Apify answers even if the saved login has ended. Check the token any time with the **Apify token check** workflow; **Apify probe** shows what an
actor returns for one account. Measured cost: about US$0.003 a post (8 posts of one account: 1.9 cents). The free plan's cap is US$10 a month, so a daily sweep of the 45 brand accounts at 3 days / 6 posts is about US$0.3 a day, near the cap; a bigger plan lets you widen it.  watch the pill, and lower `APIFY_POSTS_PER_PROFILE`
or `APIFY_NEWER_THAN_DAYS` before raising the cap. Instagram hashtag runs moved to Apify on 4 Dec 2026 (see "One brand, from everybody but its own pages" in section 7). Not yet moved: Threads, TikTok accounts (they still use Playwright).

### Making the saved Instagram login last (26 Nov 2026)

Instagram ended the recorded login after about 8, 16 and 5.5 hours of back-to-back sweeps, and once kept the cookie but showed a login
prompt on every profile for 75 minutes. Nobody outside Instagram can say which signal does it, so the system now limits what it controls:
how much and how evenly the login is used (`tools/login_rest.py`, the `rest` job of `scraper.yml` and `account-check.yml`).

| Rule | Default | Variable |
|---|---|---|
| Rest between runs that use the login | 90 minutes after the last one ended | `IG_REST_MINUTES` |
| Budget in any rolling 24 hours | 200 minutes (two full sweeps) | `IG_DAILY_MINUTES` |
| Uses of an older login do not count | not set | `IG_LOGIN_SINCE`, e.g. `2026-11-26T06:00:00Z`: set it each time you record the login again |
| Turn the whole check off | on | `IG_REST_GUARD` = `off` |

A scheduled run that breaks a rule is skipped and says why and when it may run again. A manual run is not started either, unless you tick
**ignore_rest**, so you can always override it. The daily account check is held to the budget only (it follows the sweep by design). A run
under 3 minutes, and a selftest, do not count. Hashtag runs count as sweeps.

Also stop the login being worn out by what the scraper can see: three login prompts in a row end the Instagram part of a run at once
(PR #50), so a throttled login is not hammered for 70 minutes.

What this cannot fix: the sweeps run on GitHub's data-centre addresses, which change every run, while the login was recorded on your own
connection. Instagram may dislike that more than anything in this table. The only real fix is a self-hosted runner on a machine with a fixed
home or office address.

### Using another provider, or a gateway

Set the **variable** `LLM_PROVIDER` to `openai` and the scraper uses the OpenAI-compatible path instead. That path also speaks to any gateway with a `/v1/chat/completions` endpoint — rootsys, OpenRouter, a local server — which is how GLM, Kimi, DeepSeek and MiniMax are reached:

| Variable | Example |
|---|---|
| `LLM_PROVIDER` | `openai` |
| `OPENAI_BASE_URL` | `https://rootsys.cloud/v1` (leave unset for OpenAI itself) |
| `OPENAI_MODEL` | `kimi-k3`, `glm-5.3`, `deepseek-v4-pro`, `gpt-4.1` |

plus the secret `OPENAI_API_KEY` holding that gateway's key.

**Pick a model that can see images.** Most violations here are on the artwork, not in the caption. A text-only model still returns verdicts, so nothing looks broken — the run just stops catching before/after shots, white coats, "Dr" captions and on-image percentages. The log says so when it happens: `would not take the screenshot; judged on the caption alone`. Search the run log for that line before trusting a quiet week.

Gateways differ in what they accept. Strict `json_schema` falls back to `json_object`, then to a plain request, and a fenced ```` ```json ```` reply is still parsed, so a limited gateway degrades rather than failing the run.

**Cost reporting only covers Anthropic.** `MODEL_PRICES` has no entry for other providers, so the spend block reports tokens honestly and `USD 0.0000` — which is correct for a prepaid gateway plan, and wrong for metered billing. Watch the provider's own dashboard for those.

There is no failover between providers. A dead key or a refusing gateway drops the post to the **regex rules only** (`reviewer=rules-only` in Remarks), which catches blatant prohibited wording and misses every judgement call.

### When the reviewer cites wording that was never said

Found 17 Sep 2026. A Threads post — a pink-office meme captioned *"when they ask me what i actually did during my 9 - 5 shift"*, nothing else — came back **Unacceptable (0.85), "sunburn/burn healing"**. There is no such wording anywhere on the post. The reviewer invented it.

This is a different failure from the screenshot bugs above. Those made the reviewer look at the wrong thing. This one shows it can look at the right thing and still state something false, confidently, as if quoting the post. A high confidence number does not mean the citation is real.

**Every Risky or Unacceptable verdict that quotes specific wording is now checked against the post's own scraped caption.** If the quoted phrase appears nowhere in that text, the row is held back — never pushed to the sheet — and waits in the dashboard's **To check** segment. The run summary counts it (`flagged: 1`); a run on your own computer prints it whole:

```
pushed: 0   skipped: 12   flagged: 1   errors: 1
  ⚠ HOLD Unacceptable (0.85) Treatment claim — needs visual verification before filing - see GUIDE.md
      [VERIFY before filing: quoted wording not found in the scraped caption ("sunburn and burn
      healing") - confirm against the screenshot before this reaches the sheet] The post claims...
```

**A finding may rest on who posted it.** Wan's ruling, 18 Sep 2026: where the content of a post by a `Dr` account endorses a product, that is an endorsement under Part 10 s.4.1 — the title sits in the byline, not the caption. So the check counts the account handle and the Targets row name as quotable evidence alongside the caption. Two sound Dr Helmi Heals findings were held before this, because the reviewer quoted `@drhelmiheals` and the guard could only see caption text.

**What this catches:** a fabricated quote — wording attributed to the post's text that the scrape never captured. **What it cannot catch:** a fabricated claim read off the *image* rather than the caption, since there is no caption text to check it against. Since 11 Oct 2026 a flagged post is no longer left in the run log: it waits in the dashboard's **To check** segment (section 12). A flagged row still needs your eyes before it becomes a sheet entry; an unflagged Risky or Unacceptable is not thereby proven true — it only means nothing in its own citation contradicted itself. Open the screenshot from the dashboard before treating any high-confidence verdict as settled, flagged or not.

### Checking a reviewer before you trust it

A model that agrees with Haiku on five compliant posts has proved nothing — compliant posts are easy and everything agrees on them. What tells you whether a reviewer is safe to run is where it *disagrees*, and whether you side with it.

Run it on your own computer: `python main.py --compare --brand "Name"` in `scraper/`. Every post is put to both reviewers — the same caption, the same screenshot, in the same run — and the summary prints the splits. (Ticking **compare** in Actions gives only the agreement count: that log is public.)

```
  --- reviewer comparison ---   anthropic:claude-haiku-4-5  vs  openai:kimi-k2.7
  10 post(s) reviewed by both; agreed on 9, split on 1
  raw agreement 90%  (agreement on compliant posts is cheap; the splits below are what matters)
    ! SPLIT  The Raw / Threads  https://www.threads.net/@theraw.skin/post/...
        anthropic:claude-haiku-4-5: Acceptable (0.95) -
        openai:kimi-k2.7: Risky (0.8) Superlative and comparative claims without substantiation
```

A comparison run never pushes — `--compare` forces `--dry-run`, because neither verdict has been adjudicated yet. It costs two reviews per post, so run it on one or two brands, not the whole list.

**Read the splits yourself and decide who was right.** That is the only measure of accuracy that means anything here, and the call is yours as the safety assessor — the two reviewers do not settle each other. A model that catches what the other missed is worth keeping; one that flags sale announcements as claims will bury you in false positives; one that clears a real Part 8 breach is disqualified regardless of how cheap it is.

### Knowing what it actually cost

Every run ends with a **reviewer spend** block in the log:

```
  --- reviewer spend ---
  calls         6   (claude-haiku-4-5x6)
  input tokens  4,100   (+41,000 cached read, 8,200 cache write)
  output tokens 9,300
  cost          USD 0.0930   (USD 0.0155 per reviewed post)
```

Set `usd_to_myr` in `scraper/config.yaml` to your card's rate and the line also shows RM. Left at
`0` it reports USD only, because a made-up exchange rate is worse than none. Posts that never
reach the model, because the regex pre-screen found nothing, cost zero and are not counted.

### The rules themselves

`scraper/npra_rules.py` holds the regex pre-screen and the rulebook handed to the reviewer, both citing Annex I Part 8 and Part 10. Changing these is my side. Tell me what NPRA changed and I update it.

---

## 6. The schedule

**The workflow runs by itself on two schedules** (GitHub reads cron as UTC only). **Run workflow** still works alongside them.

- **Daily brand sweep, 04:07 MYT** (Wan, 17 Nov 2026: *"set up the daily sweep schedule ... leave them daily run"*): `cron: '7 20 * * 0-4,6'`, i.e. 20:07 UTC the evening before, so it runs Sunday to Friday mornings (Saturday morning is skipped; Friday 23:30 has the full run). It sweeps **brand accounts only, oldest-swept first, at most 15 new posts per account per visit**, so every run carries on where the last one stopped: the brand list comes round about every 4 to 7 days, and an account that hit the cap is simply visited again. The person sweep is not part of it. If you want it faster, a second daily cron line with the same default is all it takes; to change the time, change that one line and the same string in the three `IN_*` defaults (a test checks they match).
- **Weekly full run, Friday 23:30 MYT** (Wan, 6 Nov 2026: *"kkm complaints make it auto run"*): `cron: '30 15 * * 5'`, every target type as before.

- **Skintific watch** (Wan, 4 Dec 2026: *"weekly hashtag, daily ads, target partnership ads"*, then *"skintific ads run weekly to save apify"*), a small workflow of its own (`skintific-watch.yml`) that only **starts** the scraper with the inputs of section 7's *"One brand, from everybody but its own pages"*:
  - **every Monday, 12:41 MYT** (`cron: '41 4 * * 1'`): Skintific advertisements in Malaysia from Meta's Ad Library. No login and no Apify cost (Wan, 4 Dec 2026: *"skintific ads run weekly to save apify"*; the search itself is free, so for a daily one again change that cron to `'41 4 * * *'` and the `WHICH` line to match). Partnership advertisements are kept and filed under the creator; the official page's own are skipped.
  - **every Monday, 13:17 MYT** (`cron: '17 5 * * 1'`): the Instagram hashtag review through Apify, Malaysian posts only. About US$0.003 a post, roughly US$0.5 a run, so weekly fits Apify's free US$10 a month and daily would not.
  - These runs have their own queue (`kkm-no-login`): they use no login, so they neither wait for a sweep nor take its waiting place. To watch another brand or change the hashtags, edit the `env` block in `skintific-watch.yml`. To pause it: Actions → Skintific watch → ⋯ → Disable workflow.

A scheduled run has no inputs, so the Friday run is exactly the run you get by pressing Run workflow and changing nothing (the daily run sets its own three defaults, above): live (not a dry run), every target type, offset 0, the LLM reviewer on. It stops starting new targets at `run.max_run_minutes` in `config.yaml` and lists what it did not reach; with the Reviewed ledger, posts already judged are skipped next time.

- **One run at a time.** The workflow's concurrency group means a scheduled run and a manual run never overlap, so the sheet is never written by two runs at once. A run that arrives while one is going waits for it (GitHub keeps one waiting run; a newer waiting run replaces an older waiting one, never the one running).
- **Change the time**: edit the cron line. Subtract 8 hours from the Malaysian time you want.
- **Skip a week**: Actions → KKM complaint scraper → ⋯ → Disable workflow, then Enable it afterwards.
- **If it fails**, the run page carries a red error. *Apps Script unreachable* means the /exec URL answered with a web page instead of data, usually a stale deployment (Deploy → Manage deployments → New version; see section 8's table). *Complaints not filed* means findings were made but did not reach the sheet: those posts stay out of the ledger, so the next run judges and files them again.
- **Dormancy**: GitHub pauses schedules in a repository with no commits for 60 days. Any push, or one manual run, re-arms it.

**Why there was no cron from 19 Sep to 6 Nov 2026.** The sweep was then driven by the **KKM weekly cosmetic ads sweep** routine, which dispatched the workflow in batches (`only_type=brand`, then `only_type=person` until nothing was unreached). A cron beside it fired a second, unbatched run that competed for the same runner: run `35381137970` held it for 2h 42m, re-walked 51 already-judged targets and filed nothing while the batch with real work sat queued. That chain is paused now. **If it is ever re-enabled, take the cron out first**: one driver per job, never two.

---

## 7. Running on demand

GitHub → repo → **Actions** → *KKM complaint scraper* → **Run workflow**.

| Input | Use |
|---|---|
| `dry_run` | Tick to scrape and review but write nothing to the sheet. The log gives the counts; to read the verdicts, do the dry run on your own computer. |
| `brand` | One brand only, exact name from the `Targets` tab |
| `platform` | `Instagram`, `Facebook` or `Threads` |

Running twice never duplicates rows. Dedupe is by post URL, normalised so tracking parameters do not fool it.

### One brand, from everybody but its own pages (4 Dec 2026)

Wan: *"fokus all skintific ads only for malaysia, exclude their official platform, target if any doctor talk about skintific"*. Two inputs of the same workflow find posts **about** a brand that are **not** on the brand's own pages. Neither needs a login of ours.

| What | Inputs | What it reads |
|---|---|---|
| **Advertisements in Malaysia** | `ad_keyword` = `skintific`, `exclude_owner` = `skintific` | Meta's Ad Library, searched by keyword and limited to Malaysia: every running advertisement that carries the word, from any advertiser (a reseller, a clinic, a doctor's page). The Library's own country filter is the Malaysia filter. An advertiser whose name or page handle carries the `exclude_owner` word is the official page and is skipped. |
| **Instagram posts** | `hashtag` = `skintificmy skintificmalaysia`, `malaysia` = `strict`, `exclude_owner` = `skintific`, `focus` = `skintific`, `since` = `2026-01-01` | The posts Instagram lists under those hashtags, from anybody, read through Apify with no login. On GitHub the saved login is never used for hashtags: a hashtag Apify does not serve is reported and waits for the next run. `strict` keeps only posts that show a Malaysian signal; an account already in the Targets tab is kept whatever its caption says. |

Each row's Brand is the account or advertiser that posted. **A doctor is judged as a doctor**: when the posting account (Instagram) or the advertiser's page (Facebook) is a row in the Targets tab, the reviewer is told that row's Type, so the professional-endorsement test (Annex I Part 10 s.4.1) is applied to a doctor, pharmacist or clinic and not to "an unknown promoter". Add a doctor to Targets and the next run treats them so.

Both kinds of run are titled *"… (no login)"* (*KKM ads keyword - …*, *KKM hashtags - …*). The login rest guard does not hold them back and does not count their minutes against the saved login, because they present no login to anybody.

**Partnership advertisements.** Meta shows a creator's post that the brand pays to boost as *"creator with Skintific -Malaysia"*. That is the creator speaking, not the official page, so it is kept, named after the creator and judged as a person promoting the product. *"… with Skintific TWN"* is the Taiwan page's partnership and is dropped as not Malaysian, as is an advertisement whose own words show another country. Only advertisements run by the official page alone are skipped as official. `max_open` caps the new advertisements (default 60) or posts per hashtag (default 40) read in one run; the rest wait for the next run.

**From your own PC** instead, in the `scraper` folder: `run_windows.bat --dry-run`, or `run_windows.bat` for a live run. Your home connection is treated more kindly by Instagram than GitHub's servers are, so this is the more reliable route if datacenter blocks persist.

---

## 8. Troubleshooting

Open the run: GitHub → **Actions** → click the run. The summary at the end of the *Run scraper* step has one line per account and platform, then the counts.

**The log names nobody** (26 Dec 2026). A run uploads nothing, an account reads as `account 12` (the same number all through one run, a different one in the next), links read `[link]`, and no line joins a post to a verdict or a reason. Nothing you need is lost:

| You want | Where it is |
|---|---|
| Findings, with caption, reason and screenshot | Complaints tab / dashboard |
| Posts held for your eyes | **To check** (Held tab) |
| Every post judged, with its verdict | `Reviewed` tab of the sheet (no reason is kept for an Acceptable post) |
| What happened to one account, or the handle to correct | Targets panel, last-sweep note |
| The full report, a dry run's verdicts, a reviewer comparison, a picture of an empty profile | Run it on your own computer: `python main.py ...` in `scraper/` prints everything and writes `out/` |

What you type in the *Run workflow* form (a brand, a hashtag) shows on the run page: GitHub prints it, so do not type a name there that should stay private.

| Log says | Cause | Fix |
|---|---|---|
| `login wall` | Session expired or that platform was not logged in during recording | Section 4 |
| `N active ad(s) in the Ad Library` (Facebook) | Working as intended: Facebook is read through Meta's Ad Library, with no login (section 2) | Nothing. `0 active ad(s)` means the page is running no advertisement in Malaysia today |
| `the Ad Library opened but showed no list` or `the Ad Library asked for a login` | Meta changed the page, or slowed the runner down for a while | Run **Actions → Facebook login probe**; if it repeats, tell me and I adjust the reader |
| Status strip pill says `old` while a sweep is running | The status probe does not test while a sweep or an account check is using the login; it republishes the last real result with its own time, and a result older than 14 hours reads `old` | Nothing; it tests again when the login is free |
| `Instagram ended the saved login. From here each account's newest posts are read through its public embed` | Instagram ended the login; the sweep carries on with the six newest posts of each account (section 2, *Instagram and Threads without a login*) | Record the session again (section 4) when you want older posts read too |
| `Instagram signed the recorded session out - not swept`, and the run ends red | Instagram ended the recorded session itself, even though its cookies had not expired (14 Nov 2026: 342 days were left). A signed-out grid shows only its newest 12 posts, so the run refuses to sweep Instagram rather than report `posts=12 ok` for every account. Facebook and Threads in the same run carry on | Record the session again (section 4). Nothing was lost: the Instagram targets are listed as not reached and the next run walks them |
| `N link(s) name another account in the URL; not opened` | Working as intended (14 Nov 2026). A collab or shared post keeps its real owner in its link (`/<owner>/p/<id>/`), so it is skipped without being opened. Before this, such posts were opened on every pass and never remembered: about a third of a sweep's time | Nothing. If most of a grid belongs to one other account, the summary still says so, and that account may be worth its own Targets row |
| `login wall on post page - not reviewed` | The platform served its gate instead of the post. The post is **not** reviewed and the run counts it as an error, so it will never be recorded as compliant | Refresh the session (section 4). Until then that post is unseen, not clean |
| `no post links found — profile not available` | Handle wrong, or the platform is blocking the runner | Check the handle in your browser (section 2); if it loads for you, run from your PC instead (section 7) |
| `no post links found — platform soft-block` | Too much traffic from that address | Wait a few hours, or run from your PC |
| `the page's id could not be read from its public page` | Facebook handle wrong, or the page is gone | Open `facebook.com/<handle>` in your browser; correct the handle, or put the page's numeric ID in the Facebook column |
| Instagram fails from GitHub but works in your browser | Instagram blocks datacenter addresses | Run from your own PC (section 7); GitHub cannot fix this |
| A row's Post URL is on an account you didn't configure (e.g. a global/US handle you never set) | Instagram's profile page can surface "Suggested for you" or related-account content; the scraper now checks the actual poster of each post against the Targets handle and skips a mismatch, but a row filed before that check went in is real content from the wrong account | Dismiss the row — it is not the Malaysian brand's own post |
| `posted <date>, outside on/after 2025-09-01` | Working as intended | Widen `min_post_date` if you want older posts |
| `already in sheet` | Working as intended | Nothing |
| A Targets handle cell held a full profile URL and the run log showed a doubled address (`instagram.com/https://www.instagram.com/...`) | Fixed 16 Sep 2026: `sanitizeHandle_()` now strips a pasted URL down to the handle before the scraper ever sees it | Nothing to do — paste bare handles or full URLs, both work now |
| `different account: post is by @X, not @Y` | The configured handle isn't the account actually posting anymore (brand changed handles, or it was never right) | Find the real @handle in your browser and update the Targets cell |
| `Failed to launch chromium because executable doesn't exist at # optional: …` | A `.env` line has a comment after the value, and the comment was read as the value | Put comments on their own line. Blank means "not set". |
| `PW_STORAGE_STATE_B64 invalid … codec can't decode` | Same cause as above | Same fix; leave it blank on Windows and keep `storage_state.json` beside `main.py` |
| `No time zone found with key Asia/Kuala_Lumpur` (Windows) | The `tzdata` package is missing from `.venv` | In the scraper folder: `.venv\Scripts\activate` then `pip install tzdata`, or re-run `setup_windows.bat` |
| `LLM review failed … falling back to rules` | API key missing, out of credit, or a transient error | Check credit at console.anthropic.com; the run still completes on the regex rules alone |
| Dashboard says `Unauthorised` | Wrong dashboard key, or Apps Script not redeployed after a code change | Re-enter the key; in Apps Script, Deploy → Manage deployments → New version |
| Dashboard says non-JSON response | Apps Script deployment is old or not set to *Anyone* | Redeploy as Web app, Execute as Me, Access Anyone |
| `webhook did not return JSON (200): the deployment is asking for a Google sign-in…` | The run now reads the page Apps Script served and names the cause; the message carries the fix | Follow what the message says — it is one of the five causes below |
| `APPS_SCRIPT_WEBHOOK_URL does not look like a deployed Web app URL` | The secret holds an editor, `/dev` or shortened URL | Deploy → Manage deployments → copy the **Web app** URL; it ends in `/exec` |
| `browser session has expired (N cookies, none still valid)` | The recorded login is dead; every profile will hit a wall and report 0 posts | Re-record it, section 4 |
| `browser session for instagram.com expires in 2.3 day(s)` | Working as intended — early warning | Re-record before it lapses |
| `browser session carries no dated cookie for instagram.com` (or `threads`) | That platform was not logged in when the session was recorded | Re-record with Instagram and Threads signed in (Facebook is not needed) |

### When the reviewer never sees the screenshot at all

Found 18 Sep 2026 on the first big doctor sweep. Every Instagram post came back:

```
kimi-k2.7 rejected json_schema (Error code: 413 - {'error': 'Request body exceeds the 1 MiB limit for kimi-k2.7.'})
kimi-k2.7 rejected json_object (Error code: 413 - ...)
kimi-k2.7 rejected plain request (Error code: 413 - ...)
kimi-k2.7 would not take the screenshot; judged on the caption alone, so claims made on the artwork were not seen
```

Instagram's fallback frame is 1280×1687. As a PNG that is several megabytes once base64-encoded, and the gateway caps a request body at 1 MiB. Every attempt was refused, the no-image retry succeeded, and a whole sweep of doctor and KOL posts was judged on captions with the artwork unseen — which is exactly where the claims usually are.

The screenshot is now shrunk to fit before it is sent: if the encoded image is over the budget it is converted to JPEG and halved in width until it fits, down to a floor of 640px. Below that the text on the artwork stops being readable, so the image is dropped and the caption-only warning stands rather than sending something illegible. The log says what happened:

```
screenshot shrunk for the reviewer: 1280x1687 PNG 8449KB -> 640x844 JPEG 268KB
```

`LLM_MAX_IMAGE_BYTES` sets the budget (default 600000, comfortably inside a 1 MiB body with the prompt alongside). Lower it if a gateway is stricter.

**If you see `would not take the screenshot` in a run, that run's verdicts are caption-only.** Treat them as a partial review, not a clean bill of health.

### A verdict is only worth what the screenshot showed

Found 17 Sep 2026, on The Raw's Facebook posts. Facebook served a *"Continue as <name>"* interstitial — no password box, the post URL unchanged — so the old wall check, which looked for a password field or a `/login` address, saw nothing wrong. The gate was screenshotted and sent for review. The reviewer answered honestly: there is no cosmetic claim on a login page, so **Acceptable**. Four Facebook posts passed without anyone, human or model, ever seeing them.

Two things changed:

- The wall check no longer relies on a password box. It reads the page text for a platform's gate wording, but only when the post itself is absent from the page, so a dismissible login prompt floating over a readable post still counts as readable.
- A post behind a wall is now marked `blocked`: it never reaches the reviewer, and it is counted in the run's **errors**, not quietly among the skips. A platform we cannot see is a gap in the sweep, not a pass.

A run on your own computer still saves the screenshot, so you can see for yourself what the page showed.

### Why a verdict used to move between runs

Found 17 Sep 2026. The same Threads post came back **Risky (0.80)** at 14:48 and **Acceptable (0.95)** at 15:42, same model, same settings. The model was not the problem — the picture was.

A post page renders the thread around the post: reposts, replies, suggested content. That changes between loads. The screenshot captured the viewport, so each run handed the reviewer a slightly different image, and one run read a neighbouring perfume promotion and judged The Raw on it.

The screenshot is now taken of the post's own container (`article` on Instagram, `[role='article']` on Facebook, the pressable container on Threads), falling back to the viewport only when none of them is found. A very long thread is clipped to 2,400px from the top of the post rather than captured whole. The run log says which it used:

```
[The Raw/Threads] screenshot: post element div[data-pressable-container='true'] (700x900)
[The Raw/Facebook] screenshot: viewport (no post element matched)
```

The container is matched by the post's own id, read off the URL we asked for — `DdYbeTBlLb7` on Threads, the `/p/` code on Instagram, the `pfbid` on Facebook. A Threads page renders the whole thread as pressable containers, and taking the first one meant one URL came back describing three different captions across three runs: it was framing whichever post rendered first, not the one we came for.

So the log now says how sure it is:

```
[The Raw/Threads] screenshot: post element div[data-pressable-container='true'] anchored to DdYbeTBlLb7 (638x551)
[The Raw/Instagram] screenshot: post element main[role='main'] (could not anchor to Bw4wNC4Bj_l) (1280x1686)
[The Raw/Facebook] screenshot: viewport (no post element matched)
```

- **anchored to `<id>`** — the frame provably holds the post being reviewed. Trust the verdict.
- **could not anchor** — the frame is the page's main column: it contains the right post, plus its neighbours. The verdict is about the right post but may be coloured by what sits beside it.
- **viewport** — the old behaviour, and the selector for that platform needs updating.

When a post id is known, an unanchored narrow container is never used: framing a different account's post and filing the verdict under this URL is worse than including a neighbour.

### When the webhook returns a web page instead of JSON

Apps Script answers a misconfigured deployment with HTML, and the run used to die on it thirteen seconds in with `Expecting value: line 1 column 1 (char 0)` — true, and useless. The run now reads that page and names which of these it is:

| What the page says | What it means | The fix |
|---|---|---|
| Sign-in page, or redirected to `accounts.google.com` | Access is not *Anyone* | Deploy → Manage deployments → edit → **Who has access: Anyone** |
| "Sorry, unable to open the file" / "Page not found" | The `/exec` URL no longer resolves to a deployment | Deploy → Manage deployments → copy the current **Web app URL** into `APPS_SCRIPT_WEBHOOK_URL` |
| "Script function not found" | Not deployed as a Web app | Deploy → **New deployment** → type **Web app** |
| "Authorization is required" | Scopes changed and the script was never re-authorised | Open the script, run any function once, accept the permissions |
| Any other HTML | The deployment is stale | Deploy → Manage deployments → **New version** |

The URL itself is also checked at startup: it should look like `https://script.google.com/macros/s/<id>/exec`. A `/dev` URL, an editor URL or a shortened link warns before the run spends fifteen minutes scraping.

**Nothing found is a normal result.** Most weeks compliant brands produce nothing. An empty run with all profiles reporting `ok` means the system worked.

---

### Check now: refreshing the platform pills (4 Dec 2026)

Wan: *"add button to refresh platform"*. The pills in the header come from a file GitHub writes after each *TikTok auto discovery* run (three a day) and once a day by itself (GitHub starts scheduled runs late, so a check can be many hours old). **⟳ Check now**, at the end of the strip, does three things:

1. re-reads the published check at once;
2. asks the backend to start a new check on GitHub (the *Platform status* workflow), at most once every 5 minutes;
3. waits, and changes the pills by itself when the new check lands (about 5 minutes; it gives up waiting after 12 and says so).

**One-time setup, about 3 minutes.** A static page cannot start a GitHub workflow, so the backend does it with a token it keeps:

1. Paste the new **`Code.gs`** over the old one → Deploy → Manage deployments → pencil → New version → Deploy.
2. On GitHub: the **Create one ↗** link beside the token box opens the form already filled in (name, one-year expiry, **Actions: Read and write**). Pick **Only select repositories** → `kkm-complaints`, then **Generate token** and copy it (`github_pat_…`). By hand it is Settings → Developer settings → Fine-grained tokens → Generate new token, with that one permission and nothing else.
3. On the dashboard press **⟳ Check now**. It says no token is saved and shows a box: paste the token, **Save token**. The backend tries the token against the workflow first; a token that cannot see it is refused there and then. The check starts at once.

The token is stored in the script's properties (`GITHUB_DISPATCH_TOKEN`), like the reviewer key. The page never gets it back, and it can do one thing: start workflows of that one repository. To remove it, save an empty box, or delete the property. Until the setup is done the button still re-reads the published check and links to the workflow's own **Run workflow** button on GitHub.

| The button says | Meaning |
|---|---|
| *A new check has started on GitHub* | Wait about 5 minutes; the pills change by themselves |
| *A check was already started N min ago* | It is waiting for that one; a second is not started inside 5 minutes |
| *The backend needs the new Code.gs* | Step 1 above has not been done |
| *No GitHub token is saved yet* | Step 2 and 3 above |
| *GitHub refused the saved token…* | The token expired, was revoked, or lacks **Actions: Read and write** on this repository: save a new one in the box |
| *The new check has not landed yet* | GitHub was slow to start the run; the pills still update when it finishes |

A pill that says `old` while a sweep is running is not a fault: the check does not test Instagram and Threads while a sweep is using the login, and republishes their last real result.

### Clicks show at once (27 Nov 2026)

**What was slow, measured with 8,600 complaints.** Two things, and they added up:

| What | Before | Now |
|---|---|---|
| A filter chip, a tile, Refresh | The page rebuilt all 8,600 rows twice (table and phone cards): about 3 seconds frozen on a fast computer, far longer on a phone | 100 rows are drawn; the next 100 arrive as you scroll, or with **Show more**. About 0.05 s |
| A status button | Waited for the backend, which read every cell of the sheet to recount the tiles, while holding the lock the scraper also needs | The badge, the list row and the tiles change at once; the change is sent behind it |
| Opening a New complaint | One backend call, then two more reads of the whole list | One backend call; In-Progress shows at once |

**If the backend refuses a change**, the page puts the old status back and says `Status NOT changed (still …)`. A change is never shown as done and then silently lost; closing the tab while one is still being sent asks first.

**Two halves.** The page half is live by itself. The backend half (`Code.gs`: a status change no longer recounts the sheet; `list` reads the sheet once instead of twice, `bootstrap` once instead of three times) needs the usual one-time step: re-paste `Code.gs`, then **Deploy → Manage deployments → New version**. Until then the page is already fast to react; only the background save and the first load stay as slow as before.

**Printing** still prints every matching row: the full list is drawn for the print and the short window comes back after it.

## 9. Keys and access

| Name | Where it lives | What it is |
|---|---|---|
| `DASHBOARD_KEY` | Apps Script → Project Settings → Script properties | Opens the dashboard. Paste once per browser. |
| `API_TOKEN` | Same place | Lets the scraper write to the sheet. Rotate from the sheet's *KKM Complaints* menu. |
| `APPS_SCRIPT_WEBHOOK_URL` | GitHub secret | Your `/exec` address |
| `APPS_SCRIPT_API_TOKEN` | GitHub secret | Copy of `API_TOKEN` |
| `ANTHROPIC_API_KEY` | GitHub secret | Billing at console.anthropic.com |
| `PW_STORAGE_STATE_B64` | GitHub secret | The recorded browser session |

The dashboard key is not a password to an account. It gates the page; the sheet itself is protected by your Google login.

**This guide, on the dashboard itself**: click **FAQ** in the dashboard header, or open the Apps Script `/exec` URL with `?view=guide`. It asks for a passcode: `GUIDE_PASSCODE` in Script properties, falling back to `DASHBOARD_KEY` when that is not set. Typed once per browser, then remembered.

A Google-account check is not possible on that route. A web app deployed *Execute as Me / Access Anyone* is never told who is viewing — `Session.getActiveUser().getEmail()` comes back empty for everyone, including you — so a passcode is the gate that actually works.

---

## 10. What this system does not do

Being clear about this matters for how you use the output.

- **It screens, it does not decide.** Every row is a first-pass reading. The regulatory verdict and the decision to file are yours.
- **It reads what is public.** It does not log into brand accounts, read private posts, or touch anything behind a paywall.
- **It cannot verify a notification number.** QUEST3+ has no API here. That lookup is manual, by design, because a wrong NOT number in a complaint is worse than a blank one.
- **It does not judge ingredients.** Annex II to VII questions need the live PDFs, which change often. This system covers Part 8 claims and Part 10 presentation only.
- **It does not submit to KKM.** It can fill the form for you (*Filling the KKM form automatically*, section 1), but the Submit is yours. Nothing is sent to a regulator automatically, and that is deliberate.

### Routing a complaint that is not for the KKM cosmetic form

Not everything the scraper finds is a cosmetic. Botulinum toxin and fillers, lasers and devices, clinic packages, supplements and medicinal claims belong to other regulators. The drawer's **Jenis Aduan** list carries a route for each (3 Oct 2026, Wan; widened to twelve routes on 9 Oct 2026 — see section 11). Picking one swaps the *Isi borang KKM* panel for that route's own panel: its agency and instrument, the cases that belong there, a checklist, and **that route's form or portal link**. A pre-fill template with `{Column}` placeholders fills itself the way the KKM one does; any other link just opens. A link saved here goes to Script Properties (`ROUTE_FORMS`), so it appears in every browser. The route catalogue lives in `Code.gs` (`ROUTES`) and nowhere else; the Deskripsi Aduan written for a non-cosmetic route cites that route's instrument, not Annex I. No existing row was changed.

## 11. Overview, routes and exports

Added 9 Oct 2026 (Wan: *"Add routes and all the cases related so later easy for me to setup the form to complaint similar like cosmetic advertisements. Add home dashboard to see overall status, add features can export to docs, pdf, csv when needed. Make sure the system compatible for mobile, tablet, desktop version, including special version such as samsung"*).

### The three views

The dashboard now opens on **Overview**; **Complaints** is the queue you had before; **Routes** is the catalogue. On a tablet or desktop they are tabs under the header; on a phone they are the bottom bar, with **TikTok** as its fourth button. The address bar remembers the view (`#home`, `#list`, `#routes`), so a bookmark can open straight on the queue.

**Overview** reads every row in the sheet, archive included, through the backend's `summary` action — not the rows the page holds, which are capped at 2,000 and leave the archive out. It shows: the six status tiles (Open, New, In-Progress, Complete = filed and awaiting a reply, Replied = archived, Dismissed), the total, last-7-days and last-30-days counts, the median days from detection to filing, the oldest untouched New; complaints per month for the last twelve months; the funnel detected → filed → replied; and bar lists by status, route, platform, account, violation type and source. Click a tile or a bar and the queue opens already filtered. Below the charts, **How they connect** is the map of the moving parts — one row per runner, with its trigger: the sweep (GitHub cron: nightly brand sweep 04:07 MYT plus the Friday 23:30 MYT full run, or Run workflow), the TikTok link review (its cron is set but GitHub does not fire it, so it is polled by hand — shown red for that reason), the Pages deploy, the Apps Script web app, and your own Submit. Against an Apps Script that has not been redeployed, the Overview falls back to the loaded rows and says so in its subtitle.

### Routes — the catalogue

One card per route, twelve in all, in two groups. **KKM**: Iklan Kosmetik and Kualiti Kosmetik (NPRA, the KKM Google Form), Ubat / Suplemen (BPF — Lembaga Iklan Ubat, Akta 290), MDA - Peranti Perubatan (Akta 737 and the 2019 Advertising Regulations), Amalan Perubatan (CKAPS under Akta 586 s.108, MMC for conduct), Makanan (BKKM, Akta 281 s.17 and reg 18(6)), Perubatan Tradisional & Komplementari (BPTK, Akta 775), Produk Merokok / Vape (Akta 852 ss.7–10). **Other**: Halal (JAKIM for the logo and certificate, KPDN for prosecution under the two 2011 Orders), Pengguna / Perihal Dagangan (KPDN, Akta 730 and Akta 599), Kandungan Dalam Talian (MCMC, Akta 588 — the route for a takedown, and where the Communications Minister said online health-ad complaints go from 19 Sep 2026), Lain-lain. (An ASA / MCAP route was drafted and dropped the same day on Wan's word: irrelevant for Malaysia.)

Each card carries: the agency as it names itself; the instrument the complaint rests on (also the one sentence the Deskripsi uses as its legal basis); the **cases** that belong on that route — the triage list, so a HIFU device, a milk-booster drink or a fake halal logo each has a home; the **reference asked for** (NOT for a cosmetic, KKLIU / MAL for a health product, the MDA registration for a device, the SPHM number for halal, and so on — it lives in the same *Nombor Notifikasi* column, relabelled); the **fields the form needs**, in the order the agency asks; the live count of complaints on the route (total, open, filed, replied — click one to open the queue filtered); and the **channel**: the agency's own complaint portal, with a badge saying what it did when it was checked on 9 Oct 2026 — *portal answered* (SisPAA KKM `moh.spab.gov.my`, myCKAPS, MDA FEMES, E-Aduan JAKIM on `islam.spab.gov.my`, MCMC `aduan.mcmc.gov.my`), *portal down at check* (KPDN e-Aduan: 503 from this session, timeout from a sandbox and from a GitHub runner, 9 Oct 2026; possibly fenced to Malaysian addresses, so open it from your own browser; the automatic re-check ran eleven times from 9 to 11 Oct 2026 without an answer and was stopped on Wan's word: *"ignore kpdn e-aduan"*). Phone numbers and e-mails from news reports are marked as such. **Re-check a channel before trusting it**: portals move, and a badge is a fact about one day.

**Setting up a form for a route** is the same as the KKM one. Paste the agency's link under *Form for this route* and press **Save link**: it is kept in Script Properties, so every browser sees it (an old backend keeps it in that browser only, and the card says which). A Google Form pre-fill template with `{Column}` placeholders — built with `kkm-form-helper.html` on that form, exactly as for KKM — fills itself from the drawer, after the route's checklist passes; a SisPAA or FEMES link, which is a sign-in web app and cannot be pre-filled, just opens, and **Copy complaint pack** puts every field the form needs, labelled and in the form's order, on the clipboard to paste across. **Rewrite for this route** in the drawer redrafts the Deskripsi Aduan with that route's heading and legal basis (it replaces the text in the box only; nothing is stored until you press Save).

### Exports

**Export ▾** in the header (the ⋯ menu on a phone) exports the **current filter** of the queue — status, brand, platform, route, search: **CSV** (every column, full text, UTF-8 with BOM so Excel reads it; the backend pages 500 rows at a time, so a 2,000-row register is fine), **PDF register**, **Word register** (.docx) and **Google Doc register**. The three documents are built by the Apps Script as a Google Doc in Drive › *KKM Complaint Exports* — a status roll-up, then one table row per complaint — and the PDF and Word copies are converted from it, so the Doc stays as a record of what was exported and when. With no status filter the register includes the replied (archived) rows. **Print / Save as PDF** prints the view on screen through the browser; Samsung Internet and Chrome on a phone offer *Save as PDF* in that dialogue.

In the drawer, **Dossier** (PDF, Word, Google Doc) exports one complaint with every field — route, agency, instrument, product, reference, claim, reason, Deskripsi, extracted text, filing details — and the screenshot embedded when Drive lets the script read it. That is the file to attach to a submission or send to a client.

Exports need the Google Docs permission. After pasting the new `Code.gs` and `appsscript.json`, open the Apps Script editor, run any function once (e.g. `setup`) and accept the new scope, then publish a new version; until then an export answers with that instruction.

### Phones, tablets, Samsung

The page lays itself out for any width: on a phone the queue is a list of cards instead of a table, the drawer and the modals fill the screen, the header's actions collapse into ⋯, and the views sit in a bottom bar padded for the home-indicator area. Targets are at least 44 px tall. The page declares `color-scheme: light dark` and carries its own dark theme, so Samsung Internet's *Dark mode* and Chrome's auto-dark use it instead of inverting the page themselves. Heights use `dvh`, so Samsung's and Chrome's collapsing address bar does not leave a gap under the drawer. Copy buttons fall back to the older clipboard route where a WebView refuses the new one. A `manifest.webmanifest` and icon let *Add to Home screen* install it as an app on Android (Samsung Internet and Chrome) and iOS; it opens on the Overview.

Tested on 9 Oct 2026 against a mocked backend at 360 × 800 (phone), 412 × 915 in dark mode (Samsung Galaxy size), 768 × 1024 (tablet) and 1440 × 900 (desktop): no horizontal overflow on any view, every flow (views, filters, drawer, route switch, Deskripsi rewrite, dossier PDF, CSV export, saving a route link, the TikTok modal, deep links) without a console error. The visual check on your own devices is still worth a minute.

## 12. Own brand and To check (11 Oct 2026)

Wan, 11 Oct 2026: *"for own brand, like skintific, lumixpert, facerinna, bodibreze, nextprime do separate another segment - make sure got dismissed, action taken button"* and *"for held post and to check by eye, do put different segment, so I can check and process further - dismiss, put to another route or as cosmetic ads"*. Two new views sit beside Overview, Complaints and Routes (tabs on a tablet or desktop, the bottom bar on a phone, each with a count): `#own` and `#check`.

### Own brand

A row is an **own-brand row** when its *Brand*, *Nama Kosmetik*, *Violation Reason*, *Remarks* or *Post URL* names Lumixpert, Facerinna (or Facerina), Bodibreze, Nextprime or Valorith (**Skintific was taken off this list on 2 Nov 2026**, Wan: *"allow me to report skintific video as well"*: a post naming Skintific is an ordinary complaint again and can be filed) (`OWN_BRANDS` in `Code.gs`; add a brand there and nowhere else). The caption is deliberately **not** read: a post about another brand can mention one of these in passing, and that post is still a complaint. These rows leave the Complaints list and its counts and appear in **Own brand**, where each card shows which brand matched, the product, the reviewer's reasoning, the post and the screenshot, with:

- **Dismissed** — nothing to do. Status `Dismissed`, Remarks start `Dismissed (Wan, <date>): own brand, not for filing. |` (the same line as the rows dismissed by hand on 4 and 9 Oct).
- **Action taken** — you dealt with it. Status `Action taken` (new), Remarks start `Action taken (Wan, <date>): own brand. |`.
- **Not own brand** — the match was a mistake. The row is tagged `[not own brand]` in Remarks and returns to Complaints.
- **Reopen** — puts a handled row back to `New`.

The chips (To decide · Dismissed · Action taken · All) filter the list. A search in Complaints still reaches own-brand rows. Nothing about the scraper changed: it still files these rows (it has no own-brand rule, which is why `KKM-20261010-L18B` was filed); the segment is where they are handled. On 11 Oct 2026 the sheet held 29 rows naming one of the brands anywhere; 22 of them name one in a field this rule reads.

### To check

A post the reviewer called Unacceptable or Risky but whose reasoning quoted wording that is not in the captured caption (section 5, *When the reviewer cites wording that was never said*) is **not filed**. It used to live only in the run log. From the run that carries this change, the scraper parks it in a new **`Held`** tab of the sheet (`apps-script/Held.gs`, action `held_add`) with its whole record and screenshot, and **To check** lists it: the account, platform, verdict and confidence, the reason it was held, the reviewer's reasoning (**Full reason** shows it whole with the caption captured), and **Open post** to look at it. Then:

- **Dismiss** — the verdict was wrong or the post is fine. Nothing is filed. The post is already in the reviewed ledger, so it is not held again.
- **File as cosmetic ad** — added to Complaints as *Iklan Kosmetik*, exactly as the scraper would have filed it, Remarks noting that it was checked by you.
- **Route to…** — added to Complaints on the route you pick (MDA, MMC, Makanan, …), with the description rewritten for that route.

Filed and dismissed posts stay in the `Held` tab as history; only *to check* ones are listed. If the backend is not updated when a run holds a post, the run says so in its log and leaves the post out of the reviewed ledger, so the next run judges it again.

### Putting it live

1. Paste the new **`Code.gs`** over the old one, and the new **`Held.gs`** as a new file (+ → Script → name it `Held`).
2. Deploy → Manage deployments → pencil → New version → Deploy.
3. The dashboard page updates by itself from GitHub Pages. The first time **To check** or **Own brand** opens against an old backend it says what is missing instead of failing silently.

Optional: *KKM Complaints → Run setup / repair headers* refreshes the Status dropdown for every row so it lists `Action taken`; without it the button still works (it fixes the one cell it writes).

