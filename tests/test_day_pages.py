"""Read a photo of the page, through the server (day_pages.py) with OCR's stand-in programs: only the
person who sent the photo gets its state and text, nothing of it is in the company's files until the
job record is saved, the save files it, and one left behind is deleted."""

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auth
import day_pages
import importer
import monthly
import ocr
import server
from ocr_help import SCAN, png_header, text_pdf
from test_hunt_nov5_http import PASSWORD
from test_ocr_http import WithOcr

PNG = png_header(800, 1000)
PAGE = "Ann B hrs, Bob 6 hrs. Rained till 10.\nThe owner asked us to move the van-\nity.\n"


class DayPage(WithOcr):
    def setUp(self):
        super().setUp()
        self.stand.say(PAGE)
        res, _ = self.request("POST", "/api/auth/signup", {"accept_terms": True, "email": f"mal{self.n}@example.com", "password": PASSWORD, "name": "Mal Other", "company_name": "Other Co"})
        self.mal = res.getheader("Set-Cookie").split(";")[0]

    def send(self, name="page.png", data=PNG, cookie=None):
        return self.request("POST", "/api/import/file?day_page=1", raw=data, cookie=cookie or self.ann,
                            headers={"X-Filename": quote(name), "Content-Type": "application/octet-stream"})

    def sent(self, **kw):
        res, got = self.send(**kw)
        self.assertEqual(res.status, 200, got)
        return got["day_page"]["id"]

    def look(self, file_id, cookie=None):
        res, got = self.request("GET", f"/api/day-pages/{file_id}", cookie=cookie or self.ann)
        return res.status, got

    def state(self):
        with server.company_lock(self.company):
            return server.load_company(self.company)

    def on_disk(self):
        folder = Path(self.tmp.name) / "uploads" / self.company
        return sorted(p.name for p in folder.glob("file-*")) if folder.is_dir() else []

    def save(self, cookie=None, **body):
        return self.post(f"/api/jobs/{self.job_id}/daily-record", {"notes": "Moved the vanity", **body}, cookie=cookie)


class Reading(DayPage):
    def test_it_waits_is_read_and_its_words_come_tidied_with_what_was_repaired(self):
        file_id = self.sent()
        self.assertEqual(self.look(file_id), (200, {"state": "waiting", "ahead": 0}))
        ocr.run_waiting()
        status, got = self.look(file_id)
        self.assertEqual((status, got["state"], got["cut"], got["poor"]), (200, "read", False, False))
        self.assertIn("The owner asked us to move the vanity.", got["text"])
        self.assertEqual(got["fixes"], [{"was": "Ann B hrs", "now": "Ann 8 hrs"}])
        status, read = self.post("/api/record-words", {"text": got["text"], "job_id": self.job_id, "fixes": got["fixes"]})
        self.assertEqual((status, [(r["name"], r["hours"], r["confidence"]) for r in read["draft"]["crew"]]), (200, [("Ann Owner", "8", "check"), ("Bob Field", "6", "check")]))
        self.assertEqual((self.state().get("daily_records") or []), [], "nothing is saved")

    def test_the_page_someone_waits_for_is_read_before_files_nobody_does(self):
        for n in range(3):
            self.assertEqual(self.upload(f"scan-{n}.pdf", SCAN, kind="note")[0].status, 200)
        self.assertEqual(self.request("POST", "/api/import/file", raw=SCAN, cookie=self.mal, headers={"X-Filename": "other.pdf"})[0].status, 200)
        first, second = self.sent(), self.sent()
        self.assertEqual((self.look(first)[1]["ahead"], self.look(second)[1]["ahead"]), (0, 1))
        order = []
        real = ocr._read
        with mock.patch.object(ocr, "_read", lambda job, stop=None: (order.append(job["file_id"]), real(job, stop))):
            ocr.run_waiting()
        self.assertEqual((order[:2], len(order)), ([first, second], 6))

    def test_a_page_that_cant_be_read_says_why_and_a_blank_one_too(self):
        self.stand.set("mode", "fail")
        file_id = self.sent()
        ocr.run_waiting()
        self.assertEqual(self.look(file_id), (200, {"state": "unread", "why": ""}))
        self.stand.set("mode", "")
        self.stand.say(" \n| ~\n")
        file_id = self.sent()
        ocr.run_waiting()
        self.assertEqual(self.look(file_id)[1], {"state": "unread", "why": "No words were found on it."})
        big = self.sent(data=png_header(9000, 9000))
        ocr.run_waiting()
        self.assertEqual(self.look(big)[1]["why"], "The picture is 81 megapixels, more than is read.")

    def test_a_pdf_with_its_own_text_is_read_at_once(self):
        file_id = self.sent(name="log.pdf", data=text_pdf("Ann 8 hours, set two toilets and hung the bathroom door today"))
        self.assertEqual(ocr.queue(self.company), [])
        status, got = self.look(file_id)
        self.assertEqual((got["state"], "set two toilets" in got["text"]), ("read", True), got)

    def test_types_that_cant_be_read_are_refused_and_nothing_is_kept(self):
        for name, word in (("IMG_1.HEIC", "HEIC"), ("a.gif", "file type"), ("notes.txt", "file type"), ("page", "file type")):
            res, got = self.send(name=name)
            self.assertEqual(res.status, 409, name)
            self.assertIn(word, got["error"])
        self.assertEqual((self.on_disk(), self.state().get("day_pages")), ([], None))

    def test_the_storage_cap_and_the_hourly_limit_are_the_uploads_own(self):
        with mock.patch.object(importer, "CAP_FOR", lambda company_id: 10):
            res, got = self.send()
        self.assertEqual((res.status, "storage is full" in got["error"]), (409, True))
        file_id = self.sent()
        self.assertEqual(importer.storage_used_bytes(self.company), len(PNG), "it counts while it waits")
        with mock.patch.object(server, "uploads_per_hour", lambda: (0, 0)):
            self.assertEqual(self.send()[0].status, 429)
        self.assertEqual(self.on_disk(), [f"{file_id}.png"])

    def test_with_ocr_off_it_isnt_offered_and_a_photo_is_refused(self):
        me = lambda cookie: self.request("GET", "/api/auth/me", cookie=cookie)[1]["reads_photos"]
        self.assertTrue(me(self.ann))
        res, _ = self.request("POST", "/api/auth/login", {"email": auth.DEMO_EMAIL, "password": auth.DEMO_PASSWORD})
        demo = res.getheader("Set-Cookie").split(";")[0]
        self.assertFalse(me(demo), "the demo's files are never read")
        waiting = self.sent()
        with mock.patch.dict(os.environ, {"OCR_ENABLED": ""}):
            self.assertFalse(me(self.ann))
            self.assertEqual(self.send()[1]["error"], day_pages.OFF)
            self.assertEqual(self.look(waiting)[1], {"state": "unread", "why": day_pages.OFF})


class OnlyItsSender(DayPage):
    def test_another_member_another_company_and_the_signed_out_get_nothing(self):
        file_id = self.sent(name="Secret page.png")
        ocr.run_waiting()
        for cookie in (self.bob, self.mal):
            self.assertEqual(self.look(file_id, cookie), (404, {"error": day_pages.GONE}))
            self.assertEqual(self.request("POST", f"/api/day-pages/{file_id}/remove", {}, cookie=cookie)[0].status, 200)
        self.assertEqual(self.request("GET", f"/api/day-pages/{file_id}")[0].status, 401)
        self.assertEqual(self.look(file_id)[0], 200, "someone else's Remove took nothing off")
        # Not by its file address either, for anyone, and no page or export names it.
        for cookie in (self.ann, self.bob, self.mal):
            self.assertEqual(self.request("GET", f"/api/files/{file_id}", cookie=cookie)[0].status, 404)
        for path in ("/api/state", "/api/export", f"/api/jobs/{self.job_id}"):
            for cookie in (self.ann, self.bob):
                got = json.dumps(self.request("GET", path, cookie=cookie)[1])
                self.assertNotIn("Secret page", got, path)
                self.assertNotIn(file_id, got, path)
        # Naming it on a job record of their own files nothing.
        status, got = self.save(cookie=self.bob, pages=[{"file_id": file_id, "as": "diary"}])
        self.assertEqual((status, got["pages_gone"]), (200, 1))
        self.assertNotIn(file_id, json.dumps(self.state().get("files") or []))

    def test_it_takes_the_job_record_permission(self):
        file_id = self.sent()
        ocr.run_waiting()
        with mock.patch.object(server, "may_take", lambda user, action, state: action != "daily-record"):
            self.assertEqual(self.look(file_id)[0], 404)
            before = self.on_disk()
            self.assertEqual(self.send()[0].status, 403)
        self.assertEqual(self.on_disk(), before, "a refused photo isn't left on the disk")


class SavedOrLeft(DayPage):
    def test_the_save_files_it_as_a_diary_page_with_the_entry(self):
        file_id = self.sent(name="Tuesday.png")
        ocr.run_waiting()
        status, got = self.save(pages=[{"file_id": file_id, "as": "diary"}], said=PAGE)
        self.assertEqual(status, 200, got)
        self.assertNotIn("pages_gone", got)
        state = self.state()
        entry = state["daily_records"][-1]
        rec = next(r for r in state["jobs"][0]["records"] if file_id in (r.get("file_ids") or []))
        self.assertEqual((rec["kind"], rec["label"], rec["daily_record_id"], entry["attachments"]), ("note", "Diary page", entry["id"], [rec["id"]]))
        self.assertNotIn("awaiting_record", rec)
        self.assertEqual((state["day_pages"], [f["name"] for f in state["files"]]), ([], ["Tuesday.png"]))
        self.assertEqual(self.look(file_id)[0], 404, "its text is no longer served")
        # Edit keeps it: the row the page makes of it carries its record.
        status, got = self.post(f"/api/jobs/{self.job_id}/daily-record-edit/{entry['id']}", {"notes": "Moved it twice",
                                "entries": [{"section": "other", "row": 0, "kind": "note", "label": "Diary page", "record_id": rec["id"]}]})
        self.assertEqual(status, 200, got)
        self.assertEqual(self.state()["daily_records"][-1]["attachments"], [rec["id"]])

    def test_a_delivery_ticket_goes_on_the_delivery_row_it_was_read_into(self):
        one, two = self.sent(), self.sent()
        status, got = self.save(entries=[{"section": "delivery", "row": 0, "supplier": "Ferguson", "number": "1042", "what": "the vanity"}],
                                pages=[{"file_id": one, "as": "delivery", "row": 0}, {"file_id": two, "as": "delivery", "row": 1}])
        self.assertEqual(status, 200, got)
        recs = {r["file_ids"][0]: r for r in self.state()["jobs"][0]["records"] if r.get("file_ids")}
        self.assertEqual((recs[one]["kind"], recs[one]["ticket_type"], recs[one]["label"], recs[one]["note"]), ("ticket", "delivery", "Delivery ticket: Ferguson #1042", "the vanity"))
        self.assertEqual((recs[two]["kind"], recs[two]["ticket_type"]), ("ticket", "delivery"))

    def test_the_photo_alone_is_a_record_before_it_is_even_read(self):
        file_id = self.sent()
        status, got = self.save(notes="", pages=[{"file_id": file_id, "as": "diary"}])
        self.assertEqual(status, 200, got)
        self.assertEqual([r["label"] for r in self.state()["jobs"][0]["records"] if r.get("file_ids")], ["Diary page"])
        self.assertEqual(ocr.run_waiting(), 1)

    def test_a_save_refused_keeps_it_waiting_and_one_sent_twice_files_it_once(self):
        file_id = self.sent()
        page = [{"file_id": file_id, "as": "diary"}]
        self.assertEqual(self.save(pages=page, date="2999-01-01")[0], 409)
        self.assertEqual((self.look(file_id)[0], self.state().get("files") or []), (200, []))
        self.assertEqual(self.save(pages=page)[0], 200)
        status, got = self.save(pages=page)   # the first answer was lost
        self.assertEqual(status, 200, got)
        state = self.state()
        self.assertEqual((len(state["daily_records"]), len([r for r in state["jobs"][0]["records"] if r.get("file_ids")])), (1, 1))

    def test_a_photo_named_twice_is_filed_once(self):
        file_id = self.sent()
        status, got = self.save(pages=[{"file_id": file_id, "as": "diary"}, {"file_id": file_id, "as": "delivery", "row": 0}])
        self.assertEqual(status, 200, got)
        job = next(j for j in self.state()["jobs"] if j["id"] == self.job_id)
        self.assertEqual([r["label"] for r in job["records"] if file_id in (r.get("file_ids") or [])], ["Diary page"])
        self.assertEqual([r for r in job["records"] if r.get("kind") == "ticket"], [])
        self.assertEqual(self.state().get("day_pages"), [])

    def test_a_save_that_asks_about_more_than_is_left_files_the_photo_once_it_is_answered(self):
        status, got = self.post(f"/api/jobs/{self.job_id}/sov", {"op_pct": "0", "lines": [{"description": "Water closets", "quantity": "2", "unit": "EA", "rate": "10000"}]})
        self.assertEqual(status, 200, got)
        line = next(j for j in self.state()["jobs"] if j["id"] == self.job_id)["sov"]["lines"][0]["id"]
        file_id = self.sent()
        body = {"pages": [{"file_id": file_id, "as": "diary"}], "sections": {"quantities": [{"line_id": line, "qty": "5"}]}}
        status, got = self.save(**body)
        self.assertEqual((status, bool(got.get("over_schedule"))), (409, True), got)
        self.assertEqual([e["file"]["id"] for e in self.state()["day_pages"]], [file_id], "still waiting")
        self.assertEqual(self.save(**body, over_ok=True)[0], 200)
        records = [r for j in self.state()["jobs"] for r in j["records"] if file_id in (r.get("file_ids") or [])]
        self.assertEqual((len(records), self.state().get("day_pages")), (1, []))

    def test_a_company_made_read_only_with_a_page_waiting_saves_nothing_and_loses_nothing(self):
        file_id = self.sent()
        ocr.run_waiting()
        with server.company_lock(self.company):
            state = server.load_company(self.company)
            state["company"]["read_only"] = "payment is past due"
            server.save_company(self.company, state)
        self.assertTrue(server.read_only_reason(self.company), "held")
        self.assertEqual(self.look(file_id)[1]["state"], "read")
        status, got = self.post("/api/record-words", {"text": "Ann 8 hrs", "job_id": self.job_id, "page": True})
        self.assertEqual((status, got["draft"]["crew"][0]["confidence"]), (200, "check"), "trying it changes nothing")
        self.assertEqual(self.save(pages=[{"file_id": file_id, "as": "diary"}])[0], 403)
        self.assertEqual(self.send()[0].status, 403)
        state = self.state()
        self.assertEqual((state.get("daily_records") or [], [e["file"]["id"] for e in state["day_pages"]], [n for n in self.on_disk() if n.endswith(".png")]), ([], [file_id], [f"{file_id}.png"]))

    def test_a_job_finished_meanwhile_keeps_the_page_for_another(self):
        file_id = self.sent()
        with server.company_lock(self.company):
            state = server.load_company(self.company)
            next(j for j in state["jobs"] if j["id"] == self.job_id)["closed"] = True
            server.save_company(self.company, state)
        status, got = self.post("/api/record-words", {"text": "Ann 8 hrs", "job_id": self.job_id})
        self.assertEqual((status, "closed" in got["error"]), (409, True))
        self.assertEqual(self.save(pages=[{"file_id": file_id, "as": "diary"}])[0], 409)
        self.assertEqual([e["file"]["id"] for e in self.state()["day_pages"]], [file_id])
        self.assertEqual(self.state().get("daily_records") or [], [])

    def test_with_the_storage_full_the_day_still_saves_without_a_photo(self):
        with mock.patch.object(importer, "CAP_FOR", lambda company_id: 10):
            self.assertEqual(self.send()[0].status, 409)
            self.assertEqual(self.save()[0], 200)
        self.assertEqual((len(self.state()["daily_records"]), self.on_disk()), (1, []))

    def test_taken_off_it_is_deleted_with_its_text_and_its_place_in_the_queue(self):
        read, waiting = self.sent(), None
        ocr.run_waiting()
        waiting = self.sent()
        self.assertEqual(len(self.on_disk()), 3)
        for file_id in (read, waiting):
            self.assertEqual(self.request("POST", f"/api/day-pages/{file_id}/remove", {}, cookie=self.ann)[0].status, 200)
            self.assertEqual(self.look(file_id)[0], 404)
        self.assertEqual((self.on_disk(), ocr.queue(self.company), self.state()["day_pages"], ocr.run_waiting()), ([], [], [], 0))

    def test_left_a_day_it_is_deleted_by_the_hourly_loop_and_by_the_next_photo(self):
        kept, old = self.sent(cookie=self.bob), self.sent()

        def age(file_id):
            with server.company_lock(self.company):
                state = server.load_company(self.company)
                for e in state["day_pages"]:
                    if e["file"]["id"] == file_id:
                        e["at"] = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat(timespec="seconds")
                server.save_company(self.company, state)
        age(old)
        self.assertEqual(self.look(old)[0], 404)
        self.assertEqual(monthly._day_pages(server.SITE), [f"{self.company}: 1 photos of a page left without a job record, deleted"])
        self.assertEqual((self.on_disk(), monthly._day_pages(server.SITE)), ([f"{kept}.png"], []))
        age(kept)
        new = self.sent()
        self.assertEqual(self.on_disk(), [f"{new}.png"])
        # Gone before the save: the rest of the record is saved, and the answer says so.
        status, got = self.save(cookie=self.bob, pages=[{"file_id": kept, "as": "diary"}])
        self.assertEqual((status, got["pages_gone"], len(self.state()["daily_records"])), (200, 1, 1))

    def test_one_person_keeps_ten_waiting_at_most(self):
        bobs = self.sent(cookie=self.bob)
        ids = [self.sent() for _ in range(day_pages.MAX_WAITING + 2)]
        self.assertEqual([e["file"]["id"] for e in self.state()["day_pages"]], [bobs, *ids[2:]])
        self.assertEqual(len([n for n in self.on_disk() if n.endswith(".png")]), day_pages.MAX_WAITING + 1)

    def test_a_malformed_list_of_pages_is_no_error(self):
        for pages in ("x", {}, [None], [[1]], [{"file_id": ["a"], "as": 3, "row": "x"}]):
            self.assertEqual(self.save(pages=pages)[0], 200, pages)


if __name__ == "__main__":
    unittest.main()
