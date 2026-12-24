// What a save is called once the form it came from isn't on the page any more: "Progress saved for Cedar Den.",
// "Not saved: your $250.00 payment for Oak Kitchen." Worked out from where it goes, so every save has a name.
import { money, unesc } from "./format.js";
import { state } from "./state.js";
import { termText } from "./terms.js";

// [the end of its path, what it is, what is done to it]. The first that fits; anything else is "your change".
const pays = (b) => (Number(b.amount_cents) > 0 ? `${money(b.amount_cents)} ` : "");
const NAMES = [
  [/\/match-payment$/, b => `${pays(b)}payment`],
  [/\/payment-take-off$/, () => "payment", "taken off"],
  [/\/payment-record-again$/, () => "payment", "recorded again"],
  [/\/(sov-)?progress$/, () => "progress"],
  [/\/sov-amounts$/, () => "amounts"],
  [/\/sov-correct$/, () => "field total"],
  [/\/sov$/, () => "schedule of values"],
  [/\/mark-done$/, () => "Inbox message", "filed"],
  [/\/done$/, () => termText("final pay app"), "drafted"],
  [/\/draft$/, () => termText("pay app"), "drafted"],
  [/\/payapp-approve$/, () => termText("pay app"), "signed"],
  [/\/send$/, () => termText("pay app"), "sent"],
  [/\/submit-another-way$/, () => termText("pay app"), "recorded as submitted"],
  [/\/void-sent\/[^/]+$/, () => termText("pay app"), "pulled back"],
  [/\/revise\/[^/]+$/, () => termText("pay app"), "put back to a draft"],
  [/\/void-draft$/, () => "draft", "deleted"],
  [/\/accept-short-pay\/[^/]+$/, () => "short pay", "accepted"],
  [/\/pencil$/, () => "draft", "sent for review"],
  [/\/follow-up$/, () => "follow-up", "sent"],
  [/\/retainage$/, () => "retainage request", "sent"],
  [/\/retainage-paid$/, b => `${pays(b)}retainage payment`],
  [/\/retainage-credit$/, b => `${pays(b)}retainage credit`],
  [/\/retainage-release$/, () => "retainage release", "drafted"],
  [/\/(payapp-|line-)retainage$/, () => "retainage"],
  [/\/earlier-payapps$|\/earlier-payapps-remove$/, () => termText("earlier pay apps")],
  [/\/waiver$/, () => "lien waiver", "sent"],
  [/\/waiver-[a-z]+(-[a-z]+)?(\/[^/]+)?$/, () => "answer about the lien waiver"],
  [/\/(add-co|co-[a-z-]+|approve-co|withdraw-co|include-co|request-co-signature)(\/[^/]+)?$/, () => "change order"],
  [/\/(daily-record|add-record|add-evidence|record-[a-z]+|edit-record|daily-record-edit)(\/[^/]+)?$/, () => "job record"],
  [/\/packet-confirm\/[^/]+$|\/packet-recheck\/[^/]+$/, () => "document", "confirmed"],
  [/\/(packet-[a-z-]+|resolve|attach-record|detach|attachments|paperwork)(\/[^/]+)?$/, () => "supporting documents"],
  [/\/prompt-pay$|\/prompt-pay-dates\/[^/]+$/, () => "prompt pay answers"],
  [/\/reopen$/, () => "job", "opened again"],
  [/\/close$/, () => "job", "finished"],
  [/^\/api\/jobs\/[^/]+\/delete$|^\/api\/payers\/[^/]+\/delete$/, () => "record", "deleted"],
  [/^\/api\/jobs$/, b => `new job${b.name ? ` ${b.name}` : ""}`],
  [/^\/api\/payers$/, b => `new client${b.name ? ` ${b.name}` : ""}`],
  [/^\/api\/payers\/[^/]+\/approvers$|^\/api\/approvers$/, () => "approvers"],
  [/^\/api\/payers\/[^/]+\/(update|missing)$/, () => "changes"],
  [/^\/api\/payers\/[^/]+\/client-forms\//, () => "form"],
  [/^\/api\/team\/invite$/, b => `invite for ${b.email || "someone"}`, "sent"],
  [/^\/api\/team\/profiles/, b => `profile${b.name ? ` ${b.name}` : ""}`],
  [/^\/api\/team\/reminders$/, () => "notifications"],
  [/^\/api\/tasks/, b => `task${b.title ? ` ${b.title}` : ""}`],
  [/^\/api\/company$/, () => "company details"],
  [/^\/api\/compliance\/docs\/[^/]+\/checked$/, () => "certification check"],
  [/^\/api\/compliance\/docs/, () => "document"],
  [/^\/api\/compliance\/requirements/, () => "requirement"],
  [/^\/api\/compliance\/settings$/, () => "reminder days"],
  [/^\/api\/compliance\/liens\//, () => "lien deadlines"],
  [/^\/api\/inbox\//, () => "Inbox item"],
];

export function nameOf(path, body = {}) {
  const [, thing, verb = "saved"] = NAMES.find(([at]) => at.test(path)) || [null, () => "change"];
  const [, kind, id] = /^\/api\/(jobs|payers|compliance\/liens)\/([^/]+)/.exec(path) || [];
  const all = (state && (kind === "payers" ? state.payers : kind ? state.jobs : [])) || [];
  const hit = id && all.find(x => unesc(x.id) === decodeURIComponent(id));
  const said = String(thing(body)), place = hit && hit.name ? ` for ${unesc(hit.name)}` : "";
  return { what: `your ${said}${place}`, verb, done: `${said[0].toUpperCase()}${said.slice(1)} ${verb}${place}.` };
}
