"""The reader fixes that came out of scoring the first trained model on the test pack."""
from parsers.general import keywords, model


def test_a_checked_box_picks_the_priority():
    assert keywords._clean("priority", "Emergency   [X] Routine") == "normal"
    assert keywords._clean("priority", "[ ] Emergency  [x] Urgent  [ ] Routine") == "urgent"
    assert keywords._clean("priority", "Emergency / Urgent / Routine") is None    # a blank form, nothing picked
    assert keywords._clean("priority", "High") == "high"


def test_a_city_state_zip_line_counts():
    assert keywords.match_label("City/State/Zip: Wellsville, UT 84339")[0] == "city"
    assert keywords._clean("city", "Wellsville, UT 84339") == "Wellsville, UT 84339"
    assert keywords._clean("city", "Logan") == "Logan"
    assert keywords._clean("city", "Call before 9 am please") is None


def test_a_label_stuck_on_the_end_gets_cut_off():
    text = "Work Order #: 4471   Date: 11/18/2026\nTenant: Dana Whitfield   Unit #: 12B"
    assert model._trim_label("4471 Date", text) == "4471"
    assert model._trim_label("4471", text) == "4471"
    assert model._trim_label("Dana Whitfield", text) == "Dana Whitfield"
    assert model._trim_label("Tom & Ellen Vasquez", "Tenant: Tom & Ellen Vasquez") == "Tom & Ellen Vasquez"


def test_a_wrapped_phone_comes_back_on_one_line(monkeypatch):
    text = "Tenant: Dana Whitfield\nPhone: (435) 555-\n0182\nAddress: 77 S 100 W, Hyde Park\nDishwasher won't drain."
    monkeypatch.setattr(model, "ask", lambda t, s: {
        "is_work_order": True, "work_order_number": "", "company": "", "tenant_name": "Dana Whitfield",
        "tenant_phone": "(435) 555-\n0182", "street_address": "77 S 100 W", "unit": "", "city_state_zip": "Hyde Park",
        "description": "Dishwasher won't drain.", "priority": "not stated"})
    fields, is_wo, warnings = model.extract(text, "pdf")
    assert fields["phone"] == "(435) 555-0182" and is_wo and not warnings
