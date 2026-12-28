"""Finding sentences for a person to approve: what the government said, and what companies promised."""

from datetime import date

import pytest

from openbb_vahan.quotes import companies_in, due_in, promises, sentences, statements, topics_in

DAY = date(2026, 12, 24)


def test_a_text_is_split_into_its_sentences_and_not_at_abbreviations():
    assert sentences("The price is Rs. 942 per cylinder. No. 5 was sold, i.e. In Delhi.  It rose; Then it fell.") == [
        "The price is Rs. 942 per cylinder.", "No. 5 was sold, i.e. In Delhi.", "It rose;", "Then it fell."]


@pytest.mark.parametrize("hyphen", ["\x02", "\ufffe"])
def test_marks_that_a_pdf_uses_for_a_hyphen_are_one(hyphen):
    """Excel cannot hold them, so one would cost the whole file."""
    assert sentences(f"A low{hyphen}carbon plan\x07 is\x00 ready.") == ["A low-carbon plan is ready."]


@pytest.mark.parametrize(("said", "topics"), [
    ("Under-recoveries were more than Rs 74000 crore.", ["losses"]),
    ("The implicit subsidy (under recovery) was Rs 500.", ["losses"]),
    ("Government paid a compensation of Rs. 22,000 crore.", ["compensation"]),
    ("This led to a burden of Rs.5323.43 Cr on OMCs.", ["losses"]),
    ("The Retail Selling Price of LPG is Rs. 942.", ["prices"]),
    ("The refining capacity is 267.1 MMTPA.", ["capacity"]),
    ("Storage capacity would increase to 11.83 MMT and prices fell 2%.", ["prices", "capacity"]),
    ("Over 8075 distributorships were commissioned.", []),
])
def test_what_a_sentence_is_about(said, topics):
    assert topics_in(said) == topics


@pytest.mark.parametrize(("said", "companies"), [
    ("BPCL's plant and HPCL's plant", ["BPCL", "HPCL"]),
    ("Indian Oil Corporation and IOCL", ["IOCL"]),
    ("accumulated under-recoveries of the PSU OMCs", ["public sector oil marketing companies"]),
    ("Public Sector Oil Marketing Companies (PSU OMCs) and private sector", ["public sector oil marketing companies"]),
    ("the Indian oil market", []),
])
def test_only_companies_that_are_named_are_noted(said, companies):
    """Which companies a group's name means is for a person to add."""
    assert companies_in(said) == companies


@pytest.mark.parametrize(("said", "words", "day"), [
    ("completion will be end of February 2028.", "end of February 2028", date(2028, 2, 29)),
    ("release before 31 March 2027", "before 31 March 2027", date(2027, 3, 31)),
    ("ready by 31st March, 2027", "by 31st March, 2027", date(2027, 3, 31)),
    ("ready by June 30, 2027", "by June 30, 2027", date(2027, 6, 30)),
    ("by the end of the financial year 2026\u201327, including", "by the end of the financial year 2026\u201327", date(2027, 3, 31)),
    ("commissioning in Q1 of FY 2027\u201328.", "in Q1 of FY 2027\u201328", date(2027, 6, 30)),
    ("ready by FY27", "by FY27", date(2027, 3, 31)),
    ("to around 300 MMTPA by the year 2030.", "by the year 2030", date(2030, 12, 31)),
    ("emissions by 2046", "by 2046", date(2046, 12, 31)),
    ("ready by 31 February 2027", None, None),
    ("sold 2030 units", None, None),
])
def test_when_a_promise_is_due(said, words, day):
    assert due_in(said) == ((words, day) if words else None)


def test_a_statement_is_the_exact_sentence_with_a_number():
    said = "Government has paid to the OMCs a compensation of Rs. 22,000 crore in FY 2022-23."
    found = statements([f"Prices of LPG are linked to the market. {said}", "The weather was good on 5 days in December, he said."],
                       "LPG supply", DAY)
    assert [(d.kind, d.said, d.said_on, d.topics, d.document) for d in found] == [
        ("statement", said, DAY, ["compensation"], "LPG supply")]
    assert found[0].about == "Prices of LPG are linked to the market."


def test_a_statement_about_a_company_is_kept_without_a_number():
    said = "BPCL and HPCL are free to determine the prices of commercial cylinders."
    [found] = statements([said], "LPG supply", DAY)
    assert found.companies == ["BPCL", "HPCL"]


def test_the_same_sentence_twice_is_one_statement():
    said = "Refining capacity of the country now stands at 267.1 MMTPA."
    assert len(statements([said, said], "Review", DAY)) == 1


def test_a_promise_has_its_due_date_its_page_and_the_words_before_it():
    pages = ["Our report.", "Laying of a 28 inch line at a cost of 205 Crore. The anticipated completion will be end of May 2028."]
    [found] = promises(pages, "Annual report 2025-26", after=date(2026, 3, 31), company="CPCL")
    assert (found.kind, found.said, found.due, found.due_by, found.page, found.companies) == (
        "promise", "The anticipated completion will be end of May 2028.", "end of May 2028", date(2028, 5, 31), 2, ["CPCL"])
    assert found.about == "Laying of a 28 inch line at a cost of 205 Crore."


@pytest.mark.parametrize("said", [
    "The Project was completed in February 2026 at a cost of 20 crore.",  # over already
    "The Project was completed in time, the company said in May 2027.",  # not a promise
    "The interim dividend will be paid on or before 21st November 2027.",
    "The auditor will be appointed for a term until March 2028.",
    "The refinery will be expanded to a much larger size soon.",
])
def test_what_is_not_a_promise_with_a_date(said):
    assert promises([said], "Annual report", after=date(2026, 3, 31), company="CPCL") == []


def test_a_promise_in_a_release_counts_only_if_it_names_a_company():
    said = ["HPCL's refinery is expected to be commissioned by March 2027.", "Capacity is expected to reach 300 MMTPA by the year 2030."]
    found = promises(said, "Review", after=DAY, said_on=DAY, said_by="Government")
    assert [(d.companies, d.page, d.said_on, d.said_by) for d in found] == [(["HPCL"], None, DAY, "Government")]
