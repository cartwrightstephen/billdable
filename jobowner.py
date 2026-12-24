"""Two answers about a job that several pages need, each kept once: who hired the company, and who
owns the property (Dec 24). They used to be one question on the lien dates ("Public project" was one
of the answers to who hired you) and two on prompt pay, and neither page read the other: a public job
under a general contractor went on showing private lien deadlines.

Kept in job["prompt_pay"]["hired"] and ["owner"], where prompt pay always had them. The lien dates
(compliance.py) read and write the same ones. From before, and still read:

- state["compliance"]["liens"][job]["tier"]: who hired you, as the lien dates kept it. Where the two
  disagree the one saved last counts, and either page's next save makes them the same.
- tier "public": a public job, with neither the kind of owner nor who hired you said. It is public
  until someone says who owns it. Once another tier is picked, "public": True keeps that.

An owner nobody has said is asked for, never guessed: the lien dates stay up.
"""

from __future__ import annotations

from typing import Any

OWNERS = {"private": "A private owner", "public": "The state, a county, a city, a school or another public owner",
          "small_local": "A county under 10,000 people or a city under 2,500", "federal": "The federal government"}
PUBLIC_OWNERS = {"public", "small_local", "federal"}
STATE_OR_LOCAL = {"public", "small_local"}
HIRED = {"owner": "The owner", "contractor": "The general contractor", "lower": "Another subcontractor"}


def _lien(state: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    return ((state.get("compliance") or {}).get("liens") or {}).get(job["id"]) or {}


def _client_type(state: dict[str, Any], job: dict[str, Any]) -> str:
    from domain import client_type_of
    return client_type_of(next((p for p in state.get("payers", []) if p.get("id") == job.get("payer_id")), {}))


def saved_hired(state: dict[str, Any], job: dict[str, Any]) -> tuple[str, str]:
    """(who hired the company as a person said it, "saved" or "lien": which page's answer it is), or ("", "")."""
    mine, lien = job.get("prompt_pay") or {}, _lien(state, job)
    here, there = mine.get("hired") if mine.get("hired") in HIRED else "", lien.get("tier") if lien.get("tier") in HIRED else ""
    if here and there and here != there and str(lien.get("updated_at") or "") > str(mine.get("updated_at") or ""):
        here = ""
    return (here, "saved") if here else (there, "lien") if there else ("", "")


def owner(state: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    """{owner: a key of OWNERS or "", from: "saved", "client" or "", public: on public property as far
    as anyone has said (its kind may still be unknown)}."""
    said, kind = (job.get("prompt_pay") or {}).get("owner"), _client_type(state, job)
    if said in OWNERS:
        return {"owner": said, "from": "saved", "public": said in PUBLIC_OWNERS}
    lien = _lien(state, job)
    if kind == "public" or lien.get("tier") == "public" or lien.get("public"):
        return {"owner": "", "from": "", "public": True}
    return {"owner": "private", "from": "client", "public": False} if kind in {"owner", "homeowner"} else {"owner": "", "from": "", "public": False}


def keep(job: dict[str, Any], **answers: str) -> None:
    """Save hired or owner on the job; a blank takes the answer off."""
    kept = {**(job.get("prompt_pay") or {})}
    for key, value in answers.items():
        kept.pop(key, None)
        if value:
            kept[key] = value
    if kept or job.get("prompt_pay"):
        job["prompt_pay"] = kept
