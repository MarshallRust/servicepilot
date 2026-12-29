"""Appointment times on work orders.

    cd backend
    python -m pytest tests/test_appointments.py
"""
import pytest

import security
from tests.test_api import add_member, find, new_org, new_wo


@pytest.fixture(autouse=True)
def reset_limits():
    for lim in (security.failed_by_email, security.failed_by_ip, security.signups_by_ip,
                security.invite_checks_by_ip, security.uploads_by_user):
        lim.hits.clear()


def test_an_appointment_can_have_a_time():
    desk = new_org()
    wo = new_wo(desk, appointmentDate="2027-01-04", appointmentTime="14:30")
    assert wo["appointmentDate"] == "2027-01-04" and wo["appointmentTime"] == "14:30"
    assert find(desk, wo["id"])["appointmentTime"] == "14:30"
    assert new_wo(desk, appointmentDate="2027-01-04")["appointmentTime"] == ""      # any time that day


def test_no_day_means_no_time():
    desk = new_org()
    assert new_wo(desk, appointmentTime="09:00")["appointmentTime"] == ""
    wo = new_wo(desk, appointmentDate="2027-01-04", appointmentTime="09:00")
    r = desk.patch(f"/api/work-orders/{wo['id']}", {"appointmentDate": ""})
    assert r.json()["appointmentDate"] == "" and r.json()["appointmentTime"] == ""


@pytest.mark.parametrize("bad", ["9:30", "24:00", "12:60", "9am", "09:30:00", "<b>"])
def test_odd_times_are_refused(bad):
    desk = new_org()
    r = desk.post("/api/work-orders", {"customer": "Dana", "appointmentDate": "2027-01-04", "appointmentTime": bad})
    assert r.status_code == 422


def test_changing_the_time():
    desk = new_org()
    wo = new_wo(desk, appointmentDate="2027-01-04", appointmentTime="09:00")
    assert desk.patch(f"/api/work-orders/{wo['id']}", {"appointmentTime": "07:15"}).json()["appointmentTime"] == "07:15"
    assert desk.patch(f"/api/work-orders/{wo['id']}", {"appointmentTime": ""}).json()["appointmentTime"] == ""


def test_contractors_cant_move_the_time():
    desk = new_org()
    con = add_member(desk)
    wo = new_wo(desk, appointmentDate="2027-01-04", appointmentTime="09:00", assigneeIds=[con.id])
    assert con.patch(f"/api/work-orders/{wo['id']}", {"appointmentTime": "10:00"}).status_code == 403
