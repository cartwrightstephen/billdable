# Georgia Prompt Pay Act: what the app works out, and what it rests on

O.C.G.A. 13-11-1 to 13-11-11. Researched December 24, 2026. **Not legal advice.** No attorney has reviewed the rules, the notice wording or the screens. The code is `prompt_pay.py`; the worked examples below are tests in `tests/test_prompt_pay.py`.

## The rules used

| Rule | What the app does | Source |
|---|---|---|
| Hired by a general contractor or another sub | 10 days from the day the payer's own bank got the money. The person enters that day; until then the clock has not started. The sent day is never used. | 13-11-4(b), "receipt" in 13-11-2 |
| Hired by the owner | 15 days from the day the owner, or their architect, engineer or named representative, received the request. The person enters it. The sent day is offered to check, not assumed. | 13-11-4(a) |
| Retainage, hired by a contractor | 10 days from the day the payer got the retainage, once half of the subcontract is in place. | 13-11-6 |
| Counting | Calendar days, the first not counted. | |
| A last day on a weekend or holiday | Moved to the next business day, with the day before moving shown beside it and the reason. The Act has no such rule of its own. | 1-3-1(d)(3), Georgia's general rule |
| Holidays | The federal holiday table in `liens.py`, observed days included. A day the Governor adds is not in it. | 1-4-1 |
| Interest | 1 percent a month from the day after the due date, on the smaller of what is unpaid and what the payer got for this work, less what is held back or disputed. Simple. | 13-11-7(a) |
| Part months | Whole months, then the days left over the days in that part month, to the nearest cent. **Our choice:** the Act says "pro rata fraction" and no more. | |
| What is owed | A sub is owed what the payer got for its work. When all of that has been passed on, or all that is left is held back or disputed, nothing is called late: the card says "Nothing past due" and why, there is no Dashboard row, and no reminder. A reminder asks only for the part that is payable. A contract's own date can still be late when it does not depend on their being paid. | 13-11-4(b), 13-11-5 |
| Paid before the pay app went | Accepted once the person ticks that the money was for this work. No day before the pay app went is late or earns interest, and the card says the research found no rule for how the 10 days run then. | Not settled; attorney question 11 |
| Notice | No notice with the pay app, no interest: days late show, interest is $0, and the page says why. | 13-11-7(a) |
| A payment accepted | It releases the interest on that payment. A paid pay app shows $0, "likely ended". Record a payment says so first and never stops anyone. | 13-11-7(a) |
| The contract's own terms | Its payment days and rate lead. The Act's date shows as a reference. | 13-11-7(b) |

**No dates or interest, and why, when:** residential of 12 or fewer units (13-11-10); a county under 10,000 people or a city under 2,500 (13-11-2); a contract made before January 1, 1995 (13-11-11); a federal owner (the Act does not mention them); any state but Georgia. Retainage billed to an owner shows none either. For private work the research found no fixed date. State and local public work has its own rule, 13-10-80 (read in the November 2022 text), for contracts from July 1, 2022: the owner pays within 30 days after substantial completion and the invoice and documents, less 200 percent of the value of incomplete items. The app does not work that date out, because it depends on facts it does not have and the rule leaves out state DOT road contracts and contracts of $250,000 or less, or 45 days or less, at award (since July 1, 2025; $150,000 before). It also caps retainage at 5 percent of each progress payment on the contracts it covers: the app says so on a Georgia state or local job that holds more, names the exceptions, and changes nothing.

If something needed is not known, the app asks for it. When the state typed on the lien dates and the address's state differ and one is Georgia, it asks which is right and shows no figures. It reads who hired you, the owner and a homeowner's house from the client's type and the lien dates' answers, and asks only what is left.

### Choices the research leaves open

- **Which contract date leads:** the days typed on the job page, else the payment due date printed on the pay app, labelled as from the client's payment terms, with a hint to add this contract's own days. "It sets no payment days" goes back to the Act's date.
- **A contract date before the client was paid:** interest counts from the Act's date, not before they had the money. With pay when paid or pay if paid, days late do too.
- **A contract that says it replaces the Act:** the Act's date and interest are hidden; the contract's date and days late show, without waiting for the day the client was paid unless the contract counts from it or says pay when paid.
- **A rate in the contract** is used, but still only with the notice.
- **Contract days but no rate:** the 1 percent shows as "up to", "only if they broke your contract's payment days willfully", wherever the figure shows.

## Worked examples

Hired by a contractor unless noted, notice given.

| Case | Clock starts | 10th or 15th day | Due | As of | Days late | Interest |
|---|---|---|---|---|---|---|
| Plain | Mar 2, 2026 | Thu Mar 12 | Mar 12 | May 1 | 50 | $20,000: $326.67 |
| Weekend, month end | Jan 21, 2026 | Sat Jan 31 | Mon Feb 2 | Mar 2 | 28 | $20,000: $200.00 |
| Due on the 31st | Aug 21, 2026 | Mon Aug 31 | Aug 31 | Oct 15 | 45 | $50,000: $741.94 |
| Holiday | May 21, 2027 | Mon May 31, Memorial Day | Tue Jun 1 | Jun 16 | 15 | $20,000: $100.00 |
| Hired by the owner | Apr 1, 2026 | Thu Apr 16 | Apr 16 | May 16 | 30 | $30,000: $300.00 |
| Client not paid, or day unknown | none | none | none | any | none | none |
| No notice on the pay app | Mar 2, 2026 | Mar 12 | Mar 12 | May 1 | 50 | $0 |

## The notice line

The setting is **Print the interest notice on Georgia pay apps** in Settings, Company. It is **off**, and labelled as awaiting attorney-approved wording. When it is on, Georgia pay apps sent from then on print this above the signature:

> Notice under O.C.G.A. 13-11-7: payments not made when due bear interest at 1 percent per month, or a pro rata fraction, on the unpaid balance, beginning the day after the due date, unless the contract provides otherwise.

The text is stored on the pay app as it goes. A pay app already sent never changes. It is not printed, or recorded, when the client gets only their own form in place of our PDF. A person can tick that a notice went another way.

## The note on every page with a date or interest

> This is an estimate based on Georgia's Prompt Pay Act and the dates you entered. It is not legal advice. Your contract, a dispute over the work, or whether your client has been paid can change the due date and the interest. Accepting a payment may end your right to interest on it. Talk to a Georgia attorney before you make a claim or rely on these numbers.

The daily email names a late pay app once: the first morning it is late, or the morning after someone entered what made it late. Dismissing the Dashboard row covers every pay app it named, until one of them goes again or its due date changes.

The Dashboard row and the daily email say only that a pay app is past due by the dates entered. They show no legal date and no interest.

## Sources

- Statute text: the Public.Resource.Org copy of the official code, [Release 86, November 2022](https://raw.githubusercontent.com/UniCourt/cic-code-ga/master/transforms/ga/ocga/r86/gov.ga.ocga.title.13.html), compared section by section with a [copy marked current to March 28, 2024](https://app.omnilex.ai/en/sources/legislation/us-ga-statutes--title-13/title-13-contracts).
- [Contents list of the official code](https://www.lexisnexis.com/hottopics/gacode/), viewed December 24, 2026: the same sections, none added.
- [Fatt Katt Enterprises v. Rigsby Construction](https://media.ca11.uscourts.gov/opinions/unpub/files/201811182.pdf), No. 18-11182 (11th Cir. Feb 27, 2019, unpublished): the owner paying the contractor comes before a sub's claim; the sub that sued without proof of it paid the contractor's fees.
- City of Atlanta v. Hogan Construction Group, 341 Ga. App. 620 (2017), read only as an annotation and in a [law firm's note](https://www.stites.com/?p=15626): a contract that expressly replaced the Act defeated the prompt pay and interest claims.
- [St. Paul Fire & Marine v. Georgia Interstate Electric](https://hallapproved.com/ga/cases/appeals/1988/1294238/), 187 Ga. App. 579 (1988), and [Vratsinas v. Triad Drywall](https://hallapproved.com/ga/cases/appeals/2013/10719735/) (Ga. Ct. App. 2013, opening part read): clear pay-if-paid clauses enforced.

## Not verified

- The current official text of the sections. The official site stopped at a CAPTCHA. **Someone should open 13-11-2, -4, -5, -6, -7 and -10 there and compare them; it takes a few minutes.**
- A full 2024 list of amended sections, and the original of the 2026 summary. No change to chapter 13-11 since 2020 was found.
- The current text of 1-3-1 and 1-4-1 after November 2022.
- The full Hogan opinion, the rest of Vratsinas, and any later history of the cases.
- Any case on the form of the notice, the weekend rule or counting part months. A short search found none.

## Questions for a Georgia attorney

1. Can a contract change the 10-day period, given Hogan and Fatt Katt? Must it name the Act?
2. Does the notice line above satisfy 13-11-7? Is a line on the pay app enough? Must it go on every request, and can a missed notice be fixed by sending the pay app again?
3. If a sub accepts a late or partial payment while reserving rights in writing, does interest survive? Is it released only on the amount paid?
4. Does the 1-3-1 weekend and holiday rule move the due date and the day interest starts?
5. What way of counting days fits "pro rata fraction"? Does the payment day count?
6. When the general contractor won't say whether it was paid, what can a sub do?
7. If the contractor received only part of the sub's billing, is the rest outside the Act?
8. Does a pay-when-paid clause without clear condition language only delay payment for a reasonable time?
9. How are mixed-use, condo and townhome projects counted against the 12 units? Are federal jobs covered?
10. Which time limit applies, and can the 1.5 percent in 7-4-16 be used instead? The app shows neither.
11. If the payer got the money for this work before the sub sent its pay app, when do the 10 days start, and from what day does interest run? The app counts nothing before the day the pay app went.

Added December 24, 2026, from the rules behind the lien dates, waivers and public jobs. Until they are answered the app takes the safer reading named here.

12. What starts a waiver's 90 days: signing it, the date on the form, or handing it over? The statute counts from execution, the printed notice from the date stated above, and an older case from the date written. The app uses the earliest it knows.
13. Is the last day to file an affidavit of nonpayment day 89 or day 90, and does a weekend or holiday add a day? The app says to file by the last business day on or before day 89, keeps the row up through day 90, says plainly that it isn't settled whether day 90 still counts, and never adds a day.
14. A pay app is pulled back, corrected or settled short after its waiver was signed. Does getting the waiver back in writing, or a new waiver, end the first one's 90 days? The app keeps the clock on one pulled back until the person says so, and ends it on a short payment accepted in full settlement. Is that second part safe? The app now warns before the short payment is accepted. When a new waiver takes an old one's place and its date isn't known, the app counts from the old one's. When held retainage is credited rather than paid, does its final waiver's 90 days still matter? The app keeps them until the person says nothing more is owed on it.
15. Does the affidavit of nonpayment work the same way for bond rights on state, local and federal property, and where is it filed there?
16. Which later visits count as furnishing labor or materials: punch list, repair, warranty? The app keeps the earlier date unless the person says it was contract work, and shows the earlier one even then.
17. On a payment bond, who must give notice, by when, and how long is there to sue, on state, local and federal jobs? Since July 1, 2025, which local jobs between $100,000 and $250,000 have neither a lien nor a bond? The app shows a checklist and no dates.
18. Does 13-10-80's 5 percent bind a sub's contract with the general contractor, or only the prime contract, and is it the prime contract's size and length that are measured? Which threshold applies to a contract awarded before July 1, 2025 and still running? No transition rule was found.
19. Is "Needs checking" the right thing to tell a DBE firm until its certifier confirms it, and how should a certificate issued after September 25, 2026 be treated? The app asks for every one.
20. "Paid within N days after the contractor receives payment", with nothing more: is it only a time for payment? The app counts the days from then and doesn't call it pay if paid.
21. A final waiver goes with a retainage request, that retainage is paid, and the same paper goes again with a later request for other retainage. Does it give up anything more, and do new 90 days start? The app counts 90 days from the later request too, and says before it goes that a new waiver is the better paper. When the same paper goes again before the first sum is paid, the app keeps its first day and shows it until both sums are in.
