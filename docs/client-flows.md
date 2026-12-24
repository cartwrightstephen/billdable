# Duracash client flows

For Stephen to review. Each chart shows what a contractor taps, screen by screen, to get one task done. Every screen name and button label is copied from the app code (`static/app.js`, `static/js/*.js`, `payer_page.py`, `domain/__init__.py`, `server.py`), last brought up to the code on Nov 6, 2026, after Round 1 of the Nov 5 audits, its independent hunt and its acceptance test; the file:line after a label is where it lives today (a bare `:N` is in the file named last before it). Read each chart from top to bottom. Diamonds are real branches the code takes. What isn't built and what is still to be decided are at the end, under Limits and open questions.

The demo company is Hartline Remodeling (`seed.py`), opened with **Look around a sample company** on the landing page (no account) or the login `owner@hartline.example` / `demo`. The demo can't send email, so some steps end at "Not sent: demo account". The wireframes in `docs/wireframes/` draw the screens as they stood after the final pass of Oct 29, with their words kept up to date; they don't show the Nov 3 overhaul's new cards and forms or Round 1's folds, so where they differ this file and the code are right. Every button and heading is in sentence case ("Progress pay app", "Record a payment"), with the company's own word for a pay app still put in. On a touch screen a page ends with one **What do these mean?** fold for the help on it, never one per card (`decorateHelp` static/js/app-core.js:108), and the progress form carries no explanatory paragraph (Round 1 acceptance, item 23).

Screen names used below (pages and tabs: `SECTIONS`, static/app.js:33-40; addresses: static/js/routes.js:9-32):

| Screen | Address |
|---|---|
| Dashboard: Overview (with Results folded on it), Calendar | `/dashboard` (`/dashboard/results` opens it with Results open), `/dashboard/calendar` |
| Jobs: Open jobs, New job record, Job history, Client playbook | `/jobs`, `/jobs/daily`, `/jobs/history`, `/jobs/clients` |
| Job page | `/jobs/<id>` |
| Communications: Inbox, Outbox | `/communications`, `/communications/outbox` |
| Import/Export: Import, Export | `/data/import`, `/data/export` |
| Money: Pay apps (with a Payments filter), Change orders, Unpaid, Closeout | `/money` (`/money/payments` opens it with Payments pressed), `/money/change-orders`, `/money/collections`, `/money/waivers` (`/money/retainage` opens it at Held back, still owed) |
| Pay app (with its supporting documents), Closeout documents, Change order and Waiver pages | `/money/pay-app/<job>/<id>`, `/money/packet/<job>/closeout`, `/money/change-order/<job>/<id>`, `/money/waiver/<job>` |
| Progress pay app (its own page, Nov 26) | `/money/new-pay-app/<job>` |
| Settings: Company, Team, My account (with Notifications), Billing, Activity log | `/settings/company` (`/settings` opens it), `/settings/team`, `/settings/account` (`/automations` opens it at Notifications), `/settings/billing`, `/settings/audit`; Helper answers, `/settings/helper-answers`, is a tab only for the Duracash team |
| The client's page for one pay app; the signing page for one change order | `/p/<link>`, `/s/<link>` (no sign-in; `payer_page.py`) |

The menu has six sections on a computer; on a phone it shows five and puts Import/Export under **More** (Stephen's Oct 29 review; Round 1 folded Automations into My account, item 19). The closed phone drawer is out of the Tab order (`inert`), and toasts sit at the bottom of the screen, off the tab row. The old addresses still open their page at its new one (`PATH_ALIASES`, static/js/routes.js): `/today...` the Dashboard's, `/inbox` and `/money/outbox` Communications, `/settings/playbook` the Client playbook, `/settings/help` My account (Help was emptied; **Show the setup checklist** and the account id are on My account), `/automations` My account at Notifications, `/dashboard/results` the Dashboard with Results open, `/money/payments` Pay apps with the Payments filter ("view#anchor" opens the page at that part). The in-app **←** button goes back to the page you came from and names it; opened from a link it goes to the page's own list, in that page's place, so the list's own **←** goes on up instead of back again (G3, D1; the tab's title is the page's own name, `pageTitle` static/app.js:77, D9; static/js/trail.js, `backButton` static/js/app-core.js:440, `up` in static/app.js).

On every page (Nov 26 walkthrough): the **?** that opens Ask Duracash sits at the lower left, at the foot of the menu beside the main pane, fixed, so it never covers a Save, Send or New button and doesn't move with the scroll bar or a Save bar (on a phone it stays in the top bar). The main buttons (Save, New job, New job record, Send) are at least 44 px tall at every width, and every control is on a touch screen or up to 1024 px wide (an iPad). A percent box shows its **%** inside the box at its right edge (retainage, usual retainage, % complete, overhead and profit, a lump-sum line's % done); a dollar box shows its **$** in the amount once typed ("$48,500.00"). Wherever an address is entered (New job, Edit job, Settings, Company), a ZIP from another state is asked about under the ZIP box ("ZIP 33909 is in Florida, not Georgia. Check the state or the ZIP.") as it is typed and whenever the form is drawn, a saved address or one filled from a contract included (`askZipState` static/js/forms.js, run on every form by `finishHtml` static/js/app-core.js); it doesn't stop a save, since a few ZIPs cross state lines. The pay app PDF is portrait US Letter: the continuation sheet in 7 pt Courier, its descriptions wrapped onto as many lines as they need (payapp_pdf.py).

The job page has no More menu. The **Next step** card holds one line and one main button, and every other action shows under it, grouped **Bill**, **Get paid** and **Close out** (`jobActionsHtml` static/js/views/job.js:237, `ACTION_GROUPS` static/js/jobs.js:544); on a phone they are one wrapping row without the group headings, every button still showing. A rare or destructive one (**Undo done**, **Delete draft**) is drawn smaller. The labels are **Progress pay app**, **New change order** and **Final pay app**, which takes the place of Mark done. The main button is picked in this order (`jobActions`, static/js/jobs.js:467): **Client agreed to the draft** while a draft is with the client; the blocker button (**Add N missing documents**, **Check N documents**, **Add or check N documents**, **Fix N things before sending** or **Get CO N signed**); **Review & send**; **Choose waiver and send**. Then, while a sent pay app is unpaid: **Send follow-up** once it is due, **Draft pay app**, **Record a payment**. Otherwise: **Draft pay app**, **Progress pay app**, **Open closeout documents**, **Finish job**, **Ask for retainage**, **Record retainage paid**. The Next step line names that button in the same words ("PA-OAK-02 for $9,000.00 to Sam is ready. Review & send."; `nextStep`, static/js/jobs.js:87, with `jobNextStep` static/js/jobs.js:537, Round 1 item 6), and `domain.today_rows` has the same sentences for the Dashboard. When the step is one this person's profile doesn't allow, there is no main button doing something else: the line adds which permission takes it ("Review & send takes the “Send pay apps” permission."), and a Member isn't told to use Final pay app. While something blocks the send, the line names the button and lists every blocker under it (J6). The buttons land on the document: a blocker button opens the pay app at the item, or the change order when that is all that blocks (`openSupportingDocs` static/js/views/paperwork.js:451); **Review & send** opens the pay app at the Review & send card; **Open closeout documents** opens that page at the first missing item.

**Final pay app** opens a card (**Anything to note? (optional)**, Period to, **Draft final pay app**), then a box that says the amount before anything changes, section 8. **Finish job** with closeout documents missing needs an override with a reason, section 13. Above the Next step card, **Where this job stands** shows the stage (Started, Work in progress with the percent billed, Pay app out, Approved, Paid, Work done, Retainage released, Finished) and the key dates: start date, anticipated end date, this and next month's pay app due day, last pay app sent, payment due, next follow-up, marked done, retainage asked and the next ask, finished (J7; `standingCardHtml` static/js/views/job.js:170, from the server's `job_stage` and `job_key_dates`, domain/jobinfo.py:175). A card above it says what the client's playbook is missing when that holds the job up (section 15). Further down the page are the Money card, the schedule of values (section 4), **Supporting documents for this job** (section 15), **Job records** (section 5, one row per file) and the job's log, **Activity** (`jobHistoryHtml` static/js/views/job.js:150). On a phone Money, Schedule of values, Supporting documents for this job, Job records and Activity start closed, each with a one-line summary ("1 line · 25% billed", "5 files · last Nov 5", "41 entries · last: Payment recorded Nov 5"); on a computer they start open, Money is a plain card with no fold arrow, and Money and Pay apps beside it are each as tall as their own content (Nov 26 walkthrough; `moneyCardHtml` static/js/views/job-money.js, `.detail-grid` align-items start), and a fold someone opens or closes stays that way (`foldOpen` static/js/views/job.js:34, `moreDetails`; Round 1 item 13). Activity shows the 5 latest, then **Show all** (`activity-all`). It has one entry per thing a person did: the app's own bookkeeping that came with it (a file put on a supporting document, the check's warning, the confirm, a suggestion from the job records, an import filed) folds under it as **Also: …** (`activityAlsoHtml` static/js/activity.js:6, server `_one_per_action` domain/__init__.py:2838; item 14), only when it is the same person's or the app's own within a few seconds: another person's never goes under it, and what can't be grouped (the app's own later, a person's own confirm) is an entry of its own, so nothing anyone did is left out (Round 1 hunt); Settings, Activity log keeps every row, with **Without the app's own entries** to leave those out (`?who=people`). Nobody sees a button their permission profile doesn't allow (send, waivers, retainage requests, record payments, delete a draft, pull back, finish, delete, accept short pay, Add more work, and with Round 1's **Change a job's contract, change orders and mark work done**, `manage_jobs`: Edit job, Final pay app (and the Inbox's **Mark (job) done and draft the pay app**), Undo done, Signed on paper, Withdraw and Bill now on a change order; `ACTION_PERM`, static/js/jobs.js:442, `JOB_ACTION_PERMS`, domain/profiles.py:54, refused on the server too); the built-in Member profile records payments, drafts, progress, conversations, records and documents, and Settings, Team can give it, or a profile of your own, more (section 16).

A company set to bill homeowners in draws (a setting from before Oct 29; How you bill is no longer on the Company page) reads Draw and Draws wherever this file says pay app (`termText`, static/js/terms.js; `domain.term_text`).

---

## 1. The whole life of a job

```mermaid
flowchart TD
    A["Landing page: 'Create account'"] --> B["Dashboard: 'Get your first pay app out' checklist"]
    B --> C["Jobs: 'New job': Existing client or New client, a complete client playbook, the schedule of values or one lump-sum line, then 'Save job'"]
    C --> F["New job record, the job's Job records card, or Import: contract, photos, tickets, time sheets, invoices, inspections"]
    F --> F2["Quantities on a job record or an imported file add to the job's field totals. No pay app changes yet"]
    F2 --> G{"Work finished?"}
    G -->|"Not yet"| H["Job page: 'Progress pay app': each line starts at its field total; 'Draft progress pay app'"]
    G -->|"Yes"| I["Job page: 'Final pay app', 'Draft final pay app', a box with the amount, confirm"]
    H --> J["Draft pay app made, with its supporting documents"]
    I --> J
    CO["Extra work: 'New change order', client signs"] -.-> J
    J --> K{"A document missing or waiting for a look, or a change order unsigned?"}
    K -->|"Yes"| L["Pay app page, Supporting documents: 'Take a photo', 'Choose file', 'Attach', 'I checked this file', or the 'I have this…' override with a reason"]
    L --> K
    K -->|"No"| M["Pay app page, 'Review & send': check the numbers, files and email, then 'Approve & send to' the client's email"]
    M --> N{"Paid?"}
    N -->|"Not yet"| O["'Send follow-up' once the client's days between follow-ups pass, or a conversation on New job record"]
    O --> N
    N -->|"Part paid"| P["'Record a payment'; 'Accept $X short pay…' if the rest won't come"]
    P --> N
    N -->|"Paid in full"| Q["'Choose waiver and send'"]
    Q --> R{"More work on this job?"}
    R -->|"Yes, next month"| G
    R -->|"No, job done"| S{"Money held back?"}
    S -->|"Yes"| T["'Ask for retainage', then 'Record retainage paid', then the release's waiver"]
    S -->|"No"| U
    T --> U["'Finish job' moves it to Job history"]
```

The money loop is the middle: draft, add the supporting documents, review, send, follow up, record the payment, send the waiver, then back to next month's progress. A job usually goes round it once a month. Each step shows up on the Dashboard as a row, and in the owners' daily email, so the contractor can run the loop from the Dashboard (section 14). Duracash emails clients and only texts the company's own team (section 18).

---

## 2. First day setup

**Goal:** create the company, confirm the email, and fill in the company details that print on every pay app. The screens are the wireframes `Landing`, `CheckEmail`, `FirstRun`, `NewJob` and `Settings`.

```mermaid
flowchart TD
    A["Landing page: 'Create your company' card, or 'Sign in' on a device that has signed in before"] --> A2{"Just looking?"}
    A2 -->|"Yes, and the server has the sample company"| DEMO["'Look around a sample company': the demo's Dashboard, no account"]
    A2 -->|"No"| B["Fill Your name, Company name (you can add it later), Email, Password"]
    B --> C["Tick 'I agree to the Terms of Service and the Privacy Policy.'"]
    C --> D["Tap 'Create account'"]
    D --> E{"Name, email, 10+ character password, box ticked?"}
    E -->|"No"| E1["Red note under that box; nothing typed is lost"]
    E1 --> B
    E -->|"Email already has an account"| E2["'Sign in instead' under the email"]
    E -->|"Yes"| F["Dashboard: 'Check your email' panel, 'Get your first pay app out' checklist"]
    F --> F1{"Did a link go out?"}
    F1 -->|"Yes"| G["Email: tap the confirmation link"]
    F1 -->|"No: mail not set up here"| F2["Panel reads 'Your email isn't confirmed yet' with the reason"]
    G --> H{"Link still good? 3 days"}
    H -->|"Yes"| I["Email confirmed: sending is open"]
    H -->|"No"| J["'Send the link again' on the panel or the banner"]
    J --> G
    F --> K["Checklist step 1: 'Company details'"]
    K --> L["Settings, Company: card 'Company details', cursor in Street address"]
    L --> M["Fill Company name, Phone, Street address, City, State, ZIP code, Contractor licence number; tap 'Save' at the bottom"]
    M --> N["Step 1 ticked; next: 'New job' (section 3)"]
    N --> O{"Office help?"}
    O -->|"Yes"| P0{"Your own email confirmed, or no mail on this server?"}
    P0 -->|"No"| P1["Settings, Team: Invite is off, with 'Confirm your own email address before inviting people.' and 'Send the link again'"]
    P1 --> G
    P0 -->|"Yes"| P["Settings, Team: 'Their email', 'Profile' (Owner, Member or one of your own), 'Invite'"]
    O -->|"No"| Q["Done: the checklist leads to the first job, its supporting documents and the first send"]
    P --> R{"Email confirmed and mail set up?"}
    R -->|"Yes"| S["Invite emailed, good once for 7 days"]
    R -->|"Not emailed"| T["Copy the link shown and send it yourself"]
    S --> Q
    T --> Q
```

Code: landing and sign-up card `renderLanding`, static/js/views/auth.js:45 (Sign in first when this browser has signed in, static/js/views/auth.js:11-17; the terms box static/js/views/auth.js:94); **Look around a sample company** static/js/views/auth.js:71 and `lookAround` static/js/views/auth.js:219, server `_p_demo`; "Check your email" panel `checkEmailHtml`, static/js/views/auth.js:375 (**Send the link again**, **Got it**); checklist `onboardingHtml`, static/js/views/today.js:191-235, its step 1 **Company details** opens Settings, Company at `#co-address`; Company page `companyView`, static/js/views/settings.js:204; **Save** `save-company` static/js/views/settings.js:736 (the details, the address in four boxes and the switches together, S1 and S3; the server checks each box, `update_company`); Team `teamCardHtml`, static/js/views/settings.js:83, **Invite** `team-invite` static/js/views/settings.js:651 (off, with the reason and **Send the link again**, while `inviteLocked` static/js/setup.js:41; the server still refuses, `_p_team_invite`). Two-step sign-in is on for every account (section 16).

**Taps from start to done:** about 5. Create account (1, after typing 3 boxes and the tick), the email link (1), Company details on the checklist (1, lands in the Street address box), Save (1), Invite (1, optional).

**What changed since Round 2:** Settings is four pages (Company, Team, My account, Billing) instead of one long Team & account page (R6-03); the checklist and Review & send name Settings, Company. Sign-up is limited to 5 an hour per network (R6-05). The Company page has **Sending and email** (who may send, the daily email) for owners.

**Where it could still be simpler:**
- Hiding the checklist is per person, so a teammate who joins later sees it until they hide it (it can be brought back from Settings, My account).

---

## 3. Add a job by hand

**Goal:** get a job, the client who pays it and its schedule of values into Duracash. A new job needs a complete client playbook: the client's name and type, who signs off, the billing email and a phone number. Clients can also be added on their own (section 15).

```mermaid
flowchart TD
    A["Jobs page or the Dashboard checklist: tap 'New job'"] --> IC{"Have the contract as a file or text?"}
    IC -->|"Yes"| IM["Open the fold 'Import contract' at the top ('Fill the boxes from a Word, PDF or text file'): 'Import contract' or 'Paste the contract's text', 'Read it': the boxes it finds fill in, each marked 'From the contract'"]
    IC -->|"No"| B
    IM -->|"A scanned PDF"| IS["'Couldn't read text from this file; fill the fields in by hand.'"]
    IM --> B
    IS --> B
    B["Card 'New job', required boxes first: Job name, Street address, City, State, ZIP, Contract amount, Retainage %"]
    B --> C{"'Existing client' or 'New client'? (no clients yet: New client)"}
    C -->|"Existing client"| C1["Pick from the list. A line shows the client's type, who signs off, email and phone, with 'Change in the Client playbook' (what you typed stays). Boxes appear only for what this client is missing"]
    C -->|"New client"| C2["Client name, Client type (starts on Choose…), Who signs off on your bills (starts empty), Email for pay apps, Phone"]
    C1 --> RT["Retainage % fills in with what the client usually holds: its 'Usual retainage %', else 10% for a general contractor, public agency or another subcontractor and 0% for an owner or homeowner. A figure you type stays, a 0 too"]
    C2 --> RT
    RT --> D["Then the optional boxes: Start date (today), Anticipated end date, Pay apps due by and Payment terms (a new client), Contract number, Assigned to (with a team), Notes (kept in the job records)"]
    D --> SV{"Fold 'Schedule of values' ('One lump-sum line for the contract amount'): open it and type lines?"}
    SV -->|"Yes"| SV1["Description, Qty, Unit, Unit rate $; 'Add line'. They must add up to the contract amount"]
    SV -->|"Leave it closed"| SV2["One lump-sum line for the contract amount is made"]
    SV1 --> E
    SV2 --> E["Tap 'Save job'"]
    E --> F{"Each box as the field rules say, the client complete?"}
    F -->|"No"| G["Red note under the box, for example 'Enter the email pay apps go to, like ap@builder.com.' Nothing is saved"]
    G --> B
    F -->|"An open job already has that name"| SJ["'You already have a job called (name).' with 'Open (name)' or 'Keep as a new job'. Nothing is saved yet"]
    SJ -->|"'Keep as a new job'"| H
    F -->|"Yes"| H{"Client name already known?"}
    H -->|"New client"| I["New client made with its type's default supporting documents list"]
    H -->|"Known client (same name, ignoring case)"| J["The client's settings are kept; what was asked for is saved to its playbook"]
    H -->|"Nearly the same as a saved one: 'ABC Builders Inc', 'abc builders, LLC'"| N["Under Client: 'Use ABC Builders' or 'Keep “ABC Builders Inc” as a new client'. Nothing is saved yet"]
    N -->|"'Use ABC Builders'"| J
    N -->|"'Keep “ABC Builders Inc” as a new client'"| I
    I --> K["Job page opens with its schedule of values (the contract's, when one was read and ticked); an imported contract is on its Job records as Contract"]
    J --> K
```

Code: `views.jobs`, static/js/views/jobs.js:404 (**New job**, once: with no open jobs it is the empty state's button only; the boxes, **Save job**; the required boxes come first, with Retainage % beside the contract amount because it is money, then the optional ones, Round 1 item 16); `jobFields` static/js/views/jobs.js:23 (the address as four boxes, J1, Start date, J8, and **Anticipated end date**) and its checks `jobFieldErrors` static/js/views/jobs.js:58 (on Edit job, with `savedJobFields` static/js/views/jobs.js:74, only the boxes changed from what the form opened with are checked, the address's four as one; the server's `edit_job`, domain/__init__.py:5558, does the same, so a contract number or address saved before the rules doesn't block another edit), with the field rules of static/js/validate.js (G1, checked on leaving a box by static/js/forms.js). **Existing client** and **New client** are `nj-client-mode` static/js/views/jobs.js:618, `clientMode` static/js/views/jobs.js:120; with no clients saved the form goes straight to the new client's boxes. A saved client's line is `knownPayerText` static/js/views/jobs.js:113, its boxes `payerSlotHidden` static/js/views/jobs.js:127 and `payerMissing` static/js/views/jobs.js:109, from the server's `playbook_missing`, domain/__init__.py:3113: a blank box, a client type never picked (one read from an older role isn't an answer) or a signer that only defaulted to the client's own name (`signer_defaulted`, domain/__init__.py:3106). **Client type** and **Who signs off on your bills** start blank and nothing fills them. Typing the signer in its box sends `approver_confirmed`, static/js/views/jobs.js:581, which `signer_answered`, domain/__init__.py:3098, counts as a person's answer, even when it is the client's own name; saving the card without typing it does not. **Change in the Client playbook** `nj-to-playbook` static/js/views/jobs.js:613 keeps what was typed and brings it back on return to Jobs.

**Import contract** is a fold at the top of the form, with what it does or "Filled from (file)" as its summary, open while a read is shown (`nj-import`); `contractImportHtml` static/js/views/jobs.js:256, `readContract` static/js/views/jobs.js:333 (POST /api/contract/read, server `contract_import.read`, contract_import.py:39, which reads Word files, text PDFs and pasted text and saves nothing; a PDF is read moving forward only, for at most 1.5 s, 30 MB inflated and 400,000 characters, `pdf_text` contract_import.py:173, so a small crafted file can't hold the server), `fileContract` static/js/views/jobs.js:352 (the file goes on the record as kind contract after the save). A schedule of values the read found goes with the job itself: **Save job** sends its lines as `sov_lines` in the same POST /api/jobs, and when **Use the schedule total as the contract amount** is ticked, its total as `contract_cents` (`create-job`). So whoever may create the job sets up its contract, a Member too; the `manage_jobs` gate on a schedule saved as a new contract amount (`_may_change_contract` server.py) is for changing an existing job's contract. The contract's completion date fills Anticipated end date (`fillFromContract` static/js/views/jobs.js:302). When the contract's schedule of values doesn't add up to the contract amount, the line under its checkbox says by how much and offers that box (`sovTotalChoice` static/js/views/jobs.js:286).

The schedule is asked for by `newJobSovHtml` static/js/views/jobs.js:373, a fold whose summary reads "One lump-sum line for the contract amount" or the number of lines typed, open once lines are typed (hidden when a contract read found one and it is ticked). The lines go as `sov_lines` to `create_job`, domain/__init__.py:5284: lines that don't add up to the contract are refused under the card with nothing saved (field `sov`, `_new_job_schedule` domain/__init__.py:5411), and with none the job gets the one lump-sum line. **Save job** `create-job` static/js/views/jobs.js:527. The job is made with `playbook_required`, so its pay apps wait for a complete playbook (section 15). Each box is checked again on the server by the same rules in domain/validate.py; a refusal is keyed by field and shown under its box (`showFieldErrors` in static/js/forms.js); the address is kept whole too, "Street, City, ST 12345", for the pay app PDF, the client's page and Inbox matching. Client type has five kinds: General contractor and Another subcontractor use a general contractor's defaults, Owner or developer, Homeowner and Public agency an owner's (`CLIENT_TYPES` static/js/jobs.js:611, `client_type_role` domain/jobinfo.py:32). Notes become a "Job notes" record, never a supporting document (R1-04).

Retainage % (Round 1, item 1): a new job starts at what its client usually holds, `default_retainage_pct` domain/jobinfo.py:43: the client playbook's **Usual retainage %** (`retainage_pct` on the client, 0 to 20), else `RETAINAGE_BY_TYPE` domain/jobinfo.py:40, 10% for a general contractor, a public agency and another subcontractor, none for an owner or homeowner. The client list carries it as `retainage_default` (`payer_extras` domain/jobinfo.py); the page mirrors the rule in `newJobRetainage` static/js/jobs.js:622, so the box shows the chosen client's figure, else its own type's default, or the picked client type's for a new client (or a saved one without a type): a type left in the form from another client, or read from a contract, never overrides a saved client's own (Round 1 hunt; Import contract leaves a saved client's type alone). It changes as the client or type changes (`prefillRetainage` static/js/views/jobs.js:228). Once someone types in the box, a 0 too, it is theirs and stays (`retainage_touched`). **Save job** sends what the box shows; a box left blank goes as "", and POST /api/jobs then takes the client's usual. Existing jobs keep theirs. The pay app page names a general contractor, public or lower-tier job at 0% when the client usually holds some (section 8).

A near match (Oct 23 note 5) is found by `payer_near` domain/__init__.py:3193, which compares names with `customer_key` domain/__init__.py:3178; the refusal carries `same_customer` and `showSameCustomer` static/js/views/jobs.js:146 shows the two buttons, `nj-same-use` static/js/views/jobs.js:627 and `nj-same-keep` static/js/views/jobs.js:636. A job of the same name works the same way (Round 1, item 20): `job_near` domain/__init__.py:3204 finds an open job whose name is this one, ignoring case, spacing and punctuation, the refusal carries `same_job`, and `showSameJob` static/js/views/jobs.js:160 offers **Open (name)** or **Keep as a new job** (`nj-same-job-keep` static/js/views/jobs.js:606, sent again with `new_job`). Nothing is merged without a tap.

Jobs saved before the address had four boxes keep their one line: Edit job shows it all in Street address until someone splits it (migration step `_jobs_clients_address_parts`, migrations.py:111). Jobs saved before Nov 3 have no schedule unless someone set one, keep dollar progress, and aren't held up by an incomplete playbook; sending still needs the email.

**Taps from start to done:** 3 taps (New job, Existing client or New client, Save job), 7 boxes with a complete saved client, 11 with a new one; with a contract file, two more (open Import contract, Import contract) and a check of each box.

**Where it could still be simpler:**
- The supporting documents list for a new client is set by its Client type and is changed in the Client playbook, or for one job on the job page (section 15), not on the New job form.
- Reading a contract is plain rules, not a reader of any layout: a scanned PDF, or a contract that words the sum or the parties unusually, leaves those boxes for you to fill.

### 3a. A job that already has pay apps (started mid-project, Nov 27)

**Goal:** take on a job part way through, with what was billed and paid before Duracash, so the next pay app has the right number and its "previous" column is right.

```mermaid
flowchart TD
    A["New job: tick 'This job already has pay apps: enter them on the job page next', Save job; or Edit job: 'This job already has pay apps'"] --> B["Job page, card 'Earlier pay apps (before Duracash)'"]
    B --> C{"How much detail?"}
    C -->|"'Pay app by pay app'"| D["Pay app number, Period to, each line as 'Dollars' this period or '% complete' to date, Retainage held on it ($, blank: the job's and lines' percents), Amount paid, Date paid; 'Save pay app', then the next"]
    C -->|"'Totals to date'"| E["Last pay app number, Period to, each line billed to date ($ or %), Retainage held to date, Total paid, Date paid; 'Save totals'"]
    D --> F["Each earlier pay app is listed with what it billed and was paid; 'Add the old PDF' keeps the copy on the job records"]
    E --> F
    F --> G["'The next pay app here is PA-x-NN'. Progress pay app drafts it with the earlier work in Previous"]
    F -.->|"Entered wrong, nothing made here yet"| H["'Take them off', confirm"]
```

Code: the card `earlierCardHtml`, static/js/views/job-payapp-core.js, and the link on Edit job `earlierLinkHtml`; the New job box `nj-earlier` in `create-job`, static/js/views/jobs.js. Server `import_earlier_payapps`, `remove_earlier_payapps` and `attach_history_file`, domain/payapp_core.py (routes `earlier-payapps`, `earlier-payapps-remove`, and `history=` on POST /api/import/file); both need **Change a job's contract, change orders and mark work done** (`manage_jobs`). Each earlier pay app is an ordinary pay app with `imported` set: its continuation sheet holds every line's total to date, so the next pay app's Previous column, the G702 summary and the job's money (billed, paid, outstanding, retainage held) read it like any other, and `_next_number` continues after the highest one. What was paid on it is a payment marked `imported`; one paid in full has its lien waivers taken as handled before (**Not needed**, with that reason), and on one paid in part only money recorded later owes a waiver. It is never emailed, pulled back or put in QuickBooks (`qbo_pushable`; the pay app's page says "Billed before Duracash"). They are entered while no pay app has been made in Duracash, in number order, and need the schedule of values first, which they then fix as a sent pay app would. A line can't go below what was billed before it or past its scheduled value; the amount paid can't be more than the pay app came to after retainage. **Take them off** keeps them on the job as void and puts the lines back where they stood.

**Taps from start to done:** one box on New job; then per earlier pay app the boxes and **Save pay app**, or one **Save totals**. With the client's own G703 loaded as the schedule, its billed figures can be carried here (section 4): the number, the date and what was paid are left to enter.

---

## 4. The schedule of values

**Goal:** every new job bills from a schedule of values: quantity done drives what can be billed, and the person keeps the last word on each amount. The card is on every job page.

```mermaid
flowchart TD
    N["New job: lines typed, or left blank for one lump-sum line (section 3)"] --> A["Job page, card 'Schedule of values' (on a phone a closed fold: '1 line · 25% billed')"]
    A --> B{"Can it still change?"}
    B -->|"Yes: no pay app sent, work not finished, no draft with the client"| B1["'Edit schedule', or 'Enter schedule lines' on the one lump-sum line; a job with none: 'Set up schedule of values'"]
    B1 --> B2{"Have it in a spreadsheet or estimate?"}
    B2 -->|"Yes"| C["'Choose the file' (.xlsx or .csv, a client's G703 included), or paste rows with their headings and tap 'Read pasted rows'; a row like '3 loads' comes in with the rate blank and 'needs a price'"]
    C --> CR{"Can the columns be told?"}
    CR -->|"Yes"| CS["'Read 24 lines, $412,000.00', and whether that agrees with the sheet's own total. Rows left out are named"]
    CR -->|"No"| CQ["'No lines were read', why, and each column with its first figures: pick what each is, 'Read with these columns'"]
    CR -->|"Several sheets could be it"| CP["'Which sheet has the schedule?': tap one"]
    CP --> CR
    CQ --> CS
    B2 -->|"No"| E["Type Item, Description, Qty, Unit, Unit rate; 'Add line' for more; optional Overhead and profit %"]
    CS --> G
    E --> G["Tap 'Save schedule'"]
    G --> H{"Every line complete, the total equal to the contract?"}
    H -->|"Total differs"| M["'Save and change the contract to $X' and confirm, or change the lines"]
    H -->|"Lines with work on them are replaced"| L["Confirm 'Replace the lines' names what is discarded"]
    H -->|"Yes"| K["Saved. An open draft is drafted again from it, same number ('Saving updates PA-x')"]
    M --> K
    L --> K
    K -.->|"The file shows work already billed"| KB["'Work billed before Duracash': 'Carry the total to date' or 'Carry what was billed before' fills in Earlier pay apps (section 3) to check and save, or 'Not now'"]
    B -->|"No: a draft with the client"| B3["'The schedule is fixed while PA-x is with the client for review. Record their answer or delete the draft to change it.'"]
    B -->|"No: a pay app was sent"| B4["'Fixed since PA-x was sent. Scope changes go through change orders, which add their own lines when approved.'"]
    B -->|"No: an older job with no schedule"| B5["'This job bills in dollars: PA-x was sent without a schedule of values…'"]
    K --> F1["New job record (a quantity put in place today; a lump sum's % done to date), or the card's 'Import quantities': adds to each line's field total, 'Done to date'"]
    F1 --> P["On the card, 'This billing period': Done this period, how much came from job records, Adds up to, Suggested, and the Suggested pay app value"]
    F1 -.->|"A wrong quantity"| FX["'Correct field total' on the line: new total, why; or 'Undo import' on the imported file's record"]
    P --> D["'Progress pay app': the one way a draft is made from quantities. Each line starts at its total to date (a lump sum as '% done to date'); a cleared box bills the suggestion; a changed figure bills that, and the field total stays"]
    D -.->|"One lump-sum line"| DD["'Bill by dollars instead': This draw $ or Total done so far $; the pay app bills exactly that ('Bill by % done instead' goes back)"]
    DD --> DR
    D --> DR["'Draft progress pay app': draft with its number and supporting documents, or the open draft drafted again"]
    DR --> AM["'This billing period' on the card gets a column 'On PA-x': change any line's amount, 'Save amounts'; cleared goes back to the suggestion; 'Back to the suggested amounts' for all. The pay app's 'Change this period's amounts' opens it"]
```

Code: asked at New job, section 3. Card `sovCardHtml`, static/js/views/job-sov.js:178 (**Set up schedule of values**, **Edit schedule** or **Enter schedule lines** by `v.auto`; a fold with `sovSummary` static/js/views/job-sov.js:162 as its line, closed on a phone, Round 1 item 13: "1 line · 25% billed", or "1 line · 25% on the draft" while only a draft holds it, from each line's `sent_cents`); editor `sovEditorHtml`, static/js/views/job-sov.js:81 (**Read pasted rows**, **Add line**, **Save schedule**, **Save and change the contract to $X** `updateSovTotals` static/js/views/job-sov.js:57, its confirm in `sovSave` static/js/views/job-sov.js:239, and **Replace the lines**, from `sovLostLines` static/js/sov.js:51); parse `sov.parse_rows`, sov.py:764 (rows with headings go to sov_sheet.py; one number next to a unit word in `UNIT_WORDS` sov.py:645 is a quantity with no price, sent back with `needs_price` and a blank rate); save `save_sov`, domain/__init__.py:5756, which refuses a blank rate. A schedule that doesn't total the contract is refused; for someone without `manage_jobs` the refusal says changing the contract amount takes someone who can change a job's contract, instead of offering it (`may_change_contract`).

**A client's G703 or Excel schedule (Dec 24).** **Choose the file** (`sov-choose-file`, static/js/views/job-sov.js, `POST /api/sov/file`) and **Read pasted rows** go through one reader, sov_sheet.py; what it says is drawn by static/js/sovfile.js. It finds the headings (over up to three rows, under title lines, repeated on each page), then reads each line's scheduled value from its own column: a lump sum, or quantity, unit and unit price when they multiply to it. Subtotals, section and grand totals are skipped and used as the check: the page says the lines agree with the sheet's total, or by how much they don't. Change order rows, negative lines and any row it can't read are left out and named, never guessed. Rows with several figures and no headings, or two columns that could each be the scheduled value, are asked about. So is anything it would have to guess (review of Dec 24): a unit price with no quantity column, a price or value beside an unread column that could be part of it, two prices that could each be for one. A bare Price or Cost beside a quantity is the price of one or of the whole line, whichever adds up to the sheet's total, and it says which it took. A column with figures that isn't read is named, as is a total that wasn't checked and another sheet whose rows go on in the same columns. 30.000 isn't read where the dot could be a thousands mark. Rows under a change order heading stay change orders over subheadings and page totals, until the change orders' own total or the grand total. A file is given about a second of the server's time: a sheet past that is left out, and the person picks one. A formula Excel never saved a value for, hidden rows, and cents rounded are said. A .xls, a PDF, a password or a damaged file gets a sentence on what to do instead. Nothing is saved by a read, and the file isn't kept. One read at a time: a second tap waits.

When the sheet has work billed on it, saving the schedule offers to carry it (`offerFrom`, `carryFrom`), for whoever may enter earlier pay apps. **Carry the total to date** fills in the Earlier pay apps card as Totals to date, line by line, with the retainage when the sheet plainly gives it; the person enters the last pay app's number, its date and what was paid, and **Save totals**. The server refuses it when the lines or the retainage aren't the sheet's to the cent (`_agrees_with_sheet`, domain/payapp_core.py); **Stop checking against the sheet** lets the person enter their own figures. Every line billed must be borne out by another column: billed before, this period and stored adding up to the total to date, the balance to finish, or the percent complete. It isn't offered, with the reason, when the sheet's own figures don't add up or look like percents, nothing bears them out, a change order has work billed, or the lines were changed after the read. **Carry what was billed before** is offered only on a sheet with no materials stored column and no column left unread: a G703's column D leaves out what was stored and billed last month, so it could be billed twice; the page says to enter the last pay app's totals to date by hand. A pay app drafted since is said on the offer, which waits. Choosing a file of the same name again asks whether to replace its lines (`readBefore`, static/js/sovfile.js) or add them as well. New job has no paste box: save the job first, then choose the file on its card.

The lock rules are `_sov_view`, domain/__init__.py:6565: `editable` until the first pay app is sent (a draft doesn't lock it, Nov 3 Decision 2), not while a draft is with the client for review, not once the work is finished or the job closed. The card says why in `sovFixedNote` static/js/sov.js:85, with **Delete draft** for whoever may delete drafts in `sovDraftLockHtml` static/js/sov.js:73. A job with a sent pay app and no schedule bills in dollars and says so. While nothing is billed on the automatic line, the Edit job form can still change the contract amount (`contract_follows`, `_contract_follows` domain/__init__.py:6475).

Field totals and billing are apart. A New job record's quantities and an imported file add to the line's field total (`add_field_quantities`, domain/daily.py:561; a New job record asks a lump sum's % done to date and adds the step up from the field total, section 17), shown as **Done to date** beside **Earned to date**, **Billed** and **Balance to finish**; nothing they do makes or changes a draft. A record that can't add (the draft is with the client, the job is marked done, a line would go past its scheduled quantity) is saved anyway with `quantities_not_applied` saying why. The only ways to a draft from quantities are **Progress pay app**, `sovProgressHtml` static/js/sov.js:160 and `record_sov_progress`, domain/__init__.py:5867 (a lump-sum line's box reads **% done to date**), and **Final pay app**, which sets every line to 100%. A job on one lump-sum line also gets **Bill by dollars instead** (Round 1, item 10; `oneLumpLine` static/js/jobs.js:330): the older jobs' dollar form (**This draw $** or **Total done so far $**), with the live line "This pay app: $A less retainage $R = $N."; `lumpDollars` static/js/jobs.js:340 turns the dollars into the line's % done (rounded down to a tenth of a percent), and the request sends the exact dollars as the line's amount, so `_sov_progress` server.py:3244 records the progress and bills that amount in one request (a refused amount leaves no draft). A draw smaller than a tenth of a percent ($5 on a $10,000 line) steps the line up to the next tenth that holds it and still bills exactly the dollars (`done_for_amounts` domain/__init__.py:5963); a new dollar amount on the open draft at the same quantities changes only its amounts instead of being refused as already drafted (`drafted_at` domain/__init__.py:5992), and keeps the **Period to** and notes sent with it; a new date or new notes alone are a change too, not "Nothing changed" (`set_payapp_amounts` domain/__init__.py:708, Round 1 hunt). **Bill by % done instead** goes back. A % typed later on a line whose amount was changed by hand, or a change to its stored materials, is the newer entry: the amount gives way to it, and the activity log says "the $X changed by hand gives way to it" (Round 1 hunt; a change to stored materials alone says "changed the stored materials to $Y on (line)": `_stored_changed`). The form sends every line's box, so only a line whose quantity or stored materials changed from the draft's gives way; a hand-set amount on a line left as it was stays (`_qty_changed` domain/__init__.py:5910, hunt-r1b). The form starts each line from `form_done_milli`, `_progress_form_figure` domain/__init__.py:6556 (the field total, or the open draft's own typed figure). A blank box is the suggestion; a figure typed that differs from the field total is the person's own, audited with the suggested and final figures, and the field total stays as it was. With nothing recorded and nothing typed it refuses, "Enter the quantity completed to date on at least one line."

The period card is `sovPeriodHtml`, static/js/sov.js:108, from `_sov_period`, domain/__init__.py:6502: everything recorded and not yet on a sent pay app, late records included; shown on the schedule card, where its amounts change, and on the progress form. The pay app page no longer carries it: under **Show the numbers** its Lines card has **Change this period's amounts**, which opens the job at the schedule card (Round 1, item 4). **Save amounts** `sov-amounts`, **Back to the suggested amounts** `sov-amounts-reset`, static/js/views/job-sov.js:339, server `set_payapp_amounts`, domain/__init__.py:708 (the draft is drafted again, same number and supporting documents; any amount from $0 to what is left on the line; each change audited as "Pay app amount changed"; refused while the draft is with the client).

**Correct field total** is `sovCorrectHtml`, static/js/views/job-sov.js:128, server `correct_field_total`, domain/__init__.py:6055: the new total and why it was wrong, with a confirm that warns when it goes below what sent pay apps billed (they stay as they are, and nothing more is suggested until the field total passes that), and the old and new totals in the activity log. **Undo import** on an imported file's record, `quantities-undo` static/js/views/job-record.js:110, server `undo_quantity_import`, domain/__init__.py:6101, takes off what that file added and keeps the record, saying so. Both go through `_field_totals_change`, domain/__init__.py:6023: an open draft drafted at the old field total follows, unless it is with the client, and a figure typed on a draft stays until the person changes it. **Import quantities** is on the schedule card (`qtyImportForJob` static/js/views/data.js:78, Round 1 item 19): a CSV or Excel file, or rows pasted, a preview row by row, and **Add N to the schedule of values** for the rows that can go on (under Flows not charted). Import/Export no longer has the Quantities done and Schedule of values cards; the schedule is set on the job.

On a phone each line is a card with the description on top (R6-02).

**Taps from start to done:** none if the schedule is the lump-sum line or was typed at New job. Later, 3 with a paste or a file (Edit schedule, Read pasted rows or Choose the file, Save schedule), one more (the confirm) if the contract changes to match. Billing: 2 (Progress pay app, Draft progress pay app).

**Where it could still be simpler:**
- A lump-sum line's % done takes one decimal; on a job with more than one line, a dollar figure that isn't a tenth of a percent is reached by changing the amount on the draft (a one-line job has Bill by dollars instead).
- A mistake found after the first pay app is sent means a change order.

**Stored materials (G703 column F, Nov 27).** The Progress pay app page has **Stored materials $** beside each line: materials on site and not yet installed. The continuation sheet then reads D (work completed from previous application), E (work this period), F (materials presently stored, not in D or E) and G = D + E + F, never more than the line's scheduled value; stored materials are billed when they arrive. When a later progress entry moves a line's quantity past where it stood when its materials were stored (`stored_qty_milli`), **Draft progress pay app** asks "Did this work install $X of them?" (`sovProgress`, static/js/views/job-sov.js); **Move to installed** lowers the stored figure by that much, so F goes down, E goes up and the materials aren't billed twice. A pay app that bills new stored materials gets the **Stored materials documents** item, covering those lines (`add_stored_item`, domain/payapp_core.py): a check (soft) by default, Required when the job sets it so (section 15). It is in only when each line has its supplier invoice, receipt or photo tied to it (`stored_backup_follows`); the pay app page's **Stored materials backup** card has **Take a photo** and **Choose file** on each line, which file a Stored materials record tied to that line and attach it. With none billed yet, the job's own Stored materials item asks "Any stored materials received this period to bill?": **Yes, enter them** opens the Progress pay app page at the first stored box, **None this period** answers it.

**Retainage by line (Nov 27).** Under the schedule card, **Retainage by line** gives a line its own percent (blank: the job's), from the next pay app and on the open draft (`set_line_retainage`, `manage_jobs`). A draft's Review & send has **Retainage this period %**: one percent on everything that pay app bills, for this period only (`set_payapp_retainage`). The retainage is worked out per percent and rounded once per percent (`retainage_for`), so a job with one percent holds what it always did; the line reads "Less retainage 10%", or "Less retainage (10% and 5% by line)". The continuation sheet's retainage column uses each line's percent. On the summary, line 5 is split as on a G702: **a. On completed work** and **b. On stored materials** (each stored line's column F at its percent).


---

## 5. Import existing documents

**Goal:** get contracts, photos, tickets, emails and old notes onto the right job without retyping. For what happened on site today, use New job record (section 17).

```mermaid
flowchart TD
    A{"Where are you?"} -->|"On the job page"| B["Job records card: 'Take a photo' or 'Add a file', or drop files. 'New job record' opens the form with this job picked"]
    B --> C["Toast: 'N files added to the job records.' Done"]
    A -->|"Job page, an email, a text thread or notes"| B2["The card's 'Import' link: Import opens with this job in 'Which job?'"]
    B2 --> D
    A -->|"Anywhere else"| D["Import/Export, Import (or drop or paste a file on any page)"]
    D --> E{"What do you have?"}
    E -->|"Files or photos"| F["'Which job?', starting on 'Not sure, file later' unless you came from a job's link, then 'Take a photo' / 'Choose files', a drop, or a pasted screenshot"]
    E -->|"Text"| G["Card 'Paste an email, a text thread, or notes'"]
    G --> H["Paste: the box picks An email, Text messages or Notes when it looks like one, and says so"]
    H --> K["Tap 'Add to Inbox', or 'Add to job' with a job picked"]
    F --> L["Communications, Inbox: cards under 'Waiting (N)'"]
    K --> L
    L --> M{"Job suggested?"}
    M -->|"Yes, several cards"| N["Tap 'Add all N to their suggested jobs'"]
    M -->|"Yes"| O["Tap 'Add to (job)' (or 'Other job' / 'Change type')"]
    M -->|"Could be one of a few"| P["Tap the job's name, or 'Pick a job…' and 'Add to job'"]
    M -->|"A payments export"| PAY["'Read as payments (N rows)': Import opens with the rows, section 10"]
    M -->|"Junk"| Q["Tap 'Dismiss'"]
    N --> R["Listed under 'Everything received' with what became of it and why, 'Undo' and 'Print'"]
    O --> R
    P --> R
    Q --> R
```

Code: Job records card `recordCardHtml`, static/js/views/job-record.js:85 (**New job record**, **Take a photo** / **Add a file** `pick-files` static/js/views/inbox.js:457, the Import link `import-for-job` static/js/views/inbox.js:475); record rows with **Edit** `recordRow` static/js/views/job-record.js:21 (R5-07), in groups with their counts and a filter row (`recordGroupsHtml` static/js/views/job-record.js:71, `RECORD_GROUPS` static/js/jobs.js:694: Contract and change orders, Diary entries, Delivery tickets, Progress photos, Time sheets, Tickets, Invoices, Inspections, Stored materials, Lien waivers, Insurance and certificates, Closeout, Pay app backup, Conversations, Notes and other). Import `views.import`, static/js/views/data.js:112 (the file box `dropzoneHtml` static/js/views/inbox.js:169 with **Which job?**, `uploadJobOptions` static/js/views/inbox.js:153, and the touch-only **Take a photo** / **Choose files**, the paste box `pasteBoxHtml` static/js/views/inbox.js:188, the payments import of section 10; quantities are imported on the job's schedule card, section 4); Inbox `views.inbox`, static/js/views/inbox.js:424 (**Waiting (N)**, a phone's **Take a photo**, **Everything received**, **Bring emails and texts in automatically**); **Everything received** `receivedHtml` static/js/views/inbox.js:269 (Received, From, Subject with the files, Came in by, Status in words `receivedStatus` static/js/views/inbox.js:241 with how it was matched; filters **Came in by**, **Status**, **Job** and **Sort** `setReceivedFilter` static/js/views/inbox.js:223, each label kept with its box, one per row on a phone (D5, `receivedSelect` static/js/views/inbox.js:260); **Undo**, **Print** `print-received` static/js/views/inbox.js:535), paged by the server `GET /api/inbox` (`_g_inbox_page` server.py:1262, `domain.inbox_page` domain/comms.py:78, the reason in words `_why` domain/comms.py:46); the page load carries only what waits and the last 20 others (`inbox_for_page_load` domain/comms.py:25); cards `inboxItemCard` static/js/views/inbox.js:292 with `choiceJobs` / `choiceLine` / `pasteGuess` in static/js/inbox.js; a ticket is offered as **Delivery ticket** or **Time sheet**, `FILE_KINDS` and `fileKindPick` static/js/jobs.js:21, filed as `ticket:delivery` or `ticket:time_sheet` by `file_item` importer.py:650; uploads three at a time `uploadFiles` static/js/views/inbox.js:34; server matching `importer.match_job`, importer.py:471 (a job code in capitals, or in small letters as its own word when no job's name or address has that word; the full job name or a part of it no other job has, like Oak Street for Oak Street kitchen, or one telling word written with a capital, like Vesta; a code in small letters or one name word counts less than the client's AP email; a tie suggests nothing), kinds `guess_kind` importer.py:391, notes split `split_notes` importer.py:362; **Undo** `undo_item` importer.py:804, refused while a pay app's supporting documents use the record by `_paperwork_refusal` importer.py:757, with a link in the refusal card (`showRefusal` static/js/app-core.js:362).

**Taps from start to done:** 2 from the job page (Take a photo or Add a file, pick). From Import: 2 to add, then 1 per card in the Inbox to file, or 1 for all suggested cards.

**Where it could still be simpler:**
- Forwarding email and texts in needs an email service or a Twilio number set up by an owner (deferred: a provisioned address per company, improvement plan section 5).
- Once a record is attached by hand to a pay app's supporting documents, Undo on the Inbox is refused. For a draft it links to that pay app's page, where Remove is. For a pay app that went out it links to the pay app: the record stays as sent, and pulling the pay app back (only while nothing is paid) is the way to change what went out.

---

## 6. Change order

**Goal:** record extra work (or a credit) with its reason and price, get it signed, and bill it.

```mermaid
flowchart TD
    A{"Where are you?"} -->|"Job page"| A1["Tap 'New change order'"]
    A -->|"Money, Change orders"| A2["Tap 'New change order'; with more than one open job, 'Which job?' and 'Open the form'"]
    A2 --> B
    A1 --> B["Card 'New change order' on the job page: Title, Reason (Owner request, Unforeseen condition, Design issue, Value engineering, Other), Description (required for Other), Contract section or original scope it changes (optional), Type (two buttons: Adds to the contract or Credit (deducts)), Pricing (two buttons: Lump sum or Time and materials), Amount ($)"]
    B --> B2["Optional: 'Add a cost line' (label and amount; their total becomes the amount), Schedule change, days, Work started on, Backup from the job records"]
    B2 --> D["Tap 'Create change order'"]
    D -->|"No reason"| D2["'Pick why the scope changed.'"]
    D2 --> B
    D --> E["The card becomes 'CO N: title', 'Saved. Now get it signed.'"]
    E --> F{"How will the client sign?"}
    F -->|"Online"| G["Tap 'Request signature'"]
    G -->|"Server can't make signing links yet"| G2["'Signing links aren't available on this server yet. Contact Duracash support.' Sign on paper meanwhile"]
    G2 --> L
    G --> H{"Client has an email for pay apps?"}
    H -->|"Yes"| I["Signing link emailed; the button becomes 'Send the signing link again'"]
    H -->|"No"| J["Link made, not emailed: 'Signing page: open it' to share it yourself"]
    J --> K
    I --> K["Signing page: Scope, Price and Schedule; tick 'I agree to the scope, price and schedule…', type 'Your full name', tap 'Sign change order'"]
    F -->|"On paper"| L["Tap 'Signed on paper…': 'Signed by (name)', 'Date signed' (no later than today)"]
    L --> M["'Take a photo of the signed copy' (added to the job records and picked), or choose it from the job records, then 'Save as signed'"]
    F -->|"Bill it now, sign later"| N["Tap 'Bill now (send waits for signature)' (not while a draft is with the client for their review): an open draft is drafted again with it, same number"]
    N --> O["The pay app can't be sent until it is signed: 'Get CO N signed'"]
    O --> F
    F -->|"Dropped"| P["Tap 'Withdraw', confirm"]
    K --> Q["Change order Signed: adds to the contract and, with a schedule of values, gets its own line"]
    M --> Q
    Q --> R["Change order page: 'Client logged it on their end' once the client has entered it"]
    E -.->|"Work began before the signature"| W["'Work started…' on the change order page; amber 'Work started before signing' on the page, the list and the job page"]
```

Code: **New change order** `new-co` static/js/views/job-cos.js:168 (a job action, static/js/jobs.js:510); card `newCoCardHtml` static/js/views/job-cos.js:77 and `coFormFields` static/js/views/job-cos.js:95 (**Add a cost line** `co-add-item` :168); **Create change order** `add-co-here` static/js/views/job-cos.js:176, checked first in `addChangeOrder`; server `_add_co` server.py:3184 and `add_change_order` :3179 (reasons `CO_REASONS` domain/__init__.py:3515; refuses a missing reason, Other without a description, more than 50 cost lines, an amount that differs from the cost lines, backup not on this job's record, a start day in the future, zero, and a credit larger than the contract total). On Money, Change orders (`views.cos`, static/js/views/changeorders.js:99) the list has no form: **New change order** `co-new` :185 opens the job's form straight away when only one job is open, else asks **Which job?** and **Open the form** `co-new-open` :192. Sign controls `coSignControls` static/js/views/job-cos.js:46 (**Request signature**, for anyone; **Signed on paper…** with **Signed by (name)** and **Date signed**, and **Withdraw**, only for those with `manage_jobs`, section 16; **Take a photo of the signed copy**, **Save as signed** `approve-co` static/js/views/changeorders.js:199); server `request_co_signature` domain/__init__.py:3757 (without the site address it refuses with `NO_SIGNING_LINKS`, :3598, and the server log names DURACASH_URL, `_request_co_signature` server.py:3205), `mark_co_signed` :2331 (needs the signer's name and a date no later than today; signing, online or on paper, takes "(unsigned)" off the line of an open draft that billed it, so the PDF no longer says so), `withdraw_change_order` :3468; **Bill now (send waits for signature)** in `views.job` (static/js/views/job.js:265; `manage_jobs` too), server `include_change_order`, domain/__init__.py:4107 (an open draft still only here is drafted again with the CO on it, same number; one with the client for their review is refused); signing page `render_co`, payer_page.py:311 (Scope, Price and Schedule from `co_snapshot`, :291, version 2; an older signature keeps its own snapshot and hash). The change order page `views.coDetail`, static/js/views/changeorders.js:85: Summary (reason, cost lines, pricing, schedule, work started, Waiting on), **Client logged it on their end** `co-logged` :214 (server `mark_co_logged`, domain/__init__.py:3919, only once signed), **Work started…** `co-work-started` server.py:3496 (server `set_co_work_started` :3466; the flag is `co_started_unsigned` domain/__init__.py:3878), Backup, the Contract sum card `coContractHtml` static/js/views/changeorders.js:55 ("if signed" while unsigned, counting every change order signed so far; a signed one counts those signed before it by signing day, `coSignedOn` :44) and History `coHistoryHtml` :30 (created, put on the bill, signature requested, signed, withdrawn, taken off a deleted draft, work started, client logged it, each with who and when; older change orders get theirs from the job's audit rows, migrations.py `_payapps_cos_co_history`).

**Signed while a pay app is a draft (Dec 23).** The draft's continuation sheet gets the change order's line, so page 1 and the sheet agree. A credit comes off the draft, which is drafted again with its number, paperwork and typed amounts. When the credit is more than the typed amounts bill, the draft stays as it is and the credit comes off the next pay app; Activity says so. A retainage release, or a draft with the client, keeps its amount (`approve_change_order`, domain/__init__.py).

**Taps from start to done:** 2 to create (New change order, Create change order) after typing, then 1 for online signing (Request signature) or 3 on paper (Signed on paper…, Take a photo of the signed copy, Save as signed).

**Where it could still be simpler:**
- A change order has no PDF of its own yet (improvement plan section 5).
- A change order can't be edited once made; withdraw it and make a new one.

---

## 7. Supporting documents and blockers

**Goal:** get every required document in, for real, so the pay app can be sent. An item clears on a real file a person has checked, not on a title. Supporting documents are part of the pay app: the job page's buttons land on the pay app's page, at the item.

```mermaid
flowchart TD
    A["Job page or Dashboard row: 'Add N missing documents', 'Check N documents', 'Add or check N documents' or 'Fix N things before sending'"] --> B["Pay app page, at the item: what is missing sits in 'Review & send', 'Missing (N)', above the button; the rest under 'Supporting documents', each ✓, ✗ or –"]
    B --> C{"Item"}
    C -->|"All in"| D["Pay app is 'Ready to send'"]
    C -->|"Suggested from the job records"| S["'found in the job records': 'Open it and confirm it belongs here.' 'I checked this file' or 'Remove'"]
    S --> DC
    C -->|"Missing, you have the file"| F["'Take a photo' or 'Choose file': filed on the job records, attached and checked in your name"]
    C -->|"Missing, already on the job records"| G["'From the job records this period', grouped by kind: 'Attach to…', then 'Attach'"]
    F --> DC{"Document check: blank? job name? for a waiver, the amount, and which waiver it reads as?"}
    G --> DC
    DC -->|"Fine"| OK["✓ 'Confirmed by (you) on (date)'"]
    DC -->|"A photo or scan the check can't read"| PH["✓ 'Photo added by (you) on (date)': adding it is the confirm, no warning to answer"]
    DC -->|"Any file on a waiver item"| PW["'Which waiver is this?' One tap: 'Conditional' or 'Unconditional', the one it reads as filled in, 'This reads as unconditional.' beside it when that isn't the one the item needs; with no reading (a photo, a scan, a form saying neither word or both) nothing is filled in and 'The app couldn't tell which one this is.' stands above two plain buttons; someone who can't send pay apps sees 'Someone who can send pay apps says which waiver this is.' and no buttons; then ✓ 'Said by (you) on (date): the conditional waiver'"]
    PH --> C
    DC -->|"Something doesn't match"| W["Warning naming what didn't match: 'Open the document and confirm it is right.' One tap on 'I opened it and it's right', or 'Remove'"]
    W --> OK
    C -->|"Missing, no file to give"| H["'I have this…': 'Why it can go without a checked file', 'Save override': an override, not a check"]
    H --> OV["'Overridden by (you) on (date): (reason)' on the pay app page and Review & send; the client's PDF and page say 'Not attached: (item)'"]
    C -->|"A name from before files were required"| NO["'No file was kept for it. Remove it and add the file.' It is missing until then"]
    C -->|"This client never needs it"| I["'Not needed for this client'"]
    C -->|"Conditional waiver not needed"| I2["'Not needed…': a reason (optional), 'On this job' or 'For this whole client'. 'Needed after all' brings it back on this job"]
    OK --> C
    OV --> C
    NO --> C
    I --> C
    I2 --> C
    C -->|"A change order is unsigned too"| J["Next step's list and 'Get CO N signed'"]
    B -.->|"Conditional waiver item"| WV["'What the signed waiver must show': 'Check the signed form shows' and 'State form'"]
    T0["Job page while blocked"] --> K{"Client sent a pay app back before?"}
    K -->|"Yes"| L["'Client sent pay app back': 'Why they sent it back', 'Save to the client playbook'"]
```

Code: the blocker button's words `domain.blocker_button`, domain/__init__.py:357, the lines `_blocker_text` domain/__init__.py:315 and `blocker_items` domain/__init__.py:323. The buttons land by `openSupportingDocs`, static/js/views/paperwork.js:451: the pay app's page, scrolled to the item with focus on it (`item_id`, `packet_item_id` on the Dashboard's row). Closeout, and an older job with no pay app yet, keep their own page, `views.packetDetail`, static/js/views/paperwork.js:467, which also shows **Also blocking send**. On a draft's page the missing items are inside Review & send, above **Approve & send**, as **Missing (N)** (`missingDocsHtml` static/js/views/paperwork.js:416, Round 1 item 4), with **Take a photo** and **Choose file**; `supportingDocsHtml` static/js/views/paperwork.js:428 draws the rest under **Supporting documents**, and all of them once the pay app has gone, `packetItemsHtml` static/js/views/paperwork.js:363 (each attached record with its kind, its files as links and photos as small pictures, and who attached it when, `attachmentRow` static/js/views/paperwork.js:144, `recordFileLinks` static/js/views/paperwork.js:29), and **From the job records this period** `periodHtml` static/js/views/paperwork.js:212 (the records after the previous pay app's period, grouped; **Attach to…** lists only the missing items that take that kind of record, plus **Send with the pay app**).

A real file: `_can_fill`, domain/__init__.py:4774, needs a stored, non-empty file of a type a person can open (`DOCUMENT_TYPES`; a lien waiver, contract, insurance certificate or completion certificate can't be a spreadsheet, `DOCUMENTS_ONLY`). A note fills only an item whose label asks for a note. `attach_record_to_packet`, domain/__init__.py:5233, refuses a record with no file: "(record) has no file. (item) needs the document itself, not a note." Attaching and confirming are one step for the person doing it, so the item clears with their name and the date (`_clear_item`, domain/__init__.py:4828, `confirmed_by`), unless the document check has something to say.

Suggestions: `_attach_from_record`, domain/__init__.py:4707, looks through the job records, and what fits an item is attached with `auto` and `unconfirmed`, so it doesn't clear until a person taps **I checked this file** (`confirmHtml` static/js/views/paperwork.js:350, `packet-confirm` static/js/views/paperwork.js:509, server `confirm_packet_item`, domain/__init__.py:4960). A record a person took off (`detached_record_ids`) isn't suggested again.

Document checks: doc_check.py, `check` doc_check.py:205, reads PDF, Word and text files; a scan or a photo has no text to read unless the background reader is on and has stored it (`ocr.py`, off by default; see Limits and open questions). A file that is blank, or that can't be opened, is flagged. With text, it looks for the job's name; for a lien waiver also the amount and what the file reads as (`_type_problems` doc_check.py:189: "This reads as unconditional." on an item that needs the conditional one, "Final wording not found."). Every flag is a warning for a person to clear, never a hard block: one tap on **I opened it and it's right**, with no second box, and the warning stays shown beside who confirmed it (Round 1, item 3; `packet-confirm` reads the file again first, and a mismatch the page wasn't showing yet is shown for its own tap). A first attach never clears a flag. Whatever goes wrong while reading is itself a warning. The reading happens before the company's lock (`_read_ahead` server.py:3400).

A photo or scan the check can't read has nothing to compare, so a person adding it is the confirm: the item reads **Photo added by (name) on (date)** (or **Added by … · it couldn't be read** for another file), `unread` on the item (`_clear_item` domain/__init__.py:4828), and its audit row says nothing was compared. On a waiver item a photo or a scan waits for the same tap as any other file there (below). A file the app put on an item from the job records reads **Suggested from the job records**, never "added by duracash". A flagged mismatch still waits for the person's look, and a look asked for on the same files (a new amount, the other waiver type) isn't answered by adding them again.

**Which waiver is this?** (the Nov 6 redesign, replacing the reading of headings, ticked boxes, field labels and clause numbers that kept missing real forms or stopping real conditional ones): any file on a waiver item, conditional or unconditional, on a pay app or in the closeout documents, goes once a person taps **Conditional** or **Unconditional** (`whichWaiverHtml` static/js/views/paperwork.js:338, `packet-confirm` with `answer`, server `confirm_packet_item` domain/__init__.py:4960, `_clear_item` domain/__init__.py:4828). That tap is the look too: there is no separate **I opened it and it's right** on a waiver item, and what didn't match is listed beside it. The answer picked first is what the file reads as and nothing else (`waiver_guess`, `item_question`, domain/__init__.py): the record's type and the waiver the item needs are not a reading. What a file reads as is `reading` doc_check.py: the first heading-like line (a sentence of one of the first 10 lines, 12 words at most) naming a waiver, release or lien that says only one of the two words, else the one ticked ([X] Unconditional, Conditional [X]), else the one said more often, else nothing. With no reading (nothing to read: a photo, a scan; a form that says neither word, as Georgia's do, or both words alike) the app picks neither and says "The app couldn't tell which one this is." above two plain buttons, so the tap is a choice. A file that holds both a conditional and an unconditional form, each titled on a line of its own (`separate_forms`, doc_check.py), or a record whose files read as different ones, picks neither and says so ("It has both a conditional and an unconditional waiver in it, so the app couldn't tell which one this is."; `both` on the question). When what it reads is the other one from the item's the item says so: "This reads as unconditional." The answer is kept on each record with who, when and the files it was for (`waiver_answer`, `_say_which` domain/__init__.py), and types the record; a file added to the record since asks again (`_ask_which_waiver` domain/__init__.py:984, also for a draft's waiver item that was in from before the question, which waits for it at its next change or at **Approve & send**). Picking a waiver's type in the job records (`set_waiver_type`) is an answer too; a type an upload took from the item it was added on is not. Records typed before keep their type, but the type is not a reading, so nothing is picked for them; sent pay apps never change.

*Who answers* (Round 1 hunt, r1c): setting or changing a waiver answer, by any route (the tap on a waiver item, **Is this a lien waiver?**, attaching or choosing a file with an answer, the type on the job records), takes **Send pay apps**, and on the closeout documents (the retainage request) **Ask for retainage** does too, for what is going with that request and no pay app (`Answerer`, `_may_answer` domain/__init__.py; `_answerer` server.py; `JOB_ACTION_ALSO` domain/profiles.py). Someone without it still adds records and attaches files; the file waits for an answer, and a Confirm or a tap with an answer is refused with "Someone who can send pay apps says which waiver this is." An unconditional answer is changed to Conditional (or to No) only by the person who gave it or an owner, also after a file was added to the record (the file asks again, but the answer is still theirs to take back), and any change of an answer that stood is audited ("(name) changed (file) from unconditional to conditional (first said by (name))."; `_say_which`). The same answer from someone else is no change (Round 1 hunt, r1d): the giver, the time and the author in the activity log stay the first person's, and the second is kept beside it as `confirmed_by` ("(name) confirmed (file) is the unconditional waiver, as (name) said."), so a second person saying the same thing never becomes the one who can take it back; only the giver or an owner can change who gave it. A file going on a pay app is the pay app's whichever list it is on: a person with only **Ask for retainage** answers for a closeout item only when none of its files, and not the one being attached, is also added to the open pay app or on one of its items (`_on_retainage_request`, which uses the same list the request does, `_retainage_packet`, so a job from before the closeout list is no different), on every route that sets an answer. Sending the signed waiver after payment (`send_waiver`) is not an answer for someone who can't give one: with no answer for that waiver yet it is refused with "Someone who can send pay apps says which waiver this is." and nothing is sent, until someone who can has said. The final waiver that went out after payment (`sent_as_final`) is exempt from the question and the owner gate only where it goes for the pay app or release it was sent for, with the retainage request it fills the closeout for (`_sent_for_this_job`); added to a later pay app's email it is asked about and gated like any other file.

One look clears a file: the page's first read lists every problem at once and says whether it is a mismatch (`recheck_packet_item`, domain/__init__.py:4939, `check_status`), and one **I opened it and it's right** clears them all for that file at that amount (`_clear_item`, domain/__init__.py:4828, `confirming`), even if the check finds something more by then. A newer file, or a new amount, asks again. Confirm carries what the page was showing (`shown`, `_shown` server.py:3296): a Confirm refused for a file added since says so on the page and asks nothing about a file nobody looked at. Field documents (daily tickets, time sheets and the like, `FIELD_RECORD_KINDS`, domain/__init__.py:4790) don't need the job name, since field paperwork often doesn't say it; the other checks still apply.

**I have this…** stays as an override, `resolve_packet_item`, domain/__init__.py:871: it needs a reason ("Enter why (item) can go without a checked file."), and who, when and why are kept on the item and in the activity log ("Override: I have this"). A file on a waiver item that nobody has said which waiver it is does not go because the item was overridden: **I have this…** takes it off the item (it stays on the job records, and the activity log says so), since an override doesn't replace the answer for a file that is going out (`resolve_packet_item`, `_ask_which_waiver`). They show on the pay app page, in Review & send's **Overrides**, and on Pay apps' column as **Complete, overridden**. The client's page, the PDF and the email's checklist say **Not attached: (item)** instead of a tick (payer_page.py:171, payapp_pdf.py:391).

Name-only: `sov.name_only`, sov.py:237, finds an item in only on names, from before files were required (nothing attached has a file behind it). On a pay app not sent yet it counts as missing, `missing_packet` domain/__init__.py:296, whatever older code stored; a pay app already sent stays as it went.

Not needed: `skip_packet_item`, domain/__init__.py:5046 takes an item off the client's list, or off the job's own list when it has one (`job_paperwork`). A closeout item comes off this job only. A conditional waiver comes off this job unless **For this whole client** is tapped, which keeps it off on the client, `waiver_not_needed`. **Needed after all**, `skippedHtml` static/js/views/paperwork.js:312 and `jobPaperworkHtml` static/js/views/job-paperwork.js:26, server `waiver_needed_after_all`, domain/__init__.py:4487, brings it back on this job; what was marked for the whole client is changed in the Client playbook, with **Needed after all** on the client's card (`client_waiver_needed_again`, domain/__init__.py:4498, section 15).

Who it reaches (`_skip_item`, server.py:3302): a client's rule or list is the client's settings, so **For this whole client** and **Not needed for this client** take the company permission (section 15). Without it, an item comes off this pay app only, as **Not needed on this pay app** (`skipped_scope`), and the client's list stays; the conditional waiver can still be marked **On this job**.

Server: the standard items `PAPERWORK_ITEMS`, domain/__init__.py:4608; a new pay app's list `_new_packet` domain/__init__.py:4346 (the job's own list, else the client's, else the default one, and always a conditional waiver named by its type, unless marked as not needed; an item of the list naming an unconditional waiver is that type and never filled by a conditional one); daily tickets when the pay app bills a change order or a unit-price line `_add_ticket_item` domain/__init__.py:4537; closeout documents for every job at Final pay app `_ensure_closeout_packet` domain/__init__.py:4309; `detach_packet_item` domain/__init__.py:5009 (**Remove**: the records stay on the job, and one suggested automatically isn't suggested again); attach, skip and override are refused once the pay app has gone to the client (`_still_a_draft` domain/__init__.py:4922); `set_waiver_type` domain/__init__.py:1634, `link_record_to_work` domain/__init__.py:6444; **Client sent pay app back** in `views.job`, static/js/views/job.js:265, `learn_rejection` domain/__init__.py:4140. A pay app, schedule of values or continuation sheet item is in from the start ("Produced by Duracash with the pay app"). A notarized pay application comes back from a notary, so it is its own item (`NOTARIZED_RE` domain/__init__.py:4599).

**Hard stops and checks (Stephen, Nov 26).** Per job, each document the pay apps ask for is **Required (hard stop)** or **Check (soft)**, set on the job's **Supporting documents for this job** card under **Change for this job** ("Hard stop or check, on each pay app", one box per document, the conditional waiver too; `gateFieldsHtml`, `gateValues` static/js/views/job-paperwork.js; sent as `gates: {key: "hard" | "soft"}` with `POST /api/jobs/<id>/paperwork`, `_set_paperwork_gates` domain/__init__.py, audited). The folded card lists each with its gate. Defaults (`default_gate`): signed contract and conditional waiver hard; progress photos, daily tickets, time sheets and stored materials soft; any other document keeps the hard stop it always had. The setting is kept by the kind of document (`gate_key`) and read live (`item_gate`), so it applies at once to a draft not sent and to every pay app after; a sent one stays as it went. The tickets a change-order or unit-price line is billed on (M6), labelled **Daily tickets and time sheets**, follow the job's setting for daily tickets (a check by default), and are a hard stop whenever the pay app bills change order work (`_ticket_gate`, `gate_fixed`).
- A hard stop missing holds the pay app (`missing_packet` counts only hard items). **I have this…** and **Not needed** on one are overrides with a reason, kept and audited as before, and only for someone who can send pay apps (`send_payapps`; `_hard_override_allowed`, the server passes the permission to `resolve_packet_item` and `skip_packet_item`); anyone else reads "Required on this job: someone who can send pay apps can let it go without it." A closeout item is outside this rule.
- A check missing doesn't hold it. Each item shows a **Required** or **Check** pill. Review & send lists the checks not in under **Check before it goes (N)**, each with **Checked** or **Not needed this time**; stored materials ask "Any stored materials received this period to bill?" with **Yes, they're on this pay app** or **None this period** (`softChecksHtml` static/js/views/paperwork.js; `POST /api/jobs/<id>/packet-soft-check/<item>` `{answer: "checked" | "not_needed" | ""}`, `soft_check_packet_item` domain/__init__.py; who and when are kept on the item and audited, **Change** takes it back). Approve & send refuses while one is unanswered (`soft_checks` in the refusal, each with its question), and takes the answers in its own body too (`soft_checks: {item id: answer}`, `approve_and_send`); a script calling the domain without a page isn't asked.
- **Daily tickets and time sheets** is two items, **Daily tickets** and **Time sheets** (`PAPERWORK_ITEMS`), each suggested its own records. A list saved with the older label reads as the two (`parse_packet_text`); a GC client's default list has both.

**Taps from start to done:** 1 to open, then 2 per missing item (Take a photo, take it) or 2 to attach a record (pick, Attach), plus 1 if a warning needs a look.

**Where it could still be simpler:**
- A scanned document can't be read without OCR, which is off by default, so nothing on a scan or photo is compared: it is in on the word of the person who added it (see Limits and open questions).

---

## 8. Draft, check and send a pay app

**Goal:** turn work done into a pay app, look over everything that goes, and email it with its PDF and supporting documents.

```mermaid
flowchart TD
    A0{"Where are you?"} -->|"Job page"| A["Job page"]
    A0 -->|"Money, Pay apps"| A1["Tap 'New pay app'; with more than one job that can be billed, 'Which job?' and 'Continue'"]
    A1 -->|"Job in progress: its 'Progress pay app' page opens"| C
    A1 -->|"Job marked done: drafted as 'Draft pay app' does"| L
    A --> B{"Is the whole job finished?"}
    B -->|"No, bill progress"| C["Tap 'Progress pay app': its own page, /money/new-pay-app/(job), with the pay period and when the pay app is due"]
    C --> D{"Job has a schedule of values?"}
    D -->|"Yes, every new job"| F["Per line: what is done to date, filled in (a lump sum as '% done to date'); a cleared box bills the suggestion. Stored materials $. Period to. One lump-sum line: 'Bill by dollars instead'. Section 4"]
    D -->|"No, an older job"| E["'This draw $' (or 'Total done so far $' or '% complete'), Period to, What was completed (optional); the live line 'This pay app: $A less retainage $R = $N.'"]
    E --> G["'Draft progress pay app'"]
    F --> G
    B -->|"Yes"| H["Tap 'Final pay app': 'Anything to note? (optional)', Period to, 'Draft final pay app'"]
    H --> H1["A box with the amount: 'Final pay app for (job): $X. It marks the work finished…'; or 'This won't be the final pay app…' with an unsigned change order; or 'There is nothing left to bill…'"]
    G --> J{"An open draft already?"}
    H1 --> J
    J -->|"Yes, not out for review"| K["Drafted again at the new total, same number and supporting documents"]
    J -->|"Out for the client's review"| K2["Refused: record their answer first"]
    J -->|"No"| L["Draft made, retainage held back"]
    K --> L
    L --> PB{"Client's playbook complete?"}
    PB -->|"No, on a job made under the rule"| PB1["Refused: 'Add (what) in the Client playbook', with 'Open Client playbook'. The job page's card says the same"]
    PB1 --> L
    PB -->|"Yes"| O["Job page or Dashboard: 'Review & send' (or the blocker button)"]
    O --> P["Pay app page, card 'Review & send': To, Also email (CC), Amount, Period to, Payment due, Subject; 'Missing (N)' with 'Take a photo' and 'Choose file' while anything is missing (section 7); 'The email carries' (each file with 'Leave out' or 'Put back', 'Add from the job records…'); Overrides; Not needed; Confirmations; Warnings; The email (its full text); What (client) needs to pay"]
    P --> P0["Below: 'Supporting documents', then the fold 'Show the numbers · $X due · N lines' (Pay app summary, Lines, Continuation sheet, Approval)"]
    P -.->|"A signed unconditional waiver is attached"| PU["'An unconditional waiver is attached…': take it off, or an owner types why and taps 'Send anyway', confirm"]
    P -.->|"Company address, phone or licence number blank"| PW["'Your company … is blank on this PDF.' with 'Company details' (a warning: sending stays open)"]
    P -.->|"A general contractor, public or lower-tier job at 0% retainage"| PR["'Retainage is 0% on this job. (client) usually holds 10%.'"]
    P -.->|"Send the draft for the client to check the numbers first"| PN["'Send draft for their review': its own review on the pay app page (To, Amount, the PDF, Subject, the email, what is still missing), then the button"]
    P --> P1{"Email for pay apps known and your email confirmed?"}
    P1 -->|"No email: older data only"| P2["'Email for pay apps' box, 'Save email'"]
    P2 --> P
    P1 -->|"Yes"| Q["Tap 'Approve & send to' the client's email"]
    P -.->|"Submitted through a portal, on paper or by your own email"| OW["'I submitted it another way' (first, and the email in the fold 'Email it instead', for a client whose playbook says portal or paper): how, date, portal, confirmation number, proof. 'Record as submitted', confirm. The same checks as sending; nobody is emailed"]
    P -.->|"Figures to type into a portal"| FC["The fold 'Figures to copy': each figure is a Copy button, and 'Copy all'"]
    Q --> QC["Confirm, always: 'Email PA-x for $X, period to (date), to (who) · (email)? A copy goes to (CC).' 'Send'"]
    QC --> QM{"Anything missing, an unsigned change order, or an unconditional waiver?"}
    QM -->|"Yes"| QR["Not sent: the reason under the button, in place. The button stays on"]
    QR --> P
    QM -->|"No"| Q1{"Anything changed since you opened it?"}
    Q1 -->|"Yes"| Q2["Not sent: 'PA-x changed since you opened it. Look it over again, then send.'"]
    Q2 --> P
    Q1 -->|"No"| R{"Email went out?"}
    R -->|"Yes"| S["Status Sent; Activity: 'Pay app sent'"]
    R -->|"No"| T["Under the Sent pill: 'Marked sent · the email to (address) was not delivered: (why).' Dashboard row 'Didn't go out'; the Outbox has it too. 'Send again' only where the server sends mail"]
```

Code: **Progress pay app** and **Final pay app** in `jobActions`, static/js/jobs.js:467 (Final pay app takes `manage_jobs`, section 16); on Money, Pay apps (`views.payapps`, static/js/views/payapps.js:224) **New pay app** `payapp-new` static/js/views/payapps.js:289 lists only the jobs `payAppStarts` (static/js/jobs.js:649) finds the job page would offer **Draft pay app** or **Progress pay app** on, to this person (`mayTake`), and opens that job's own step, `startPayApp` static/js/views/payapps.js:270, so there is one way of drafting; older jobs' progress card `progressFormHtml`, static/js/views/job.js:112 (`progressFigures`, static/js/jobs.js:277, checks it as the server does); line-by-line card `sovProgressHtml` static/js/sov.js:160 (it names an open draft it replaces, which keeps its number and supporting documents; a lump-sum line's **% done to date** takes at most one decimal, `lumpDone` static/js/sov.js:34, never rounded). Final pay app's box asks `GET /api/jobs/<id>/final-preview` first (`done` static/js/views/job.js:435, `final_pay_app_preview` domain/__init__.py:541) and words it in `finalPayAppConfirm` static/js/jobs.js:137; server `record_progress` domain/__init__.py:409, `record_sov_progress` domain/__init__.py:5867, `mark_done` domain/__init__.py:491 (a draft still only here becomes the final pay app, same number and supporting documents; one with the client for their review is refused), `draft_invoice` domain/__init__.py:558 (a redraft keeps the records added to the email and the files left out, `_carry_send_choices` domain/__init__.py:793).

The playbook gate is `_need_playbook`, domain/__init__.py:3153: only on a job with `playbook_required` (section 15). It applies when a pay app starts, a draft goes for review and at send. Older jobs still need the email at send, `_send_to` domain/__init__.py:2911.

**Review & send** opens the pay app page at `.send-check` (static/js/jobs.js:491, static/js/today.js:27); pay app page `views.payappDetail`, static/js/views/payapps.js:159, in the order Round 1 set (item 4): the Sent pill, **Open the PDF**, **Review & send**, **Supporting documents**, **Payments received** once sent, then **Show the numbers · $X due · N lines** (`numbersHtml` static/js/views/payapps.js:117), one fold for the **Pay app summary** card (`payappSummaryHtml` static/js/views/payapps.js:80, lines 1-9 as the PDF prints them, `payapp_pdf.summary` payapp_pdf.py:137, through `domain.payapp_figures` domain/__init__.py:2238), **Lines** (with **Change this period's amounts** on a draft, which opens the job's schedule card), the continuation sheet (`continuationHtml` static/js/sov.js:204, whose **Qty to date** column is also on the PDF sheet and the client's page, `_sheet` payer_page.py:90) and **Approval**, remembered across redraws (`moreDetails`). **Download for QuickBooks**, **Approve & send to …**; the blank company details warning `companyGapsHtml` static/js/setup.js:29; a general contractor, public or lower-tier job at 0% retainage when its client usually holds some, `retainageZeroHtml` static/js/views/payapps.js:110 from the job's `retainage_usual`. What Review & send lists is `missingDocsHtml` (section 7) and `beforeYouSendHtml`, static/js/views/paperwork.js:227 (**Leave out** / **Put back** / **Take off** `payapp-attach` static/js/views/paperwork.js:561, **Add from the job records…** `payapp-add` static/js/views/paperwork.js:566, **Overrides**, **Not needed**, **Confirmations**, **Warnings**, **The email** from `email_preview`, **Send anyway** `send-override` static/js/views/paperwork.js:588; server `change_payapp_attachments` domain/__init__.py:6371, only while the pay app is a draft).

**Approve & send** is never greyed out (item 4), and it always asks first (item 5; the Round 1 hunt took away the skip for a page drawn as blocked, since a fix made in another tab could then send with no question), naming the pay app, the amount, the period, who it goes to and the copy. While something is missing, a change order is unsigned or an unconditional waiver is attached, the server refuses, and the reason shows under the button, in place (`showRefusal` static/js/app-core.js:362). The confirm is `sendConfirmText` static/js/payapp-text.js:7, from the `send` action static/js/views/payapps.js:310, as the waiver send has one. A send needs the look: the button carries `review_stamp`, domain/__init__.py:1150 (the pay app, its amount and the files going), and `approve_and_send`, domain/__init__.py:1167, refuses a stamp that doesn't match, and one that is missing ("Open PA-x and look it over, then send."). A file going out that reads as a lien waiver and nobody has answered for is refused until someone does (`waiver_questions` domain/__init__.py:1025), and an unconditional waiver going where the conditional one is needed is refused without an owner's reason (`unconditional_waivers_attached` domain/__init__.py:1066). A bill that stopped being the final one under a confirmed waiver is refused until a person looks again (section 11). **Send draft for their review** opens `pencilReviewHtml`, static/js/views/payapps.js:31 (`pencil_preview`; missing documents are listed and don't hold it back, since it is a check of the numbers), then `pencil`, server `send_pencil`, domain/__init__.py:836.

Sent but not delivered (item 7): a pay app marked sent whose email didn't go out says so under its pill, "Marked sent · the email to (address) was not delivered: (why)." (`undeliveredHtml` static/js/views/payapps.js:102, from the page load's `email_failures`), besides the Dashboard's **Didn't go out** row and the Outbox. **Send again** (`email-retry` static/js/views/communications.js:85) shows there, in the Outbox, Activity and on the Dashboard row only where the server sends mail, and never on a demo row "Not sent: demo account" (`mailReady`, `emailStatusHtml` static/js/format.js:146, `rowButtons` static/js/today.js:58). Mistakes: **Undo done** (before the final pay app goes out, `undo_mark_done`, domain/__init__.py:4073), **Delete draft** (`void_draft`, domain/__init__.py:3962; its confirm names a change order billed on the draft that comes off the bill, `deleteDraftText` static/js/payapp-text.js:15, item 20), **Pull back this pay app…** on a sent one with nothing paid (`void_sent_pay_app`, domain/__init__.py:4010).

**Revise this pay app…** (Siteline comparison, item 5; `revise_sent_pay_app` domain/revise.py, job action `revise`, permission `void` like Pull back): on the latest sent pay app with nothing paid on it, a reason, then it goes back to a draft with the same number. Before it changes, its PDF as the client got it is saved as a company file ("PA-… as sent YYYY-MM-DD.pdf", `_revise` server.py) and its figures, lines, dates and signatures go on the pay app as revision 1, 2, …, shown under **Earlier versions** on its page with **Open the PDF as sent** (`revisionsHtml` static/js/views/payapps.js). The approvals are cleared (it is signed again), the client's link stops working until it goes again, nobody is emailed, and the activity log says who, why and which revision. A redraft (new progress) keeps the revisions. A field total corrected below what it billed since it went is what the draft bills once revised, and the page says what it went from and to; when that would leave nothing to bill it stays as it went, and says so (`_field_since`). The schedule of values and the contract amount stay fixed while it is revised, since the client still holds the version that went. An earlier pay app (from before Duracash) can't be revised. Pull back stays for withdrawing it under a new number.

**I submitted it another way** (Dec 24; domain/another_way.py, static/js/views/another-way.js, words in static/js/submitted.js): for a client who takes pay apps through a portal or on paper. Job action `submit-another-way` (permission `send_payapps`, as Send) is `approve_and_send` with `outside`: the same checks in the same order (documents, signatures, the look, the client's own form, waivers and an owner's reason for an unconditional one), the same locked figures, and no email. It doesn't wait for the person's own email to be confirmed, or need the client's, since nobody is emailed. It keeps `submitted` on the pay app: how, the portal's name, the confirmation number, the day, who recorded it and when, and which files went. The date is the person's own today unless changed: not still to come, not before the pay app ahead of it or the version it corrects, and not more than 90 days before the draft was made. The due date, follow-ups, days to paid and the Georgia waiver clock count from that day. When its figures were locked is another time, the moment it was recorded (`locked_at`): a date noted in a conversation before that is about an earlier pay app, and a payment can't be taken off once this pay app told the client it was in (`told_the_client`). The proof is uploaded after it is recorded (`/api/import/file?file=1&proof_of=`), kept in the job records tied to the pay app (`proof_invoice_id`) and to that submission (`proof_submitted_at`; an earlier one's is under **Earlier versions**); more can be added on its page, and none of it goes with an email.

Its page, History, the job page, the calendar, the PDF, the job file and the Pay apps CSV (**Submitted another way**) say "Submitted through Textura on Dec 24, 2026, confirmation 123", never that it was emailed or that the client has it. Reminders go as for any other pay app, when a person sends them. **Pull back** and deleting a revised draft look at every version that went: when Duracash emailed one, the client is emailed that it is withdrawn, by that version's own amount and day (`emailed_version`, `_tell_withdrawn`); for each submitted another way, the page and History say to withdraw it in the portal, or with the client, yourself (`still_to_withdraw`, static/js/submitted.js `withdrawText`). Nobody is emailed when every version was submitted another way, or on **Revise**. When the save's answer is lost, the page reads what is true and, where it was recorded, uploads the proof chosen on the form.

**Figures to copy** (GET `/api/jobs/{id}/payapp/{invoice}/figures`, `domain.payapp_sheet`): lines 1 to 9, then each line's item, description, scheduled value, previous, this period, stored, completed to date, percent, balance and retainage, and the totals, from `payapp_pdf.sheet_rows`, which the PDF and the client's own forms print. A Copy button gives a plain figure (12345.67); **Copy all** gives every line and the totals, tab separated. Where the browser refuses the clipboard, the text shows selected with what to do.

**Emails** on the pay app's page list every email about it (the pay app, its waivers, follow-ups naming it) with what became of it at each address, as the Outbox does (section 18). Under its pill the page says when to expect the money: "Expected about Dec 14 · this client usually pays in 38 days" (section 14).

Which waiver it is, is the person's answer (the Nov 6 redesign); the file's text only picks the answer shown first. Two things stand at **Approve & send**:
- **Is this a lien waiver?** A file going out that isn't on a waiver item (a ticket, a photo, an invoice, the insurance certificate, a contract, a note, one added with **Add from the job records…**) is asked about once when it reads as a lien waiver form (`waiver_reading`, `reading` doc_check.py), anywhere in its text and under whatever title: a heading-like line near the top naming a waiver or a release of lien, saying it waives or releases lien rights, or giving the type on its own; a statutory form's title; the word conditional or unconditional within three words of waiver, release or lien; or release language ("waives and releases", "releases all lien rights", "hereby ... releases") with a lien reference. So a 14-word title, one under an eleven-line letterhead, or a form with no title at all is asked about when it is filed as a note, as other, as insurance or as a PDF named scan-0042.pdf. A waiver of subrogation or of the right to recover (insurance) is no lien waiver and isn't asked, but a waiver or release of claims with the type or a payment within 80 characters of it ("Unconditional Waiver of Claim and Right to Recover on Progress Payment", "FINAL WAIVER OF CLAIMS AND RIGHTS OF RECOVERY (UNCONDITIONAL)") is one that never says lien, and is asked (`_claim_waiver`, doc_check.py; the four insurance waivers on the corpus stay at 0 asked). It is wide on purpose: only a question hangs on it, and **No** clears it. On the corpus (tests/unconditional_corpus.py) every real unconditional waiver in every filing is asked or answered, and so is every non-waiver that says conditional or unconditional next to waiver, release or lien (16 of 16, up from 9; an invoice, a daily log, an email or a contract clause that mentions one); a realistic job's 12 tickets, 3 invoices and certificate ask nothing, and its contract at most once. Anything filed as a waiver is asked too, and so is a record that ever was one or that someone answered as one, whatever its kind or label is changed to since (`_was_waiver`, `was_waiver`): **Edit** on a job record can't take a lien waiver off the question. Changing the kind of a waiver that is going out with the open pay app or on the retainage request, while it has no answer or an Unconditional one, takes **Send pay apps** (or **Ask for retainage** on the request alone), and an Unconditional answer only the person who gave it or an owner; the answer is then cleared and it asks again (`edit_record`, `_keep_the_waiver_question`). A label change alone, and a kind change on a record not going out, are open to everyone. Review & send lists it with **Open (file)** and three buttons, **No**, **Yes, conditional** and **Yes, unconditional**, the one the file reads as filled in, and none filled in, with "The app couldn't tell which one this is." (or the both-forms line), when it read neither (`waiverQuestionHtml` static/js/views/paperwork.js, `waiver-answer`, server `answer_waiver_question` domain/__init__.py, for whoever can send pay apps; on the closeout page, whoever can ask for retainage). **No** clears it for those files; a file added to the record since asks again. A contract or its exhibit never gates by itself: at most it gets this question.
- **The owner gate** (M14): an answer of **Unconditional**, or a record typed unconditional (or that ever was filed as a waiver) that nobody has answered for, on a waiver item that needs the conditional one, on any other item or added to the send. The page says **An unconditional waiver is attached**, naming the file and who said so, with **Take off** or **Leave out**; only an owner sends past it, with **Send anyway** and a reason (`send-override`, static/js/views/paperwork.js:588), kept as `unconditional_override` and in the activity log. On an item that asks for the unconditional waiver for an earlier payment, that answer is what it needs. Asking for retainage with an unconditional waiver in the closeout documents is the same gate (section 12).
A send refused for either reloads the page, so what was read shows (`waiver_question`, `unconditional_waiver` on the refusal). tests/unconditional_corpus.py holds the reviewers' forms; tests/test_unconditional_corpus.py checks, for each, the answer picked first and that after the person's answer it goes, or takes the owner, as it should.

**Progress pay app's own page (Stephen, Nov 26).** **Progress pay app** (the job page's main button, the Dashboard's and New pay app's) opens `/money/new-pay-app/<job>` (`views["payapp-new"]` static/js/views/job.js, route `payapp-new` static/js/routes.js) instead of a form inside the job page: the job, its pay period and the next due date, then the line-by-line form or the dollar form. **Draft progress pay app** drafts and opens the draft's own page to review and send it (`progressDone` static/js/views/job-sov.js). **All of it: Final pay app** goes back to the job page with the Final pay app form open.

**Pay period and due dates (Nov 26).** A job's pay period comes from its contract: **Pay period ends on (day of the month)** on New job and Edit job (`period_end_day`, 1 to 31; 15 is "the 16th to the 15th"; blank is the client's pay app day, else the month's last day; `domain.pay_period` domain/jobinfo.py). The period the next pay app bills runs from the day after the last sent pay app's **Period to**, or the job's start, to the first period end on or after that; when that end has already gone by (a cycle was missed), it runs to the most recent period end on or before today, so every job record up to then is billed (Nov 27); the job sends it as `pay_period` with what job records put on each line after the period ends (`after_milli`). The progress form starts each line at what was recorded within the period, says "Quantities recorded after (date) wait for the next pay app", and **Period to** starts at the period's end when it is no more than a month ahead. The pay app's due date to the client (the client's "pay apps due by day N") is never before the job starts: the first falls in the billing cycle after the start date, and a cutoff on a weekend or a US federal holiday is the business day before (`next_payapp_due`, `us_federal_holidays` domain/jobinfo.py); the job page's **Where this job stands** says **First pay app due**, the Dashboard's Due soon rows, the calendar and the .ics feed use the same date. Payment due on a pay app is the client's payment terms in calendar days from the sender's own day (the page sends `today`), moved to the next business day, and reads "January 25, 2027" in the email and on the PDF (`payment_due_on`, `_long_day` domain/__init__.py). Nov 26 plus net 60 is January 25, 2027: the walkthrough's date was right, only written 2027-01-25. On the client's page, **Payment expected by** starts at that due date, takes nothing before yesterday (the client's evening is already tomorrow in UTC, which used to refuse their today) and says "Under the payment terms it is due by (date)".

**Taps from start to done:** 3 for a progress bill with nothing missing (Progress pay app, Draft progress pay app, Review & send) plus Approve & send and its confirm: 5.

---

## 9. Conversations and following up on an unpaid pay app

**Goal:** keep what the client said on the job's records, and send a polite chase email when the client's usual wait has passed.

```mermaid
flowchart TD
    A{"Where are you?"} -->|"Dashboard"| B["Row 'Follow up': tap 'Send follow-up'"]
    A -->|"Money, Unpaid"| C["Row for the job: 'Send follow-up', or 'Email' / 'Call'; 'Recent contact (N)' under the job opens the last emails, calls and client page visits, newest first, and 'See all on the job'"]
    A -->|"Job page, under Get paid"| D["Main button 'Send follow-up' once due; before then 'Follow up now'"]
    B --> E["Confirm: 'Email a follow-up on PA-x to (who) · (email)?' (and 'It's before the follow-up date' when early)"]
    C --> E
    D --> E
    E --> G["One email naming every unpaid pay app, with the client's page link (the link needs the site address set); firmer once past their usual days to pay"]
    G --> H{"Client answers on their page?"}
    H -->|"'Mark as received'"| I["Pay app row: 'received (date)'"]
    H -->|"'Approve for payment'"| I2["Dashboard: 'Approved' row, no follow-up until the day after the date they gave"]
    H -->|"No"| J["Next 'Follow up' row after the client's days between follow-ups"]
    TK{"Talked to them?"} -->|"New job record, or 'Note a conversation' on the Dashboard's follow-up row"| K["'+ Conversation / note with client': 'What was said'; 'Check again on (optional)' while a pay app waits; 'Save job record'"]
    K --> K1["A record 'Conversation with (who)' under Conversations in the job's Job records, with 'Edit'"]
    K1 -->|"A pay app is waiting for payment"| K2["Counts as a follow-up; the check-again date holds the next one"]
    K2 --> J
```

Code: Dashboard row kind `follow_up` in `domain.today_rows`, domain/__init__.py:2591 (with **Note a conversation**, `rowButtons` static/js/today.js:58, which opens New job record on that job with the conversation section open, `daily-conversation` static/js/views/daily.js); Unpaid `views.collections`, static/js/views/collections.js:25 (**Recent contact (N)** `recentContactHtml` static/js/views/collections.js:14, from `contact_log`, domain/contact.py:45); job page **Send follow-up** / **Follow up now** static/js/jobs.js:494; the confirm `follow-up` static/js/views/collections.js:71; server `record_follow_up`, domain/__init__.py:1301 (from the third follow-up it also emails the client's **Also email from the third follow-up** address); the client's page `payer_page.render`, payer_page.py:152 (**Mark as received** `mark_received` payer_page.py:211, **Approve for payment** `approve` payer_page.py:226).

Conversations: everything that happens on a job goes through **New job record** (Stephen, Nov 26), so **Log a conversation** is gone from the job page, from New job record and from the follow-up row. New job record's **+ Conversation / note with client** section (`RECORD_SECTIONS` static/js/views/daily.js, server `RECORD_SECTIONS["conversation"]` domain/daily.py) takes **What was said** and, while a pay app waits, **Check again on**; saved, it is a record of kind `conversation` labelled "Conversation with (who)", and `_log_conversation`, domain/__init__.py, makes it count while a pay app waits, as before. Conversations saved before stay in the job's records under Conversations. `POST /api/jobs/<id>/note-contact` still works for older pages and scripts. **Edit** on the record, `recordRow` static/js/views/job-record.js:21, changes what it is, its kind and **What they said**, server `edit_record`; a record changed to the kind Conversation does what Log a conversation does. Older notes labelled "Spoke to Sam" read and file as "Conversation with Sam", `recordFace` static/js/jobs.js:714; what is stored stays until someone edits it.

**Taps from start to done:** 2 (Send follow-up, then the confirm); 4 for a conversation (New job record, + Conversation / note with client, type, Save job record).

**Where it could still be simpler:**
- The confirm says who it goes to but not what the email says; the Outbox shows the text once it has gone.

### 9a. When payment is due in Georgia, and the interest

**Goal:** know when the client has to pay under Georgia's Prompt Pay Act, how late they are, and what the interest might be, without anyone guessing. The rules and what nobody could verify: docs/georgia-prompt-pay.md.

```mermaid
flowchart TD
    A["A Georgia pay app goes out"] --> B{"Job's answers complete?"}
    B -->|"No"| B1["Pay app page, 'Georgia prompt pay': 'Answer on the job page' opens the job's card: who hired you, the property, the owner, the contract's days, rate and pay-when-paid"]
    B1 --> C
    B -->|"Left out of the Act"| B2["'No prompt pay dates' and why; no figures"]
    B -->|"Yes"| C{"Who hired you?"}
    C -->|"A contractor or another sub"| D["'Clock not started: enter when they were paid'"]
    C -->|"The owner"| D2["'Clock not started: enter when they received it'; 'Same day it was sent' fills the box to check"]
    D --> E["'When was (client) paid?', 'How do you know?', 'How much was for your work (optional)'; a day before the pay app went also needs the tick that the money was for this work; 'Save'"]
    D2 --> E2["'When did (client) receive it?'; 'Save'"]
    E --> F["Payment due, Days late, Interest (an estimate, $0 without the notice), 'What this rests on', the not-legal-advice note"]
    E2 --> F
    F -->|"All they were paid is passed on, or the rest is held back"| N["'Nothing past due' and why; no row, no reminder"]
    F -->|"Really late"| G["One Dashboard row for the job, 'Past due': 'See the dates' or 'Dismiss'; in the daily email once"]
    F --> H["'Copy a polite reminder': copied, never sent"]
    F -->|"A payment comes in"| I["Record a payment says 'Accepting a payment on PA-x may end your right to interest on it.' and never stops it"]
```

Code: `prompt_pay.picture` and `facts` (prompt_pay.py), put on each job and pay app by `prompt_pay.add_view` from `domain.job_view`; the cards `promptPayPayAppHtml` and `promptPayJobHtml` (static/js/views/promptpay.js); `POST /api/jobs/<id>/prompt-pay` (**Edit job details**) and `/prompt-pay-dates/<invoice>` (**Record payments** or **Edit job details**); the Dashboard row `prompt_pay.dashboard_rows`. The notice line is **Print the interest notice on Georgia pay apps** in Settings, Company (off, awaiting attorney-approved wording); `prompt_pay.keep_notice` keeps what was printed as a pay app goes, so one already sent never changes.

**Taps from start to done:** 3 for a job answered already (Enter the date, how you know, Save).

---

## 10. Record a payment

**Goal:** record a check or transfer against the right pay app so the waiver step opens.

```mermaid
flowchart TD
    A{"How did the money show up?"} -->|"One check in hand"| B["Job page: 'Record a payment'"]
    B --> C["'Pay app' (with what is owed; with one open pay app it reads as text, not a list), 'Amount received ($)' starts at what is owed, 'Date received', 'Check or reference no. (optional)'"]
    C --> D["Tap 'Record'"]
    D --> E{"Amount compared with what is owed"}
    E -->|"More than owed"| F["Refused under the amount"]
    F --> C
    E -->|"Less"| G["Pay app 'Partly paid'"]
    G --> G2{"Will the rest come?"}
    G2 -->|"No"| G3["'Accept $X short pay…': 'Why it was paid short', 'Accept short pay', confirm"]
    G3 --> H
    E -->|"All of it"| H["Pay app 'Paid', waiver now due"]
    A -->|"Many, in QuickBooks"| I["Import/Export, Import: 'Payments from QuickBooks' (Money, Pay apps, Payments links there)"]
    I --> J["Paste the CSV and 'Read payments', or 'Choose the file' (.csv or Excel)"]
    A -->|"A payments file dropped in the Inbox"| J2["Its card: 'Read as payments (N rows)'"]
    J2 --> K
    J --> K["Table: Record, Date, Client, Number, Amount, Pay app, Why; matches ticked"]
    K --> L{"Row needs you?"}
    L -->|"'No match' or 'Pick one'"| L1["'Pick a pay app…' in the row; it ticks itself"]
    L -->|"'Too much'"| L2["'Record $owed to PA-x': the rest moves to its own line"]
    L1 --> M
    L2 --> M
    L -->|"No"| M["Tap 'Record the ticked payments' (only with 'Record payments' in your profile)"]
    M --> N["Toast: 'N recorded.' and how many still need a pay app picked"]
    A -->|"QuickBooks connected"| O["Import: 'Read payments from QuickBooks'"]
    O --> K
```

Code: **Record a payment** card in `views.job` (`match` static/js/views/job.js:514, prefill `prefillPaymentAmount` static/js/views/job.js:254; one open pay app shows as text, the `oneAsText` field option, static/js/forms.js:32), server `match_payment`, domain/__init__.py:1417 (takes `received_on`); short pay `shortPayCardHtml` static/js/views/job.js:52, `accept-short-pay` static/js/views/payapps.js:341, server `settle_short_pay`, domain/__init__.py:1522; the import card `paymentsImportHtml`, static/js/views/payments.js:95-111, on Import (`views.import` static/js/views/data.js:10); Money, Pay apps' **Payments** filter (once its own tab, Round 1 item 19; `/money/payments` opens it) `paymentsListHtml` static/js/views/payments.js:127-149 lists what was recorded, or "No payments yet" with the button that comes next, and links to Import (**Read payments** `qbo-read` static/js/views/payments.js:156, **Choose the file** `qbo-choose-file` static/js/views/payments.js:189, **Record the ticked payments** `qbo-apply` static/js/views/payments.js:164, shown only with `can("record_payments")` (static/js/views/payments.js:9; the route has perm="record_payments", server.py:3152, `_m_payments_apply` server.py:1910), the split `qbo-split` static/js/views/payments.js:176); row cells `qboTick` / `qboPayAppCell` static/js/views/payments.js:62-74 with static/js/payimport.js (`pickPayApp`, `splitTooMuch`, `afterRecord`); server `qbo_csv.parse` qbo_csv.py:330 and `propose` :476; Inbox **Read as payments** `inbox-read-payments` static/js/views/payments.js:182 (opens Import); QuickBooks card `qboCardHtml` static/js/views/payments.js:79 (**Connect QuickBooks**, **Read payments from QuickBooks**, **Check against QuickBooks**, **Disconnect**). The wireframe is `PaymentsImport`.

Refunds: **Received** is payments less money refunded (`collected_cents`, `job_money`, domain/__init__.py:145), on the job card, the CSVs (exports.py), the job file, the monthly summary and the prior payments on the pay app page and the client's page. Payment records stay as they were. The Money card shows **Refunded or credited (taken off Received)** (static/js/views/job-money.js:20) when there is any. A refund is money returned whatever the contract does next: when a later change order raises the contract, what it leaves short shows as owed (`refund_owed_cents`, `_owed_text` domain/__init__.py:222), the **Owed back** row on the Dashboard, and it stops Finish job. It can be recorded with **Record a payment** on the last pay app sent, or cleared with a signed credit; what comes back takes that much off what is owed, and no more is taken once it is back. A credit against a short pay moved no money, so it doesn't come off Received, and it stands only as long as the short pay does: if the client later pays that short pay after all, the job reads overbilled again. **Record refund or credit** is section 13.

**Take this payment off (Dec 24).** Each payment has the button, on the pay app's page (**Payments received**), in Pay apps' **Payments** list and, for retainage, in the job page's **Retainage received** card and the same list. It takes **Record payments**, as recording one does. It opens a confirm that says what will change, asks **Why it comes off** (required) and does it on the second tap. The pay app goes back to Sent, Approved or Partly paid as the payments left say, its waiver stops being due (or covers less), a short pay accepted with that payment in is undone, and To Do rows, follow-ups, predicted pay dates, exports and totals follow, since all of them read only the payments still on. The payment stays listed as **Taken off** with who, when and why, and the activity log gets one more row.

It is refused, with the way out, when the unconditional waiver for the money went out or was marked as handed over outside Duracash; when the job's final waiver went out since; when a pay app went out after the payment was recorded (that one showed the client the money as received: revise or pull it back first); when a refund recorded on the job counts on it; on a finished job (**Add more work** opens it again); and for payments entered with **Earlier pay apps**, which are corrected there. A retainage payment also waits for an open retainage release draft to be deleted.

QuickBooks is never changed. The sync leaves the payment off, says so under **Sync now**, and the taken-off line says **QuickBooks still shows it** with **Record it again**, which records it as QuickBooks shows it now (refused when the same check was typed in again by hand). Each part of a payment split over pay apps comes off, and is recorded again, by itself. The payment keeps to its pay app when that is revised, with a new amount too.

**Is it the same payment? (Dec 24).** The sync, Import, **Record it again** and **Record a payment** ask one function, `same_payment` (domain/samepay.py): the QuickBooks id first, then the check number (the whole numbers in the reference: "CHK 002207 11/02" and 2207 are one check), then the amount and a day at most 7 apart. It looks at every pay app of the client's jobs. Where it is sure it acts. Where it isn't (two equal ACH payments, a check split in two equal parts, one check number with two amounts), the other payment is named and the person decides: **It's another payment** in the question, a pay app picked in Import, or what the sync's line says to do. A check that bounced is never taken for the one that replaced it. A payment taken off matched by amount and day only is said as "may be". A payment edited, moved or voided in QuickBooks after it was recorded, and more paid there on a pay app that owes nothing here, are said at **Sync now** each time and in the activity log once; nothing is changed until a person does it. A payment deleted in QuickBooks isn't seen. On Import, its row is never ticked and its reason names who took it off.

Code: domain/takeoff.py (`take_off_payment`, `take_off_retainage`, `take_off_preview`, `record_payment_again`), the actions `payment-take-off` and `payment-record-again`, static/js/views/takeoff.js, `qbo_sync.apply_payments` (`_own_part`, `_by_hand`, `_changed`), `qbo_csv.propose`.

**Taps from start to done:** 2 by hand (Record a payment, Record); 3 for a CSV (Read payments, a pick if needed, Record the ticked payments); 2 and a reason to take one off.

**Where it could still be simpler:**
- QuickBooks is read on request and once a day (`qbo_sync.apply_payments`, for the pay apps sent there). A payment already recorded by hand on the pay app, the same amount within 7 days and not a different check number, takes the QuickBooks payment's id instead of being recorded again. **Sync now** lists it under Already recorded here, and the job's Activity says so, in case the two really are two payments. A payment on a pay app that is back to a draft for revision isn't recorded and is reported: send it again, then sync again.

---

## 11. Lien waiver

**Goal:** a conditional waiver goes with each pay app; once it is paid, send the signed unconditional one. Each retainage release owes its own.

```mermaid
flowchart TD
    A0["Before payment: each pay app's supporting documents have a conditional waiver (progress, or final on the final pay app when no retainage is held), section 7"] --> A
    A0 -.->|"Marked not needed for this client"| AN["No waiver due after payment either: the pay app shows 'Not needed' and the reason"]
    A0 -.->|"The bill stops being the final one, or starts to, under a confirmed waiver"| FL["The item waits for another look: 'It is a (one type), and this pay app needs a (the other). Look at it again.' Sending is refused until a person looks"]
    FL --> A0
    A["Payment recorded: 'Payment received, waiver not sent'. Or retainage recorded: its release owes a waiver"] --> B{"Where are you?"}
    B -->|"Dashboard row 'Waiver due'"| C["Tap 'Choose waiver and send'"]
    B -->|"Job page"| C2["Tap 'Choose waiver and send'"]
    B -->|"Money, Closeout"| C3["Row 'Due' (one per pay app and per retainage release): 'Choose type and send'"]
    C --> D["Waiver page 'Closeout: (job)'"]
    C2 --> D
    C3 --> D
    D --> E{"A signed waiver of that type in the job records?"}
    E -->|"No"| E1["'Add the signed unconditional waiver to the job records, then send.': 'Take a photo' or 'Choose file'; 'Approve & send' stays on and says why in place"]
    E1 --> F
    E -->|"Yes, but more than one waiver is due and it isn't said which"| EW["'(record) is in the job records. More than one waiver is due…': pick the pay app, 'This waiver is for it'"]
    EW --> F
    E -->|"Yes"| F["'Sends (record) from the job records.' Pick the type; check 'Check the signed form shows' and 'State form'; tap 'Approve & send'"]
    D -.->|"Handed over outside Duracash, or not needed"| NN["'Not needed, or handed over outside Duracash…': reason, 'Mark not needed' (kept on the pay app and in the activity log; the job can be finished)"]
    F --> GC{"Checked first, nothing sent"}
    GC -.->|"A final waiver while the job calls for a progress one"| GF["Warning: 'This is a final waiver, but the job isn't finished…': 'Send the final waiver', or go back"]
    GC -.->|"Its file doesn't match, or reads as the other type"| GL["Warning: 'Look at (record) before it goes as…': 'I opened it and it's right', or go back"]
    GF --> G
    GL --> G
    GC --> G["Then one confirm: it names the type, pay app, amount and who gets it"]
    G --> I["Emailed with that signed waiver attached, the amount, the period and the retainage held to date it does not release"]
```

Code: Dashboard row kind `waiver` (**Choose waiver and send**, `open-waiver`); job page **Choose waiver and send** static/js/jobs.js:492; Closeout `views.waivers`, static/js/views/closeout.js:150 (one row per pay app, per retainage release and, while it is still owed, the older job-level **Earlier payment**, `waiverRows` static/js/views/closeout.js:39, with Not needed rows and their reason (their Type is —); **Which type?**, **Not chosen yet**, **Choose type and send**); waiver page `views.waiverDetail`, static/js/views/closeout.js:107, headed **Closeout: (job)** like its tab (**Waivers due**, **Check the signed form shows** `waiverChecklistHtml` static/js/views/paperwork.js:116, whose **Add your legal name** opens Settings, Company at the legal-name box (D2), **State form**, **By pay app** with **Before payment** and **After payment**); **This waiver is for it** `waiver-for` static/js/views/closeout.js:256 when a signed waiver isn't tied to a pay app and more than one is due (`waiverForHtml` static/js/views/closeout.js:84, offering each paid pay app, release and **Earlier payment**, `EARLIER_PAYMENT` domain/__init__.py:1680; server `set_waiver_type` domain/__init__.py:1634 with `for_id`, the choices `_waiver_owed` domain/__init__.py:1683); **Not needed, or handed over outside Duracash…** with **Mark not needed** (`waiverNotNeededHtml` static/js/views/closeout.js:96, server `waiver_not_needed` domain/__init__.py:1773, needs a reason; a client marked not needed owes none after payment, `_waiver_comes_due` domain/__init__.py:1758); type picker and hint `waiverSendForm` static/js/jobs.js:207; server `send_waiver`, domain/__init__.py:1782 (refused until a signed waiver of the type is in the job records, `waiver_on_file` domain/__init__.py:1718, never one that already went out in any email, nor one taken for another pay app or release; one taken for none is refused while more than one waiver is due, `_hold_unclear_waivers` domain/__init__.py:1707), both stages `waiver_stages` domain/__init__.py:1998, the type it suggests `suggested_waiver_kind` domain/__init__.py:1574 (conditional before payment, unconditional after, never final while retainage is held); state forms `helper/waiver_forms.json` (Georgia so far), `/api/waiver-forms` server.py:3052.

Retainage releases: `record_retainage_payment`, domain/__init__.py:2114, adds one waiver per release, unconditional, on final payment only when the job is finished by it; releasing all the retainage on a job half done is a progress waiver, since it gives up no rights to the work still to bill. A release marked final that the job isn't finished for (recorded earlier, or reopened since) is sent as progress unless a person says otherwise. Sending a final waiver when a progress one is due warns and takes a confirm before any email (`confirm_final`, never a hard block).

Type flips: `_name_conditional_waiver`, domain/__init__.py:4466, names the waiver item by whether the pay app is the final one with no retainage held or open. When that changes (a change order written since, say), a waiver confirmed as one type isn't confirmed as the other: `_ask_for_a_look` domain/__init__.py:4974 puts it back to wait with a warning, and `approve_and_send` refuses. A signed waiver filling an item must fit its type (`_fits_waiver_item` domain/__init__.py:4981); an unconditional waiver never fills a conditional item.

The look warning: **Approve & send** reads each file on the waiver's record, whatever its label or type, before any email (`send_waiver`, domain/__init__.py:1782, `look_warning`). When something doesn't match ("This reads as conditional." among it), it says **Look at (record) before it goes as the (type)** with what didn't match, and sends only once a person answers **I opened it and it's right**, for that record (`looked_at`, the `waiver` action static/js/views/closeout.js:210). The activity log keeps it (`waiver_looked_at`), and the type it went as is kept as that record's answer. It is a warning, never a hard block (Decision 6). The page asks for those looks first, from a check that sends nothing (`check_only`), and then one confirm sends it (Round 1 acceptance, item 17); a check that doesn't come back (no connection, a server error, another refusal) stops there and says why, so nothing is sent without the confirm (hunt-r1b). **Approve & send** stays on when the signed waiver isn't on the job records yet; the server says why, in place, as on the pay app page (item 18). **State form** starts at the job's state, read from its address boxes or its one-line address (`job_state` domain/__init__.py:2342).

A final waiver that goes out fills the closeout's **Final lien waivers** when it is still missing, whichever type that item names (`_final_waiver_fills_closeout`, domain/__init__.py:1918), so nobody files it twice.

**Taps from start to done:** 2 (Choose waiver and send, Approve & send) and the confirm, plus the type if it isn't the one picked for you.

**Where it could still be simpler:**
- Duracash does not write the waiver: sign the form your state or the client requires and add it to the job records. Only Georgia's forms are listed so far.

---

## 12. Retainage release

**Goal:** get the money held back on the job paid at the end. How much is held is set per job, Retainage % on New job and Edit job, starting at what the client usually holds (section 3).

```mermaid
flowchart TD
    A["Job page 'Retainage' card, or Money, Closeout: 'Held back, still owed' (Done, Times asked, Last asked, Holding it up, Next)"] --> B{"Final pay app done?"}
    B -->|"No"| C["'Asked for after Final pay app.': no ask yet"]
    B -->|"Yes"| D{"Closeout documents complete?"}
    D -->|"No"| E["'Open closeout documents': add or mark items, section 7"]
    E --> D
    D -->|"Yes"| F["'Amount ($), blank for all', 'Ask for retainage', confirm; with an unconditional waiver in the closeout documents, an owner gives 'Why it goes with the request'"]
    F --> G["Email asking for the retainage, with the closeout documents"]
    G --> J["When paid, job page: 'Record retainage paid' (also mid-job, once a pay app holding retainage is paid or partly paid)"]
    J --> K["'Retainage received ($)', 'Reference', 'Record'"]
    K --> L{"More than what is held?"}
    L -->|"Yes"| M["Refused under the amount"]
    M --> K
    L -->|"No"| N["Recorded; its lien waiver is due (section 11): unconditional, final once nothing is held"]
```

Code: the job page's **Retainage** card `retainageCardHtml`, static/js/views/job-money.js:42 (rate, held, released, still held, **Job done**, **Times asked**, **Last asked**, **Next ask allowed**, **Pay apps holding it**, **Releases** with each one's waiver, **Closeout documents** with its files, shown, like the job page's line under Pay apps, once the work is done or one of them is filed, not from the first progress draft (`closeoutShown` static/js/jobs.js:312, Round 1 acceptance item 25); figures `retainageFacts` static/js/jobs.js:244); Closeout's held-back table in `views.waivers`, static/js/views/closeout.js:150-200, `retainageAskHtml` :17; job page **Ask for retainage** only once the work is done and the closeout documents is in (static/js/jobs.js:507; the card says why otherwise, `retainageNote` static/js/jobs.js:415); after a request, whole or part, the next waits the client's **Days between follow-ups** (`retainageAskWaits` static/js/jobs.js:409, the server's wait in `chase_retainage`); the confirm static/js/views/closeout.js:21; server `chase_retainage`, domain/__init__.py:2036 (refused before the job is marked done; the closeout's **Final lien waivers** takes the **Which waiver is this?** tap of section 7, a closeout file that reads as a lien waiver is asked about on the closeout documents page, and an unconditional one, where the conditional final waiver is needed, takes an owner's reason, kept as `retainage_overrides` and in the activity log, `retainageAskHtml` static/js/views/closeout.js:17); **Record retainage paid** card in `views.job`, `retainage-paid` static/js/views/job.js:466, its amount filled in with the retainage still held, offered once retainage can be released: the work is done, it was asked for, some of it already came in (Round 1 acceptance item 16), or a pay app holding some is paid or partly paid, so a client releasing it early, mid-job, can be recorded and its waiver sent (hunt-r1b); not from a pay app only drafted or sent (`retainageReleasable` static/js/jobs.js:321); server `record_retainage_payment`, domain/__init__.py:2114 (each release owes a lien waiver, `retainage_waivers`).

**Take credit off retainage**: a signed credit that leaves the job overbilled can come out of the retainage held, so the client doesn't pay that part of it and nothing was overpaid to refund. It needs the Record payments permission and a reason (**What was agreed**), and is in the activity log (`apply_credit_to_retainage`, domain/__init__.py:6196). It lowers the open retainage with no money received, up to what is overbilled, held and signed (`retainage_credit_room`, domain/__init__.py:233), and shows as **Signed credit taken off retainage** on the Money card. When it takes the last of what was held with nothing else open, the job is finished by it, so the final lien waiver comes due, as a release row headed **Signed credit**, unless a final waiver already went out or the client doesn't take them. The button is on the **Before you can finish this job** list (`closeBlockerActions`, static/js/jobs.js:549).

The request attaches the closeout list's files, or on a job from before the closeout list the older packet's (`_retainage_packet`, domain/__init__.py), and both are asked about and gated the same way: a file nobody has said which waiver it is waits for the answer, and an unconditional one takes an owner's reason (Round 1 hunt, r1c). Whoever can ask for retainage answers those questions on the request, and only there.

**Taps from start to done:** 4 (Ask for retainage and the confirm, then later Record retainage paid, Record), then the release's waiver (section 11).

**Where it could still be simpler:**
- The closeout documents hold back the ask for the money, not the Finish job warning: section 13.

**Bill retainage release (Nov 27).** Retainage can also be billed as its own pay app, for a client that pays retainage on a pay application rather than on a letter. The job page's **Retainage held** card has **Bill retainage release**: **Amount ($), blank for all**, **When** (**Substantial completion** or **Final**) and **Period to**, then **Draft the release** (`releaseCardHtml`, static/js/views/job-payapp-core.js; server `draft_retainage_release`, domain/payapp_core.py; route `retainage-release`, permission **Ask for retainage**). It drafts a pay app with no new work: its one line is the retainage released, its continuation sheet shows every line at its total to date with nothing this period, and on the summary line 5 comes down by the release and line 8 is the release. **Final** needs the work finished (Final pay app) and billed, and the closeout documents in, as the request does, and the closeout files go with it; a final release of all that is held is the final pay app (FINAL APPLICATION), so its conditional waiver is the final one. It is reviewed, signed and sent like any pay app; once sent, what it bills is no longer held, and its payment is recorded with **Record a payment**, which brings its lien waiver due (section 11): unconditional final when nothing else is open. While it is a draft, nothing else is drafted (Progress pay app and Final pay app say to send or delete it), **Ask for retainage** and **Record retainage paid** leave its amount out, and a signed credit can't come off the retainage it bills. It stays as it is when the job's Retainage % changes. An unsigned change order put on the bill meanwhile (**Bill now**) goes on the next progress pay app, not on the release, and doesn't hold the release up. A release is refused at send if it bills more than is held by then.


---

## 13. Finish the job

**Goal:** file a fully settled job away in Job history, with its job file.

```mermaid
flowchart TD
    A["Job page"] --> B{"Anything still open?"}
    B -->|"Yes"| C["Card 'Before you can finish this job': one line per thing, with a button only where the actions above don't already offer it"]
    C --> D["'Review & send' / 'Delete draft', 'Get CO N signed' / 'Withdraw', 'Draft pay app', 'Record a payment' / 'Accept $X short pay…', 'Record retainage paid' / 'Ask for retainage' or 'Open closeout documents', 'Send waiver': under the Next step or beside the line"]
    C --> OB["Overbilled: 'The client is overbilled by $X…' with 'Open PA-x' to pull it back, or 'Record refund or credit': what was done, 'Save'"]
    OB --> B
    D --> B
    B -->|"No"| E["Tap 'Finish job'"]
    E --> E1{"Closeout documents missing?"}
    E1 -->|"Yes"| E2["'Finish without closeout documents' lists them and asks for a reason; the override is kept with who, when and why"]
    E1 -->|"No"| E3["'Finish (job)? It moves to Job history and no more payments can be recorded.' 'Finish job'"]
    E2 --> F
    E3 --> F["The job page is its job file: 'Where this job stands', 'Job file' (contract, signed change orders, billed, received, retainage released, Started with 'Change', Finished), each pay app with its PDF, payments received (retainage paid among them), change orders, waivers sent (the retainage release's among them), the Job records and Activity"]
    F --> G["Off Open jobs, the job pickers, Money's Pay apps, Change orders, Unpaid, Payments and Closeout, and the Calendar; listed under 'Job history', on its client's card, and under 'Finished jobs' in the Job filter of the Activity log, Outbox, Everything received and Sent pay apps"]
    F --> DL["'Download job file': one zip of the records' files, the sent pay apps' PDFs, a summary (with the anticipated end date) and the activity"]
    F --> H{"More work, a late payment or a mistake?"}
    H -->|"Yes, and may finish and reopen jobs"| I["'Add more work': 'What is the new work?', 'Add more work': the same job opens again"]
```

Code: the card in `views.job` from `close_blocker_items`, domain/__init__.py:247 ("A lien waiver is still due." until every paid pay app's and every retainage release's waiver is sent), buttons `closeBlockerActions`, static/js/jobs.js:549, less those the Next step and the actions above already show (Round 1, item 6: the list stays, the duplicate buttons go); **Finish job** static/js/jobs.js:131 and its warning and confirm `close` static/js/views/job.js:525 (missing closeout documents need an override with a reason, kept as `closeout_override` and in the activity log; Round 2 decision 4, Stephen, 10 Nov); server `close_job`, domain/__init__.py:4151. Overbilled comes from `job_money`, domain/__init__.py:145: work billed past the contract and signed change orders (a credit signed after the bill went out, say). **Record refund or credit** is `overbilling-settled` static/js/views/job.js:484, server `settle_overbilling`, domain/__init__.py:6167: what was done is required, kept and in the activity log, and the job can then be finished. The job file `archiveHtml` static/js/views/job.js:183 (J9) with **Change** for the start date (`save-start` static/js/views/job.js:499); **Download job file** GET /api/jobs/<id>/archive/job-file.zip, `job_archive.build` job_archive.py:87 (anyone signed in to the company); **Add more work** in `views.job` (`reopen` static/js/views/job.js:493), server `reopen_job`, domain/__init__.py:4162 (the Finish and reopen jobs permission, `JOB_ACTION_PERMS` domain/profiles.py:54); the open jobs `openJobs` static/js/jobs.js:641, used by Money's lists and `views.calendar`; the job filters on pages of records `jobFilterOptions` static/js/jobs.js:686 (open jobs, then "Finished jobs"); a job with only drafts deleted before they were sent and no payments can be deleted instead (**Delete job** under Edit job, `can_delete_job` domain/__init__.py:5724).

**Taps from start to done:** 2 (Finish job, the confirm).

**Where it could still be simpler:**
- The Job filters on the pages of records offer only jobs finished in the last 90 days; an older job's records are in its job file under Job history.

---

## 14. The Dashboard routine

**Goal:** open one page, see everything waiting, who has it and when it is due, and handle it top to bottom. Each person gets their own rows by email each morning there is something due: an owner gets what is assigned to them and what nobody has; a member gets what is assigned to them.

```mermaid
flowchart TD
    A["Open Duracash: Dashboard"] --> T["Card 'To do': Activity, Job, Ball in court (Us or Client), Assignee, Due (a one-person team has no Assignee or Due box)"]
    T --> T1["Filters: 'Mine' or 'Everyone'; 'Today', 'This week' (first), 'This month', 'Date range'. Overdue rows always show"]
    T --> T2["'Add task': what needs doing, Job (with an open job), Assignee (with a team), Due, Ball in court as two buttons, Us or Client"]
    T --> T3["Pick a name in a row's Assignee box: saved at once ('Assigned.'); change the date in its Due box: saved at once ('Due Nov 3, 2026.'), cleared puts the row's own date back"]
    T1 --> C["Rows most urgent first, three at a time ('and N more'); a task added by hand has 'Done'"]
    C -.- B["Below the card: Done, not billed · Outstanding · Held back, still owed · Billed this month (two by two on a phone), then the fold 'Results · sent to paid: N days median'"]
    C --> D{"Row"}
    D -->|"'Didn't go out'"| D1["Tap 'Send again' (where the server sends mail)"]
    D -->|"'Job's done?'"| E["Tap 'Final pay app': the box with the amount, or 'Just file the message'"]
    D -->|"'Needs supporting documents' or 'Blocked'"| G["The job's blocker button: lands on the pay app at the item, or the change order, section 7"]
    D -->|"'Ready to send'"| F["Tap 'Review & send': section 8"]
    D -->|"'With the client'"| F2["No button: waiting for their answer on the draft"]
    D -->|"'Waiver due'"| H["Tap 'Choose waiver and send', section 11"]
    D -->|"'Due soon' (the client's cutoff within 5 days)"| I["Tap 'Progress pay app': the job's Next step"]
    D -->|"'Not billed' or 'Not billed yet'"| K["Tap 'Draft pay app' or 'Progress pay app'"]
    D -->|"'Closeout', 'Retainage', 'Before you finish' or 'Ready to finish'"| RF["Tap 'Open closeout documents', 'Ask for retainage', 'Record retainage paid', 'Open job' or 'Finish job': the job's Next step"]
    D -->|"'Follow up'"| J["Tap 'Send follow-up', or 'Note a conversation' (New job record)"]
    D -->|"'Past due' (Georgia prompt pay, by the dates entered)"| PP["Tap 'See the dates' (section 9a), or 'Dismiss'"]
    D -->|"'No job record' (none yesterday on a job being worked)"| NR["Tap 'New job record', or 'Dismiss for today'"]
    D -->|"'Change order' (signed, no work recorded)"| CW["Tap 'New job record': its change order work open; red when the pay app is due within 3 days. Or 'Dismiss'"]
    D -->|"'Approved'"| J2["No button: waiting for the date the client gave"]
    D -->|"'Inbox'"| L["Check the kind after the button ('as Lien waiver'; change it if wrong), then tap 'Add to This Job'"]
    D -->|"'Reminder' (fired in the app)"| RM["Tap 'Open' (it is read, and you go there) or 'Mark read'"]
    D1 --> M{"More rows?"}
    E --> M
    F --> M
    G --> M
    H --> M
    I --> M
    J --> M
    K --> M
    L --> M
    RF --> M
    RM --> M
    PP --> M
    M -->|"Yes"| C
    M -->|"No"| N["'Nothing is waiting on you.'"]
```

**A pay app that waits for a signature (Dec 24).** Once its documents are in, each person who must sign it and hasn't signed this version sees **To sign**, "PA-… for (job) needs your signature", with **Review & sign**, which opens the pay app at the signing form. Everyone else sees **Waiting for Ana's signature** (two names, or "3 signatures") instead of **Ready to send** until all have signed; someone who signs and sends sees the row to sign only. A change to the pay app clears the signature, so the row comes back. It is the approver's own row: under Mine, with their name where the Assignee box would be, and it can't be given to someone else (**Due** can be set; it has none of its own, so it is for today whenever the client's cutoff is). Their daily email has the same line. While the client wants changes to a draft, nobody is asked to sign it yet; once the draft has changed since (its amounts, lines, period or files, `pencil_fixed`), they are. For a fix the draft doesn't show (an address), or changes the client dropped, **Fixed, ask for signatures** (`pencil-fixed`, `ask_for_signatures`) on the pay app's page, the job and the To Do row asks them; signatures already given stay, and it is in the activity log. A due date set on the row to send while it waited goes once everyone has signed. Code: kind `sign` and the `ready` row's `waits` in `domain.today_rows`, whose rows go to whom `rows_with_perms`, the words `signature_words` (the job page's `nextStepWords` says the same).

Two reminders from the job records (Stephen, Nov 26), each with **Dismiss** (`dismiss-row`, `domain.dismiss_row`, kept by the row's key in `state["dismissed_rows"]`): **No job record**, "No job record yesterday on (job)" for a job being worked (open, not marked done, started by then, and keeping job records: it has at least one) with no job record on the business day before today (weekends and US federal holidays skipped; Monday looks back to Friday), dismissed for that day only (`record_missed_on`). Today is the viewer's own day: the page sends it as `X-Duracash-Today` with `/api/state` and every change (`light_snapshot(today=...)`), and a record counts for the day it was saved for (`record_day`), so a US evening isn't read as tomorrow (Nov 27); and **Change order**, "Change order N (title) approved but no work recorded against it" for a signed change order no diary entry's change order work names, no record is tied to, with nothing in the field on its schedule lines and not billed (`cos_without_work`; a credit or $0 change order has no work to record and is left out, Dec 23), red and near the top when the job's pay app is due within 3 days. Both are in `domain.today_rows` and so in the daily email.

The rows and the job page agree: `domain.today_rows` gives one next step per job, in the order of the job page's `jobActions`, in its words, with its button's label. A row that needs more than a tap opens the job at its **Next step** card (`OPENS_JOB`, `ACTIONS` static/js/today.js:22; **Before you finish** opens at **Before you can finish this job**). A follow-up is a row of its own beside that job's other row. Rows that wait on the client say so: **With the client**, **Approved**, and a retainage ask already made (ball in court Client, due the day it can be asked again). A reminder fired in the app (Settings, My account, Notifications, section 18) is a **Reminder** row for the person it is for, under Mine too, with **Open** and **Mark read** (`reminderItems` static/js/views/automations.js:40, `rowButtons` static/js/today.js:58); one about dates or a held-up pay app on a job that already has its own row is left off.

On a phone each row is the job's name, the pill, one sentence and one button (the Job column is hidden there, so the name leads the row, Round 1 acceptance item 15); the four money tiles sit two by two, and each job is one line with its name, its pill and what it is owed (Round 1, item 17). Above the card, the setup checklist counts what it numbers and starts with **Create your first job**; its optional steps fold under **Optional steps (N)**, and an unconfirmed email is one plain line under the heading, not a red banner (`onboardingHtml` static/js/views/today.js:191, item 9). **Results**, once a tab, is a fold under the tiles once a pay app has gone out, its line the sent-to-paid median (`resultsHtml` static/js/views/today.js:276, item 19); `/dashboard/results` opens it. With one person on the team the To do card has no Assignee or Due box, and Add task drops Job with no open job and Assignee (the task is still the adder's).

Code: the rows and their order `domain.today_rows`, domain/__init__.py:2591 (one rule set for the Dashboard and the daily email `daily_digest` domain/__init__.py:2770, sent per person by `_digests`, monthly.py:140; finishing rows go in the email once a week, every seventh day from the day the work was marked done, or Mondays for an older job, `WEEKLY_DIGEST_KINDS` and `_digest_week_day` domain/__init__.py:2759, and stay on the Dashboard every day); each row's key, due date, ball in court and assignee `decorate_rows`, domain/tasks.py:50 (assigned with `assign_row` domain/tasks.py:254, tasks added by hand `add_task` domain/tasks.py:178, `edit_task` domain/tasks.py:197; `set_task_done` domain/tasks.py:236; routes `/api/tasks…`, handlers `_task_change` server.py:2013; a team member removed: `reassign_open_tasks` domain/tasks.py:295, which moves their open tasks, their rows and the jobs they were assigned to the owner who removed them, called from `_p_team_remove` server.py:2139); one list and the period filter `todoItems` / `periodRange` / `inPeriod`, static/js/tasks.js:35; drawn by `todoHtml` / `rowButtons` / `assignSelect` / `dueInput`, static/js/today.js:91; the card `todoCardHtml` static/js/views/today.js:78 with **Add task** `taskFormHtml` static/js/views/today.js:62 (an Inbox row's kind select, which starts at the kind the Inbox guessed, `inboxKindSelect` static/js/today.js:50, sent as the row's `item_kind`); Dashboard page `views.dashboard`, static/js/views/today.js:310 (metrics, Results and the jobs table under the card); the "Job's done?" box `inbox-mark-done` static/js/views/inbox.js:520. The daily email is turned off in Settings, Company: **Daily email of what's due**. A row with no date of its own is sent with a blank due date and is due on the person's own today (`todoItems`; the server's day is UTC, already tomorrow on a US evening); the same goes for a new job's start date and a Diary entry's day, which take the date the page sends (`local_today` domain/jobinfo.py:100). A due date set by hand is kept with the row's own date at the time (`row_due`) and stops applying when the row comes back with a new one (`_override_holds` domain/tasks.py:75); `prune_assignments` domain/tasks.py:100 drops those and the assignments of rows that are gone before every save. The daily email lists a "due soon" row as soon as it shows, so the pay app can be got ready before the cutoff; only a row whose date was set by hand waits for that day (`due_now` in `daily_digest`).

**Taps from start to done:** 1 to 2 per row. A typical week with one send, one follow-up and two filings is about 6 taps with the confirms.

**Where it could still be simpler:**

**Money owed** (Siteline comparison, item 6; `owedCardHtml` static/js/views/today.js): under the money tiles, every pay app out for payment, soonest expected first, with what is owed and the expected date and why; one past its expected date is flagged "N days past expected". The date (`predicted_pay`, domain/paydate.py) is, in order: the date the client gave when approving it on their page; sent + the client's median days from sent to paid over its paid pay apps; the due date from its payment terms (or sent + the terms in days); sent + the playbook's "days they usually take to pay" (default 14, 21 for a GC). Calendar days, as the due date and follow-ups count them.
- A pay app ready to send is due on the client's next cutoff, so with a cutoff weeks away it shows under **This month**, not **This week**.

The Calendar starts with **Tasks** (T6): the same items and the calendar's dates in **This week**, **Next week**, **This month** or **Custom**, each opening its day, with **Add task** (`tasksBlockHtml`, static/js/views/today.js:103).

---

## 15. Client playbook

**Goal:** keep each client's rules (who signs off, where pay apps go, follow-up timing, the supporting documents list) right, since they drive every pay app and follow-up. A complete playbook is the client's name and type, who signs off, the billing email and a phone number; the rest has defaults.

```mermaid
flowchart TD
    A["Jobs: 'Client playbook'"] --> B{"Any clients yet?"}
    B -->|"No"| C["'No clients yet': 'Add client', or one is added with its first job"]
    B -->|"Yes"| D["Open a client card"]
    A --> AC["'Add client' ('Import a contract' fills it): Client name, Client type (starts on Choose…), Who signs off on your bills (starts empty), Email for pay apps, Phone, all required; Pay apps due by, Payment terms, days, the supporting documents checkboxes"]
    AC --> AN{"Nearly the same name as a saved client?"}
    AN -->|"No"| AD["Client added"]
    AN -->|"Yes"| AQ["'Use ABC Builders' opens that client's card; 'Keep “ABC Builders Inc” as a new client' adds it"]
    D --> JB["Open jobs and Finished jobs: each job with its code, contract number, contract total, a 'Contract' link to its newest contract file and 'Add contract'"]
    D --> E["Open, 'Contact and billing': Client name, Client type, Who signs off on your bills, Email for pay apps, Phone, Pay apps due by, Payment terms, days, Usual retainage % (blank: the client type's, shown in the box)"]
    E --> E2["Folds with a one-line summary: 'Supporting documents' (the list ticked: a box per usual item, each pay app and at closeout, Other, Nothing needed; They send pay apps back when) and 'Follow-ups and copies' ('Every 7 days · CC …': Days between follow-ups, Days they usually take to pay, Also email (CC), Also email from the third follow-up)"]
    E2 --> F["Tap 'Save client', the full width of the card"]
    F --> G{"Days 1-365, due day 1-31, retainage 0-20 or blank, real emails and phone, something ticked or Nothing needed; signer, email and phone not cleared?"}
    G -->|"No"| H["Red note under the box"]
    H --> E
    G -->|"Yes"| I["Saved; a blank optional box clears it"]
    D --> J{"Duracash learned something?"}
    J -->|"Suggested item"| K["'Add to the supporting documents?': 'Add to supporting documents' or 'Dismiss'"]
    J -->|"Measured days to pay differ by 2+"| L["'Use N days' (only for 1 to 365 days)"]
    D --> MG["'Same client as another one?': 'Merge into', 'Merge', confirm"]
    D --> DL{"An owner, and no job uses this client, finished jobs included?"}
    DL -->|"Yes"| DY["'Delete client', confirm 'Delete client'; the Activity log notes it"]
    DL -->|"It has jobs"| DN["'A client with jobs can't be deleted, finished jobs included. To remove ABC Builders, merge it into another client.' (With no other client: 'Its jobs need it.')"]
    JP["Job page, card 'Supporting documents for this job'"] --> JP1["The client's list, or this job's own: 'Change for this job', 'Save supporting documents', 'Use (client)'s list'. Applies from the next pay app and to a draft not yet sent"]
    MS["Job page, a job made under the rule, client incomplete"] --> MS1["'(Client)'s Client playbook is missing (what). A pay app can't start or go out until it is added.' 'Open Client playbook'"]
```

Code: page `views.playbook`, static/js/views/clients.js:165 (**Add client** `add-payer` static/js/views/clients.js:313, server `add_payer` domain/__init__.py:3245; **Save client** `save-playbook` static/js/views/clients.js:267, server `update_payer`, domain/__init__.py:2983; the jobs `clientJobsHtml` static/js/views/clients.js:84, asked for when the card opens from GET /api/payers/<id>/jobs, `payer_jobs` domain/jobinfo.py:218, finished jobs included (S10); the boxes `paperworkHtml` static/js/views/clients.js:99, built by `paperworkChoices` static/js/jobs.js:735 from the server's standard catalog `PAPERWORK_ITEMS` domain/__init__.py:4608, saved as the comma list the server reads, `parse_packet_text` domain/__init__.py:4266 (S11); **Import a contract** as on New job (S12); **Merge** `merge-payer` static/js/views/clients.js:358, server `merge_payer`, domain/__init__.py:3299: the jobs move, and so do the removed client's document requirements, compliance documents and own forms, a form only where the client that stays has none of that type (Dec 23); **Use ABC Builders** / **Keep “ABC Builders Inc” as a new client** `ap-same-use` / `ap-same-keep` static/js/views/clients.js:348; **Delete client** `delete-payer` static/js/views/clients.js:353, shown by `deletePayerHtml` static/js/views/jobs.js:193 to those whose profile may edit client settings when `job_count` is 0, server `delete_payer` domain/__init__.py:3321). Every label has an (i) with the trade term (`FIELD_HELP`, static/js/help.js); the (i) is out of the Tab order and its words describe the box (Round 1, item 11).

The card is in three sections (Round 1, item 18): **Contact and billing** open, with the money in it, then **Supporting documents** and **Follow-ups and copies** as folds, each with a one-line summary and remembered (`playbookSection` static/js/views/clients.js:132), opened by themselves when a box in them is refused, and a full-width **Save client**. **Usual retainage %** (item 1) is the client's own figure, `retainage_pct`, 0 to 20; blank goes by the client type, whose figure shows in the empty box (`usualRetainage` static/js/views/clients.js:19, placeholder `retainage_default`). **Save client** sends it to `/api/payers/<id>/update` with the rest; a figure past 20 is refused under the box, here and by `update_payer`. It is what New job starts at for this client (section 3); jobs already made keep theirs. The read-only card shows it as **Usual retainage %**.

**How they take pay apps** (Dec 24; `takes_payapps`, `portal_name`, `portal_url` on the client): By email (the default, not stored), Through a portal (its name, and its web address if wanted) or On paper. With portal or paper, Review & send leads with recording the submission and the email is in a fold (section 8). The address is http or https only, with a host name and no user name or password in it (`clean_portal_url` domain/another_way.py), checked again before it is a link (`safePortal` static/js/submitted.js); the link shows its host and opens in a new tab.

Required playbook: `playbook_missing`, domain/__init__.py:3113; the boxes `PLAYBOOK_FIELDS`, domain/__init__.py:3092. A value saved can be changed, not cleared: `update_payer` refuses a blank signer, email or phone once it has one ("Enter the email pay apps go to, like ap@builder.com."), and Add client and New job refuse a client without them, so a client with no email only exists in data from before the rule. Such a client is asked for what it lacks the next time it is used for a new job, and its existing jobs aren't held up (Nov 3 Decisions 3 and 4). A job made under the rule has `playbook_required`, so `_need_playbook`, domain/__init__.py:3153, stops a pay app starting or going out while the playbook is incomplete, and the job page's card `playbookMissingHtml` static/js/views/job-paperwork.js:14 says what is missing with **Open Client playbook** `open-client-card` static/js/views/clients.js:335. Who signs off that only defaulted to the client's own name (`signer_defaulted`) starts empty on the card (`signerDefaulted` static/js/views/clients.js:16), so a plain save isn't an answer; typing it sends `approver_confirmed`, kept on the client until the signer changes.

Anticipated end date: on New job and Edit job (`anticipated_end_on`, `parse_end_date` domain/jobinfo.py:86: blank until known, never before the start date; a contract's completion date fills it). It shows in **Where this job stands** (`job_key_dates` domain/jobinfo.py:175), on the calendar feed while the job is open (`events` calendar_feed.py:43), in the Jobs CSV (`jobs_rows` exports.py:55), in the job file's summary (job_archive.py:47) and in Important dates reminders.

Per job: the card **Supporting documents for this job**, `jobPaperworkHtml` static/js/views/job-paperwork.js:26, server `set_job_paperwork`, domain/__init__.py:4403, keeps the job's own list (`paperwork_labels`), audited; **Use (client)'s list** goes back. A job on the older job-level list can't have its own. Public jobs: **Certified payroll** and **Notarized pay application** are items of the catalog, each with a record kind of its own, so a time sheet or the app's backup doesn't fill them (`PAPERWORK_ITEMS`). Tick them on the client, or for one job on this card.

Who can change a client: the Team page's **Edit company details, client settings and connections** (`company`). The server checks it on `/api/payers/<id>/update`, `/merge`, `/delete`, `/waiver-needed` and `/suggestion/<id>/add` or `dismiss` (`ROUTES`, server.py:3028). Without it the card reads only (`clientReadOnlyHtml`, static/js/views/clients.js:23): its settings as rows, a suggestion to read with no buttons, and no **Save client**, **Use N days**, **Needed after all** or **Merge**. Three things stay open to everyone on the team. **Add client** and New job make a new client, which changes no saved one. New job fills in what a saved client is missing, and so do **Save email** on Review & send and the boxes under **Still missing** on the read-only card, which is where **Open Client playbook** lands: `/api/payers/<id>/missing`, `fill_missing_client_details`, domain/__init__.py:3120, takes only the blank who signs off, email, phone or client type, refuses one already saved, and ignores every other setting. And **Client sent pay app back** adds its reason to **They send pay apps back when** and suggests a document (`learn_rejection`, domain/__init__.py:4140); the suggestion waits for someone with the permission.

**Taps from start to done:** 2 (open the card, Save client), plus 1 per suggestion.

Each client card with paid pay apps also says **Days to paid: median N days, average N days (N paid). On time N of N with a due date (N%).** (`payStatsHtml` static/js/views/clients.js, `client_stats` domain/paydate.py): on time is paid by its due date, or by the date the client gave; a pay app with neither isn't counted.

---

## 16. Team, permissions and signing in

**Goal:** bring people in with the right permissions, keep the company's deletion with one person, and sign in safely. The screens are the wireframes `Settings` and `TwoStep`.

```mermaid
flowchart TD
    A["Settings, Team"] --> B{"Your profile includes 'Manage the team and permissions'?"}
    B -->|"No"| B1["The team list and the profiles table, read-only"]
    B -->|"Yes"| C["'Their email', 'Profile', 'Invite'"]
    C --> D["They open the link, choose a password: they join with that profile"]
    B -->|"Yes"| E0{"Your profile is Owner?"}
    E0 -->|"No"| E1["The profiles table, read-only"]
    E0 -->|"Yes"| E["Permission profiles: 'New profile' or 'Edit'"]
    E --> F["Name it, tick what it can do, 'Save profile'"]
    F --> G["Pick it next to a person, 'Change'"]
    G --> H{"Would the company lose its last Owner, or the Company Admin stop being one?"}
    H -->|"Yes"| H1["Refused with the reason"]
    H -->|"No"| H2["Their rights change at once; the Activity log notes it"]
    A --> K{"You are the Company Admin?"}
    K -->|"Yes"| K1["'Hand it to' another owner, your password, 'Hand over'"]
    K -->|"Yes"| K2["Settings, Company, Your data: 'delete the company' opens its own page: password, company name, 'Delete everything'"]
    S["Sign in: email and password"] --> T{"Email set up on the server?"}
    T -->|"Yes, new device"| T1["'Code from the email'; 'Don't ask again on this device for 30 days'"]
    T -->|"Yes, but the code can't be sent"| T4["Not signed in: 'We couldn't send your sign-in code. Try again shortly.'"]
    T -->|"Yes, authenticator app set up"| T2["'Code from your authenticator app'"]
    T -->|"No"| T3["Signed in; My account opens with 'One more step: two-step sign-in' (or 'Not now')"]
    T1 --> U["Signed in"]
    T2 --> U
    U --> V["An hour without use: 'Signing you out in 2 minutes' with 'Stay signed in', then Sign in says why"]
```

**Starting templates** (Nov 26 walkthrough): **New profile** offers **Start from** Owner, Accountant or office, Project manager, Superintendent or Field (`TEMPLATES`, domain/profiles.py). One tap fills the name (Co-owner, Accountant, Project manager, Superintendent, Field, since Owner is the built-in profile's) and ticks that template's permissions, with a line saying what it covers; every box and the name stay editable before **Save profile**, and the profile can be edited after like any other (`profile-template`, static/js/views/settings.js). The Owner template holds every permission but is not the Owner profile, so it can't change owners or delete the company; Field holds none beyond what everyone does (job records, drafts, documents).

**Everyone's notifications** (Nov 26 walkthrough, agreed wording: "The master account will have overall ability to change any and all settings of all users including notifications, but if a user makes changes then those settings will work too."). Whoever holds **Manage the team and permissions** sees a **Notifications** column on Team: how each person is reached (In the app, Email, Text) and either **Their own choice**, **As (name) set them**, or **Changed by them** with each difference from what the team last set ("Email off for Important dates"). **Set** on a row, or **Set notifications for everyone**, opens the kinds by channel and **Save notifications** (`POST /api/team/reminders` {user_ids, prefs}, `_p_team_reminders` server.py; `auth.set_team_reminders`, audited "(name) set the notifications of …"). Only an owner sets an owner's; your own are on My account. The last change wins: the person's own change on My account applies, and the owner's next change applies again. What the team set is kept as `reminders_team` on the person's account (`reminders.team_view`, `reminders.changes`). A Text ticked for someone who has not added and confirmed a mobile number waits ("Texts wait until …"): texts still go only to someone who agreed to them themselves (`sms.send_to_member`), and that waiting Text doesn't stop the person saving the rest of My account. Their Notifications card says who set them and when.

Code: Team page `teamView`, static/js/views/settings.js:252, with `teamCardHtml` static/js/views/settings.js:83 (**Change** `team-profile` static/js/views/settings.js:662), `profilesCardHtml` static/js/views/settings.js:121 and `profileFormHtml` static/js/views/settings.js:136 (**New profile**, **Edit**, **Save profile** `profile-save` static/js/views/settings.js:674, **Delete** `profile-delete` static/js/views/settings.js:685; shown to owners only, `ownerMe()`), `adminCardHtml` static/js/views/settings.js:151 (**Hand over** `admin-hand-over` static/js/views/settings.js:689). The permissions and the job action each needs are `PERMISSIONS` and `JOB_ACTION_PERMS`, domain/profiles.py:54 and domain/profiles.py:54. Round 1 (item 2) added **Change a job's contract, change orders and mark work done** (`manage_jobs`): Edit job, Final pay app and Undo done, signing a change order on paper, withdrawing one and billing one before it is signed (Bill now) take it, and a schedule of values saved as the new contract amount does too (`_may_change_contract`, server.py:3275; setting up a brand-new job's schedule and contract at New job doesn't, section 3). Owner holds it; Member doesn't, and keeps records, conversations, drafts, progress and documents. A profile of your own made before it existed gets it when it held **Delete drafts, pull back sent pay apps and accept short pays** or **Finish and reopen jobs** (`grant_manage_jobs` domain/profiles.py:231, the migration step `_round1_manage_jobs` migrations.py:271, schema 13 to 14, safe to run again). Every way to them is gated, not only the job page's buttons (Round 1 hunt, `tests/test_hunt_r1.py` reads server.py for each call): the Inbox's mark-done on a message that says the job is done (`_m_inbox`, server.py:1973; the Inbox and the Dashboard's **Job's done?** row show the button only to those who may, and anyone can still file the message), and a signed change order uploaded with the file (`_import_file`, server.py:2262): without `manage_jobs` the copy is filed to the change order as its backup with who signed it and when, the change order stays pending, and the answer and the change order say "Someone who can approve change orders has to mark it signed." (`file_signed_co_copy` domain/__init__.py:3842, history "Signed copy filed"). The page hides those buttons for anyone without it, as for the other gated actions; the server checks `has_perm` on every route flagged perm= (`_run`, server.py:977, the check at server.py:1005; owner=True routes at server.py:1002, refused with "Only an owner can add, change or delete permission profiles.", `OWNER_ONLY`) and `may_take` on every job action (`_m_job_action`, server.py:2854), and the page hides the same through `mayTake` and `ACTION_PERM`, static/js/jobs.js:442-456, and `can`, static/js/app-core.js:484. Profiles are saved by `_p_profile_save`, server.py:2166 (`save_profile`, domain/profiles.py:160), on owner=True routes, server.py:3061-3063, so only the Owner profile adds, changes or deletes them (A4); a person's profile by `set_role`, auth.py:1078; the Company Admin is `_admin`, auth.py:935, handed on by `hand_over_admin`, auth.py:1150, and the only one `_p_account_delete` lets through, server.py:2156; the delete page is `deleteCompanyView`, static/js/views/settings.js:263. Signing in: `_p_login`, server.py:1541, asks for an emailed code when `_email_code_due`, server.py:1598 (`login_code_check` and `remember_device`, auth.py:1299-1318); a code that can't be sent (`_send_login_code`, server.py:1609, off the shared hourly limit) gives no session; five wrong codes drop the live ones (`_wrong_code`, auth.py:715), and the count of wrong tries clears only once every step has passed (`login_succeeded`, auth.py:543); a password reset (`reset_password`, auth.py:782) forgets remembered devices; the code step on the landing card, static/js/views/auth.js:79-88; with no mail on the server the setup card comes first (`twoStepCardHtml`, static/js/views/settings.js:342, **Not now** `2fa-later` static/js/views/settings.js:729). **Change password** opens `passwordView`, static/js/views/settings.js:376 (**Email me a code** `pw-code`, server `_p_password_code`, server.py:1828). Appearance is `appearanceCardHtml`, static/js/views/settings.js:327, saved with My account's one **Save** (`save-account`, static/js/views/settings.js:744) through `_p_appearance`, server.py:2204, and applied by `applyAppearance`, static/js/theme.js:24, to the dark palette and accents in static/styles.css:816. The idle sign-out is `session_check`, auth.py:600, and static/js/idle.js.

**Taps from start to done:** a new profile and a person on it: 4 (New profile, Save profile after ticking, pick it, Change). Sign in from a new device with email codes: 2 (Sign in, then Sign in with the code).

---

## 17. New job record

**Goal:** one form for what happened on site and the day's documents: delivery tickets, progress photos, time sheets, invoices, inspections. It replaces the daily record and the old "add a note to the record".

```mermaid
flowchart TD
    A["Jobs, New job record; or 'New job record' on a job page, a row of Open jobs or the Job records card (that job picked)"] --> B["Open: Job, Date (today, or a day gone by), Diary, Weather and a note, Materials used or installed, and the Time sheet: a row per person (a team member, or 'Someone else' typed), Hours (numbers only), 'Add a person', the total"]
    A -->|"Say it instead of typing"| W1["'Tell us about the day' at the top: tap the box and the keyboard's microphone, talk (or type), then 'Fill in the record'"]
    A -->|"It is on paper"| P1["Where the server reads photos: 'Read a photo of the page' (the camera) or 'Choose a photo or PDF', in the same card"]
    P1 --> P2["Its line says 'Sending the photo…', 'The reader is busy: 2 files before yours.', 'Reading the page…', with 'Cancel'. The form can be filled in by hand all the while"]
    P2 -->|"Read"| P3["Its words go in the box. Figures put right or in doubt are listed: 'Check these against your page'"]
    P3 --> W2
    P2 -.->|"Can't be read, too slow, or offline"| P4["The line says why, and 'You can fill in the form by hand.' The photo is still saved with the record unless 'Remove' is tapped"]
    P4 --> B
    W1 --> W2{"The words name another job than the one picked?"}
    W2 -->|"Yes"| W3["'Which job is this for?': a button for each"]
    W3 --> W4
    W2 -->|"No"| W4["The form below is filled in. Each box says 'from: …'; the ones to look at are highlighted and say Check and why. A box already filled in by hand is only replaced after 'Replace'. A quantity that fits several lines asks 'Which line is it?'"]
    W4 -->|"Nothing is saved yet"| B
    B --> Q0{"The job has a schedule of values?"}
    Q0 -->|"Yes"| C1["Open too, 'Quantities put in place today': per line Done so far and Today in its unit; a lump-sum line asks '% done to date' ('Work done to date' when every line is lump sum)"]
    C1 -.->|"More than the line has left"| C1O["'2 EA is more than the 1 EA left on Sink.' under the box, then 'Record it anyway?': 'Record anyway' keeps it (what fits is added, the rest stays on the record), or Cancel to fix it"]
    C1 -.->|"A lump sum below what is recorded"| C1R["Refused under the box: '(line) is at 40% done already. Enter that or more, or lower it with Correct field total on the job's Schedule of values card.'"]
    Q0 --> C{"Tick boxes"}
    C1 --> C
    C -->|"Change order work"| C2["Change order (or 'New work, not priced yet'), Hours, Work done; 'Add another'"]
    C -->|"New punchlist items"| C3["One item per line"]
    C2 --> D
    C3 --> D
    C -->|"None"| D["A row of chips: '+ Delivery ticket', '+ Photos', '+ Invoice', '+ Inspection', '+ Conversation / note with client', '+ Other'. A chip opens its section; tapped again, another row"]
    D --> D1["Each row: its own boxes, 'Take a photo' (it becomes 'Take another photo' until 'Done'), 'Choose files', and 'Remove' (what was typed below it moves up)"]
    D1 --> E["Tap 'Save job record'"]
    E --> F{"A job, and a diary entry or a document?"}
    F -->|"No"| G["'Pick a job.' or 'Write the diary entry, or add a document.' What is typed stays"]
    G --> B
    F -->|"Yes"| H["Files go up first, then the save. 'Saved to (job): 1 diary entry, 2 delivery tickets, 1 invoice.'"]
    H --> I["Each file is one job record of its own kind; the diary is a record labelled 'Diary entry (date)'. The form empties, on the same job"]
    H -.->|"Quantities can't be added"| QX["Saved anyway; the toast and 'Recent diary entries' say why. Otherwise they add to the field totals (section 4)"]
    A -.-> CV["'+ Conversation / note with client': section 9"]
    I -.-> ED["Job records card: 'Edit' on a diary entry opens this form again, 'Edit job record', filled in with every part; 'Save changes' or 'Cancel'"]
    A -.-> RC["'Recent diary entries': crew, weather, materials, what each section held, links to files"]
```

Code: the form `views.daily`, static/js/views/daily.js:62 (Round 1, item 15: the Diary, crew, weather and quantities open; the tick boxes `SECTIONS` static/js/views/daily.js:31 for change order work and punchlist items, `sectionHtml` static/js/views/daily.js:138; the document sections `RECORD_SECTIONS` static/js/views/daily.js:39, opened from the chips `recordChipsHtml` static/js/views/daily.js:125 and shown whenever something is in them, `sectionOpen` static/js/views/daily.js:116, `recordSectionHtml` static/js/views/daily.js:103; **Take a photo** takes several, `multiple` with `capture`, then **Done** shows "N photos" with **Add more**, `filePickers` static/js/views/daily.js:90); **Save job record** `daily-save`, `saveRecord` static/js/views/daily.js:380; files go up one at a time `uploadDailyFiles` static/js/views/daily.js:310 with `for_job_record=1`, so a second Save doesn't upload them again and only the person's own waiting files can be filed (`hold_for_job_record` domain/daily.py:342, `_may_file` domain/daily.py:352); what a Save made `savedWords` static/js/views/daily.js:291. Server `add_daily_record` domain/daily.py:293 (every field checked by `clean_daily_details` domain/daily.py:109; the record's label `Diary entry <date>`, with any quantities; the note read out by `daily_record_note` domain/daily.py:257). Delivery tickets and time sheets share the kind `ticket` with a `ticket_type`, domain/daily.py:46, so they group apart on the job (section 5); a delivery ticket is suggested for **Daily tickets**, a time sheet for **Time sheets**, and either for the older **Daily tickets and time sheets** item (`_fits_ticket_type`). The stored kind, the address and the ids keep the word "daily".

Quantities (`dailyBody` static/js/views/daily.js:253): a unit line takes the quantity put in place today and adds it to the field total. A lump-sum line asks **% done to date**, the figure a foreman knows, and the page sends it with `to_date: true`; `clean_daily_details` records the step up from the line's field total (`sov.field_total`), to a tenth of a percent: 40% recorded and 65% typed adds 25%, and the note reads "(line) 65% done to date (+25%)" (`_qty_words` domain/daily.py:239). The same figure again adds nothing, and the record is still saved with its diary. A figure below the field total is refused under its box, pointing at **Correct field total** on the job's Schedule of values card (section 4), which is where a total is lowered. The floor is what the field recorded, and on a line with nothing recorded yet, what pay apps that went out billed: a % typed on a draft is the pay app's own, never the floor, even after the draft is deleted (`_field_floor` domain/daily.py:550, Round 1 hunt). On a schedule with lump-sum and unit lines the card heads **Work done**, its column **Today, or % done to date**, each row labelled as it is sent, with "A quantity today adds to the job's totals; a % is done to date." (`quantitiesNote` static/js/views/daily.js:131); on lump-sum lines only it says "They set the job's % done to date.", and the save says "The job's % done to date is updated." A lump sum past 100% keeps the rest on the record, as a quantity past what is scheduled does. A page from before this, which sends no `to_date`, keeps the old meaning, % done today.

**Tell us about the day (Dec 22).** The box at the top of a new record (not on Edit) takes the day in someone's own words: dictated with the keyboard's microphone, or typed. **Fill in the record** posts them to `POST /api/record-words` (`_p_record_words` server.py: `{text, job_id, today}`, 5,000 characters, whoever may save a job record), which answers `{job_id, draft}` and saves nothing. The reader is `read_day`, domain/record_words.py: rules and word lists on this server, with no outside service. It cuts the words into clauses, with or without punctuation, and reads people and hours, the day, weather, quantities and % done against the job's schedule of values, deliveries, materials, change order work, conversations with the client, inspections, photos and punchlist items. Each value carries the words it came from and `sure` or `check` with why; work, and whatever isn't understood, goes into the Diary as it was said, and with everything placed the Diary is the whole text. "Not", "waiting on", "tomorrow" and the like keep a sentence in the Diary only, and so do things bought, ordered, billed, returned or carried: only work in place is a quantity.

The rule for every figure: it may be missing, or filled in and marked Check, but never wrong and unmarked (Dec 23). `_second_look` leaves a figure unmarked only when what is said around it is words the reader can place: "one is cracked", "but only 6 here", a loose number, "so far", "about", a guess, a range, part of the work ("primed", "taped"), two days or another job in the telling each make it Check, with the reason. A figure corrected as it is said ("8 hours, no wait, 7") is the last one, marked Check. A figure that fits several lines keeps its doubt on whichever line is picked. `tests/day_sayings.py` holds 638 sentences with what each person meant; `python3 tests/test_day_sayings.py report` counts what comes back wrong and unmarked.

The page (static/js/daywords.js) puts the draft in the form (`applyWords`), asks once before replacing what a person typed, offers the lines a figure could be on (`pickLine`), and asks which job when the words name another (`answerJob`). The same words corrected and read again take the place of the first ones; other words add to them (`sameWords`), hours and quantities added together and marked Check, and a row the person corrected is left as they made it. If the record is saved, left, given to Edit or moved to another job while words are being read, the answer fills in nothing; Save waits until they are read. Words changed after the last Fill in make **Save job record** ask: Fill in again (which then waits to be looked over), Save as the form is, or Cancel. A job finished meanwhile leaves the job to be picked. **Save job record** saves as always, with the words kept on the diary entry as `said`, shown as **What was said** in Recent diary entries, on the job's Job records and on Edit, which never changes them. They are not part of the record's note, so they don't go out with a pay app.

**Typed work is kept on the device (Dec 24).** New job record, New job and the schedule of values editor are kept in this browser (localStorage, static/js/typed.js) 0.6 seconds after typing stops and when the page is left, per person, company and form (and per job for a job record and a schedule). Nothing new goes to the server and nothing is ever saved by itself. After a reload, a closed tab, a lost signal or an idle sign-out, the same person signed in again finds the form filled in under "Pick up where you left off: typed today at 2:14 pm", with **Start over** (`typed-over`, asks first). Moved to another page of the app and back, New job and another job's record wait as one line with **Pick up where you left off** (`typed-open`).

- What may be kept is a list, `KEEPS` in typed.js; a box added to a form isn't kept until it is put there. Not kept: New job's Notes (the box asks for a gate code), an imported contract, files (only their names, for "Add the photo again: roof.jpg."), and rows under Other of a payroll, waiver, contract, notarized or pay app kind. The sample company keeps nothing.
- Changed meanwhile: quantities and schedule lines go back by line id only (`dayAgainst` typedday.js, `scheduleAgainst` typedsov.js). A line taken off, or a schedule figure someone else changed, stays as it is on the server; what was typed is listed under the line with **Copy**. A line whose % moved on is marked Check. A finished job leaves Job to be picked again.
- A save whose answer was lost keeps its one-time id with the typed work (static/js/sends.js), so saving again after a reload records nothing twice. The server knows an id for 24 hours; after 23 the line says to check Job history (or Open jobs) first.
- Cleared by the save, Cancel, Start over, 14 days, and **Log out**, which first names what isn't saved. An idle sign-out keeps it and the sign-in page says nothing about it. Reset company data and deleting the company clear everyone's on that device. At most 150,000 characters each and 400,000 in all, the oldest dropped first; a full or blocked store changes nothing about typing.
- Two tabs: the newest typing is what is kept, and neither tab's boxes change. Edit on a saved record isn't kept. Tests: tests/js/kept-typing.test.mjs, tests/e2e/steps/96-kept-typing.mjs.

**Read a photo of the page (Dec 22).** Beside the words box, only where the server's OCR is on and not on the demo (`reads_photos` in `/api/auth/me`, `day_pages.available`). A JPEG, PNG, WebP or PDF goes to `POST /api/import/file?day_page=1` (the usual storage cap and hourly limits; HEIC and other types are refused in words) and waits as `state["day_pages"]` for the person who sent it: it is not in the company's files, pages or export, and `GET /api/day-pages/<file id>` answers that person only, with how far the reading is and then the text. The reader takes it before files nobody is waiting for (`ocr.enqueue(first=True)`). `page_words.tidy` (domain/page_words.py) joins lines and hyphenated words, puts right a figure only where one reading is possible ("B hrs" is 8, "4OO SF" is 400) and lists what could be two ("S hrs", "85 hrs") without changing it; the list shows under the box, and `page_words.mark` has every box from a page say Check, repaired or not, since a misread digit looks right. **Edit** on a saved record asks before it deletes a photo still waiting. The page (static/js/daypage.js) puts the text in the box and runs `fillFromText`, each page adding to the ones before; if the person went on by hand meanwhile, or left the page before it was read, the words wait for **Fill in from this page** (words already in the form come back with it and aren't added twice). A page hardly any of which is words goes in the box to correct and fills in nothing. After 3 minutes the line offers **Check again**. **Save it as** is Diary page (a note labelled "Diary page") or Delivery ticket (on the delivery row it was read into); **Save job record** files it (`day_pages.file_pages`), read or not. **Remove** and **Cancel** delete it at once, and one left without a job record is deleted after 24 hours (`day_pages.run`, the hourly loop).

**Time sheet (Nov 26).** The crew count box is gone; the time sheet is rows of crew member and hours, a team member from the dropdown (`/api/team`, `teamUsers` static/js/views/jobs.js) or **Someone else (type the name)** for a worker from outside the company, hours numbers only, with the total under it (`timeSheetHtml`, `crewRows`, `crewTotal` static/js/views/daily.js). It is sent as the `time_sheets` entry's `crew: [{name, hours, member_id}]` and saved as one record of kind `ticket`, `ticket_type` time_sheet, labelled "Time sheet: 2 crew, 12 h", with `crew` and `hours_milli` on it (`clean_record_entries` domain/daily.py); the diary entry's crew count and names come from its rows (`_crew_from_sheet`). An entry with `who` and `hours` (an older page, case_company.py) and a `crew_count` sent with the record still work.

**More than a line has left (Nov 26: 2 sinks on a 1-each line went through).** The form's save (`POST /api/jobs/<id>/daily-record`, and Edit) refuses a quantity past what the line has left with `over_schedule` (each line, what was typed and what is left) and the words under the box; the page asks "Record it anyway?" and sends `over_ok: true` on **Record anyway** (`overScheduleText`, `saveRecord` static/js/views/daily.js; `clean_daily_details` domain/daily.py, `gate_over`). Recorded anyway, only what fits goes on the field total and the rest stays on the record, as before. An import or a script records what it is given.

**Remove and Edit (Nov 26).** Every row on the form (a document section's, a change order work row, a time sheet row) has **Remove** before the save (`dropRow`). **Edit** on a diary entry in the job's Job records opens the same form, **Edit job record**, filled in with its Diary, weather, materials, quantities, change order work, punchlist items, time sheet, conversations and documents, each row carrying the record it was saved as (`editPrefill`, `daily-edit` static/js/views/daily.js; the job sends each diary entry's `daily_record_id`). **Save changes** posts the same body to `POST /api/jobs/<id>/daily-record-edit/<daily record id>` (`update_job_record` domain/daily.py): the diary entry and its record are replaced, a quantity changed moves its field total by the difference (refused once a sent pay app may have billed them, counted from when they were last changed: Correct field total on the schedule card changes those; refused too, as Delete is, when that line's total was corrected by hand since, and while the work is marked done), one left as it was stays as it is, or, when part of it didn't fit when it was saved and there is room now, is added in full and its note cleared (`_fits_now`), a lump sum never goes below the % done to date another record still gives it (`_absorbed`: that record takes the step over), a day imported with more than one time sheet shows the last one and keeps the others, each saved row is changed in place, a row taken off goes (one with a file, or that went out with a pay app, stays on the job records), and a new row is added; audited "Job record changed". Any other record keeps **Edit** for its label, kind and note.

The paste box and **Add a note to the record** are gone from the job page and Jobs: emails, text threads and notes go in on Import, through the Job records card's link (section 5), and notes go on this form's **Other documents and notes**. Pasted field notes make one record per date, labelled by that date.

**Taps from start to done:** 2 (New job record, Save job record), plus 3 per file (its chip, Take a photo, take it) and 1 more for each photo after the first.

---

## 18. Email, texts and reminders

**Goal:** clients hear from the company by email only. Texts and reminders are internal: they tell the team what is due, what is missing and what needs a person. Every test of email and text runs on staging, where only named addresses get anything.

```mermaid
flowchart TD
    A["Settings, My account: 'Mobile phone', tick 'Text me Duracash work reminders…', 'Save'"] --> B{"A client's number, off the allow-list, or texting not set up?"}
    B -->|"Yes"| B1["Refused under the box, with the reason"]
    B -->|"No"| C["A 6-digit code is texted: 'Code from the text', 'Confirm number'. Texts turn on only then"]
    C --> D["Same page, card 'Notifications': for Important dates, Missing information and Change order work, tick In the app, Email, Text. Someone new starts with each kind in the app; email and text stay off until picked. The page's 'Save'"]
    D --> E["From the daily email's hour, once a day: one email and one text per person, listing what is due on that channel, ending 'Change or turn these off on My account, under Notifications.'"]
    D --> F["In the app: each fired reminder is a 'Reminder' row on the Dashboard's To do, with 'Open' and 'Mark read'"]
    E --> G["The same item comes round every 3 days until it is dealt with, then stops"]
    F --> G
    T["Someone texts the company's number, with photos or a PDF"] --> T0{"STOP or another keyword?"}
    T0 -->|"STOP"| T1["Texts off for that number; nothing in the Inbox"]
    T0 -->|"No"| T2["Communications, Inbox: a card 'from (team member's name)' or 'Unknown sender', with its files"]
    T2 --> T3{"May you edit company details?"}
    T3 -->|"Yes"| T4["Pick the job and kind, file it. The job is only ever suggested: a person files every text"]
    T3 -->|"No"| T5["'An owner, or someone allowed to edit company details, files this to a job.'"]
```

Allow-lists and staging: `mailer.allowed`, mailer.py:87, and `sms.allowed`, sms.py:112. `MAIL_ALLOWLIST` and `SMS_ALLOWLIST` name who may get anything. With `DURACASH_ENV=staging` (the `duracash-staging` service in render.yaml) a blank list sends to nobody; with a mail list in force and a blank text list, no text goes. An email held this way stays in the Outbox as "not sent: this address isn't on this server's allow-list", and **Send again** sends it once the address is listed. A person off the list gets no confirmation link and signs in without an emailed code, outside production. Staging has no disk, so its data and its counts reset on each deploy. Accounts and live tests: docs/setup-integrations.md.

Outgoing texts: sms.py has one way to send, `send_to_member`, sms.py:296, which takes a user id, never a number. A client's number is refused in any format, matched on its 10 digits (`client_numbers` sms.py:133), when a person saves it, when a code goes and at every send. **My account**: `textsHtml` static/js/views/settings.js:307, `_p_my_sms` server.py:2887 and `_p_my_sms_confirm` server.py:2925; the code `send_code` sms.py:316 lasts 15 minutes, and **Send a new code** (`sms-resend`, static/js/views/settings.js:611) asks for another. At most five codes an hour go to one person or one number (`issue_sms_code` auth.py:303); that is checked before the earlier code is dropped, so the one in hand stays live, and the refusal says which number got none and which has the newest code. One-word STOP turns texts off for every account with that number (`opt_out` sms.py:128); after that a person texts START first, then ticks the box again, and My account says so with the number to text. A code asked for before START is refused, and the refusal says to text START first. Someone who agreed before codes existed sees **Confirm your number to keep getting texts**. At most `SMS_DAILY_LIMIT` (20) a company a day, and none from a read-only company. Twilio's inbound post is checked by signature; production and staging refuse it without the token.

Inbound texts: `_inbound_sms`, server.py:2716. Files come down with `twilio_media.download`; a sender found by `auth.member_by_phone` reads by name, anyone else as **Unknown sender**, and the job match only ever suggests. Filing one needs the permission to edit company details (`by_text`, server.py:2773, drawn by `inboxItemCard` static/js/views/inbox.js:292). **Delivery ticket** and **Time sheet** are separate choices when filing (section 5).

Reminders: reminders.py. The kinds `KINDS` reminders.py:54: **Important dates** (`_date_items` reminders.py:103: a follow-up or payment date in the next 7 days or past, a pay app due day in the next 7 days, an anticipated end date in the next 7 days), **Missing information** (`_missing_items` reminders.py:128: a client on an open job with no billing email or phone, a pay app held up), **Change order work** (`_co_items` reminders.py:143: a job record in the last 30 days with change order work whose change order isn't signed, or on time and materials has no hours or backup; or work no change order covers yet). Who gets what follows the daily email (`for_person` reminders.py:199). The choices are the **Notifications** card on Settings, My account (`notificationsCardHtml`, static/js/views/automations.js:77; Round 1, item 19: once a page of its own, Automations, and `/automations` now opens My account there), saved with that page's one **Save** (`saveReminderPrefs`); ticking Text without a confirmed number is refused (`_p_reminder_prefs` server.py:2946), except a Text the team set for them, which waits for the number. What the card is for ("For you and your team, never your clients…", how often each comes round) is behind the (i) beside its title, not on the card (Nov 26 walkthrough; `titleWithInfo` static/js/dom.js, used the same way on Team, Invite someone, Company Admin, Sending and email and Billing). Those who manage the team can set anyone's from Settings, Team (section 16). Someone new, by sign-up or invite, starts with every kind in the app (`NEW_USER_REMINDERS` auth.py:409); email and text stay off until picked, and accounts from before keep their choices. `REMINDER_REPEAT_DAYS` sets the interval, default 3. Email and text go from the hourly loop, `run` reminders.py:332, at most one message per person per channel per day, from `DAILY_EMAIL_HOUR_UTC`; a text fits 280 characters and says how many more are on My account (`text_message` reminders.py:214), and the email ends by pointing there. In the app, `sync_notifications` reminders.py:396 adds what is due whenever the person loads the app and marks done what has been dealt with; what fired and isn't read is a **Reminder** row on the Dashboard's To do (`reminderItems` static/js/views/automations.js:40, section 14), where **Open** reads it and goes to it.

Timing: `first_wait`, monthly.py:239. Nothing goes at start-up; the first run is about 5 minutes after boot (`BOOT_QUIET_SECONDS`, monthly.py:34), then hourly, so a server restarted often still gets its runs. What was done for the day is kept on disk, so a restart repeats nothing. Daily and monthly emails go at most once per person (`_send_once`, monthly.py:73): each address is written down before it is handed to the mailer and each company is saved as it finishes. After a kill, the people not reached yet still get theirs, the one address in hand may go without, and the alert says so. A record of what was sent that can't be read or isn't the right shape stops those emails, with an alert and a copy kept beside it, rather than risk sending twice (`_read_done`, monthly.py:55), as the reminders' file does. A company that is read-only is skipped (`billing.read_only_why`). A file of counts or places that can't be read means nothing is sent, the server alerts, and a copy is kept. The weekly part of the daily email is in section 14.

Delivery per address (Siteline comparison, item 5; delivery.py): an email that went out has a line for its To address and each copy address: **Sent**, **Delivered** and **Bounced** from the mail provider's webhook (mail_events.py: Postmark's Bounce, Delivery and Open webhooks, SendGrid's bounce, dropped, spamreport, delivered and open events), **Opened** from the provider's open event or our own image, and **Failed** for a copy address the mail server refused. A copy address bouncing marks only its line; the email stays sent. **Resend to this recipient** (`email-resend`, `POST /api/outbox/<id>/resend`, `outbox.resend_to`) sends the same email again to that one address as a new Outbox row, with a fresh pay app PDF, for whoever may send that kind (pay apps: send pay apps; waivers: send waivers; retainage: ask for retainage; follow-ups and change order requests: anyone), never on a moot or unapproved one. Open tracking is the owner's switch on Settings, Company, **Track when emails are opened**, off by default: each address then gets its own copy with an HTML part carrying a 1x1 image at `/o/<company>.<random token>.gif` (`_g_open_pixel` server.py), which records Opened only while the switch is on; the token is never sent to the page and is redacted from the logs.

---

## Flows not charted, or charted with less confidence

- **Billing** (Settings, Billing: **Subscribe** / **Manage billing** through Stripe, `billingView` static/js/views/settings.js:394): shows only when Stripe is set up on the server; people whose profile doesn't include billing see it read-only.
- **The client's page** (`payer_page.render`, payer_page.py:152; wireframe `PayerPage`): This job (the pay app's lines 1-9 and the prior payments received, `_job_card` :75), the continuation sheet with Qty to date (`_sheet` :90), Mark as received, Approve for payment with a date, Send a question (an Inbox item for the contractor). Charted as branches in section 9.
- **QuickBooks connection** (**Connect QuickBooks**, Settings, Company and Import/Export, Import): the Intuit sign-in in the middle happens off our site. Charted as one branch in section 10.
- **Email forwarding and sharing from the phone into the Inbox** (`views.inbox`, **Bring emails and texts in automatically**): need an owner to set up an email service. Texts in are in section 18. Shared while signed out, files wait 30 minutes for sign-in (**Finish adding N shared items**, `heldShareHtml` static/js/views/auth.js:383).
- **Export** (Import/Export, Export: `views.export` static/js/views/data.js:130): **Download everything** (owners only; the server refuses members, `_g_export`), **Lists for a spreadsheet (CSV)** (I1, `export-lists` static/js/views/data.js:142): **Jobs**, **Pay apps**, **Payments** and **Change orders**, finished jobs included, for everyone signed in like Sent pay apps (`GET /api/export/<kind>.csv`, `_g_export_csv` server.py:1442, built by exports.py: `jobs_rows` exports.py:55 with client, address, contract, billed, received, outstanding, retainage held and still owed, status, started, done and finished; `payapps_rows` :85 without deleted drafts; `payments_rows` :102 with retainage released, adding up to Received on Jobs (everything that came in, less refunds); `change_orders_rows` :123; every text cell through `text` :27, an apostrophe before = + - @ so a spreadsheet never runs it, dollars from whole cents by `dollars` :34), **Sent pay apps** with each one's **PDF** and **Download for QuickBooks**, filtered by job (`GET /api/payapps/sent`, `_g_sent_payapps` server.py:1278, `domain.sent_payapps_page` domain/comms.py:99; closed jobs' too), the **Calendar feed** with **Copy** (`calendarFeedHtml` static/js/views/inbox.js:132), and links to the Outbox and the Activity log. Settings, Company, **Your data** links here and keeps Reset and Delete.
- **Outbox** (Communications, Outbox: `views.outbox` static/js/views/communications.js:58-78): each email lists what it carried, **Pay app PDF** and each file by name, opening it, or "A file no longer on the job records" (`attachmentsHtml` :20); **Print** (`print-email` :86) prints that one email (To, When, Status, Subject, the message and its attachments) through `printSheet` :41 and the `@media print` rule in static/styles.css (comms-data block), black on white even from dark mode (D7, the `--print-` tokens). **Print** on an Everything received row does the same for something that came in.
- **Daily logs and time sheets from another app** (Import/Export, Import: `fieldImportHtml` static/js/views/fieldimport.js, drawn by `views.import`; the founders' Nov 26 walkthrough: sit on top of the field apps, don't compete). **Choose the file** sends it to `POST /api/import/field/file` (`_p_field_file`, server.py; `field_import.begin`), which keeps it for that person only: one waiting file each, deleted by **Cancel**, by their next file, or after a week when anyone's next one comes. Then:
  1. **Columns** (only when they aren't known): a few of the file's rows, and a box each for the date, job, person, hours, cost code, quantity, unit, notes, weather, deliveries and the rest. Skipped for the apps in `field_import.PRESETS` and for a file with the same column names as one this company imported before (**Change columns** opens it again).
  2. **Preview** (`POST /api/import/field/preview`, `field_import.preview`; changes nothing): **Jobs in this file** says which job each name, number or address was matched to and why, with a select to change it; a name that fits none, or more than one, has **Pick a job…** or **Leave these rows out**, and there is no Import button until each has an answer. **Job records it makes**: one per job and day with its crew (team members matched by email or name, others "not on your team"), quantities per schedule line, notes, weather and deliveries. Hours, quantities and notes already on a job record for that day say **Already recorded** and are skipped unless **Import what is already recorded too** is ticked. A quantity past what its line has left is a warning here (the New job record form's soft gate): what fits is added, the rest stays on the record. A quantity that fits no line, or a lump sum without a %, stays in the diary entry. Rows that can't be read are listed with why.
     What the preview says or leaves out, so no figure is guessed (Dec 23): a decimal comma (`7,5`), hours below zero, a cell naming two days, and a total or subtotal row are left out with why; a file whose dates can only be read the other way (30/11/2026) has those rows left out and says so, with **Read them day first** beside it. **Dates in this file** (Month first, the default, or Day first) is on the columns screen, and on the preview when the file has dates with slashes; the choice is kept with the company's columns for that file (`date_order`). ISO dates and Excel's own dates read the same either way, and each record's day is spelled out (Tue, Nov 3, 2026); a unit like `100 LF` or another unit than the line's stays in the diary entry. Warned on the record: a day before the job's start date, hours past 16 in a day, the same row twice, a row with more cells than column names, a line or person that already has another figure for that day, and a day that a pay app already sent ran past when it billed the same line. A record that would add to another figure already recorded for its day, or falls on a day a pay app already sent may bill, starts unticked with why beside it (`held`); ticking it imports it. A job only guessed from part of its name or street is never picked: its rows wait under **Pick a job…** with the guess first; an exact number, name or address, and a pick the company made before, are automatic. Warned for the file: the same rows imported before, how many rows Excel hides (a filter) and how many of them are included, and other sheets not read (the first sheet that isn't hidden is).
  3. **Import N job records** (`POST /api/import/field/apply`, `field_import.apply`): each is saved by `save_job_record`, as the form saves one, all or none, and refused if anything changed since the preview. The job page's records say "Imported from (app, file)". The columns and the job picks are kept for the next file.
  4. **Undo import** (needs **Change a job's contract, change orders and mark work done**, as Delete on a job record; `field_import.undo`): deletes every record it made and takes their quantities off, or changes nothing when a pay app that may bill one has gone to the client since, a job is finished, or a line's field total was changed by hand since (`daily.changed_since`: Correct field total, or a schedule edited below it); the refusal names the line and the total to set it back to first. **Delete** on one job record keeps that last rule too, and so does **Edit** for the lines whose quantity it changes (Dec 23 hunt: it lost the correction). None of the three, nor Correct field total, may leave a pay app that is back for revision with nothing to bill: it is refused, pointing at sending it or **Delete draft** (`revision_keeps_work`), since the client holds that number. The schedule is then exactly as before the import. An open draft that bills what came off is drafted again without it (`draft_follows_records`), by the path Correct field total takes: number, revisions, notes, attachments, QuickBooks invoice, retainage and amounts changed by hand stay, its signatures don't, and with nothing left to bill it comes off. A draft is left alone, and said so, when it is with the client, when the quantity was typed on it, or when a redraft would lose the amounts changed on it. What became of it (from and to) is in the answer and stays on the import in the list. Deleting one job record, and lowering or removing a quantity on its **Edit**, do the same by the same function: Delete's question and the Edit form name the open draft first when it will be updated (`draft_billing_record`, `draft_bills` on the record), and the Job records card says what it went from and to until another page is opened. A quantity raised, or a line added, on Edit isn't put on the draft, as a new job record's isn't: Progress Pay App bills it. A record without quantities, a change of words, and a draft that never billed the record leave the draft and its signatures as they are. The columns and job picks that import taught are forgotten.

  Anyone who may save a job record may import. The file opens only for those with **See payroll and sensitive documents**, as a time sheet does.
- **Import quantities** (on the job's Schedule of values card since Round 1, item 19, once Import/Export's Quantities done; M1: quantities from the contractor's own records; `qtyImportForJob` static/js/views/data.js:78, `qtyImportHtml` static/js/views/data.js:49, for that job when it has a schedule of values, `qtyJobs` static/js/views/data.js:43): **Choose the file** (CSV or Excel, `qty-choose-file` static/js/views/data.js:189) or rows pasted and **Read quantities** (`qty-read` static/js/views/data.js:183). `POST /api/import/quantities/preview` (`_p_qty_preview` server.py:1893) changes nothing: `qty_import.parse` qty_import.py:125 takes columns by their header (item number, description, quantity this period) or, without one, a leading item number, the words and the last number; `qty_import.preview` qty_import.py:276 matches each row to a schedule line by item number, else by description in any case and punctuation (`_match` qty_import.py:188; a description that fits more than one line asks for the item number), reads a lump sum as the % done this period, and shows the line, Done to date, Add, New total, Scheduled and why a row can't be added. A job that can't take quantities now says why (`quantities_blocked` domain/daily.py:536). **Add N to the schedule of values** (`qty-apply` static/js/views/data.js:214) sends the same file again to `POST /api/import/quantities/apply` (`qty_import.apply` qty_import.py:312, with the preview's `basis`, so a preview tapped twice or one the schedule moved on from is refused: "Read the file again"): the rows that can be added go on the lines' field totals as a job record's quantities do, so no draft is made or changed (section 4); the rest are listed under **Not added**, in the activity log and in a job record note "Quantities imported from (file)". That record has **Undo import**. Who may record progress may import.
- **Draft for the client's review** (**Send draft for their review**, **Client agreed to the draft**, **Client wants changes**, static/js/jobs.js:96-98): an optional side path before send.
- **Tap counts** are the fewest taps on the happy path with fields already filled, counted from the code, not timed with a user. Confirms count as a tap.

---

## Limits and open questions

Not built:

- **A live link to a contractor's own system.** Quantities come from a New job record or an imported file (**Import quantities** on the schedule card), not a feed from a field or accounting program.
- **Other states' waiver notes.** Only Georgia's forms and notes are listed (`helper/waiver_forms.json`).
- **Reading scans and photos (OCR): the backend is built and is off by default.** With `OCR_ENABLED=1` and tesseract and pdftoppm installed (the Dockerfile has both; `render.yaml` turns it on for staging only), a scanned PDF or a JPEG, PNG or WebP photo is queued when it is uploaded and read in the background on the server, one page and one file at a time; no AI and no outside service (`ocr.py`, README "Scans and photos (OCR)"). The text is used only where the app already read text, when the file has none of its own: the document check, the answer picked first on **Which waiver is this?** and whether **Is this a lien waiver?** is asked, a contract read into a form when the same file is on the company's records (and the person may open that file: a contract's text takes "See payroll and sensitive documents"), and the kind suggested for an Inbox item whose name gave none. Until the text is there, and whenever it is off, a scan is as it was: it "couldn't be checked" and is in on the word of the person who added it ("Photo added by"). A person's answer still decides which waiver a file is, and the owner's gate is unchanged. Not built, on purpose, for the founders to decide: nothing on screen says a file is being read or was read; an item's check isn't run again by itself when the text arrives (it runs when a person next taps Confirm or attaches); a scanned contract dropped straight onto New job still says "Couldn't read text" because that form doesn't store the file; recognizing a document's type by scoring its words; handwriting; HEIC photos; PDFs with text that reads as nonsense; pages past the first 10; files uploaded before it was turned on (a command queues them).
- **Calendar controls.** Choosing what goes onto Outlook, Google or Apple calendars and how waits on a decision; the calendar feed is one list for the company.
- **A credit pay app.** A signed credit can leave a job overbilled; it is settled by pulling the pay app back, or with **Record refund or credit**.
- **One Twilio number per company.** A number has one webhook, so one number files inbound texts to one company. Outgoing reminders can share a number.

Open questions for Stephen:

- What does "PE" mean in your note on public jobs, and what must be notarized or stamped, and by whom? **Notarized pay application** is a plain document item until that's settled.
- What did you mean by "Government contracting services"?
- Do the signer or the billing email ever vary per job? They are per client today; only the supporting documents list can differ per job.
- Partial payments: which waiver goes, and is one needed for each? Today a waiver comes due only once a pay app is paid in full or a short pay is accepted.
- Should a pay app ever need a second approver before it goes?
- Who is the "manager" who files texts? Today it is anyone whose profile may edit company details.
- Georgia's waiver wording needs an attorney's look before anyone relies on what the document check says about it.
- ~~Should missing closeout documents stop Finish job?~~ Answered 10 Nov (decision 4): they need an override with a reason, recorded (section 13).
- A conditional waiver on a final draft counts as progress while an earlier pay app is unpaid (`_name_conditional_waiver`, domain/__init__.py:4466), since a waiver on final payment gives up what else is unpaid. Is that right? It is a legal call.
- The job card's arithmetic after a refund: Billed less Received no longer equals Outstanding once money has gone back, because Outstanding counts only what is still owed. Is the **Refunded or credited** row enough, or should the card read differently?
- A pay app holding retainage the client has paid can't be pulled back (`void_sent_pay_app`, domain/__init__.py:4010), so money is never left released with nothing held. Is that the right way out, or should a release be correctable?
- A credit taken off the retainage has no undo. Only a signed change order brings it back (section 12). Should there be one?
- The continuation sheet's Previous column: after a typed amount that doesn't land on a whole quantity, then stored materials, the next sheet's Previous can be slightly under the last sheet ($5.41 in the case found). Totals are right, and tests/test_money_fuzz.py allows it. Fix it, or leave it?
