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
| Notice | No notice with the pay app, no interest: days late show, interest is $0, and the page says why. | 13-11-7(a) |
| A payment accepted | It releases the interest on that payment. A paid pay app shows $0, "likely ended". Record a payment says so first and never stops anyone. | 13-11-7(a) |
| The contract's own terms | Its payment days and rate lead. The Act's date shows as a reference. | 13-11-7(b) |

**No dates or interest, and why, when:** residential of 12 or fewer units (13-11-10); a county under 10,000 people or a city under 2,500 (13-11-2); a contract made before January 1, 1995 (13-11-11); a federal owner (the Act does not mention them); any state but Georgia. Retainage billed to an owner shows none either: the research did not cover a date for it.

If something needed is not known, the app asks for it. It reads who hired you, the owner and a homeowner's house from the client's type and the lien dates' answers, and asks only what is left.

### Choices the research leaves open

- **Which contract date leads:** the days typed on the job page, else the payment due date printed on the pay app (the client's payment terms). "It sets no payment days" goes back to the Act's date.
- **A contract date before the client was paid:** interest counts from the Act's date, not before they had the money. With pay when paid or pay if paid, days late do too.
- **A contract that says it replaces the Act:** the Act's date and interest are hidden; the contract's date and days late show.
- **A rate in the contract** is used, but still only with the notice.
- **Contract days but no rate:** the 1 percent shows, with a line that the Act ties it to a payer who breaks the terms willfully.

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
