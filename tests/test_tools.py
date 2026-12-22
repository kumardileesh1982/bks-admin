from datetime import date
from io import BytesIO

from openpyxl import load_workbook

from helpers import headers, user


def test_excel_update_and_clear(env):
    client, Session = env
    user(Session, "boss", "admin")
    from app.services import seed_defaults
    with Session() as s:
        seed_defaults(s)
        s.commit()
    h = headers(client, "boss")
    n = client.post("/members", json={"name": "A", "cpr": "000000001", "email": "a@b.c", "mobile": "1", "whatsapp": "1",
                                      "date_joined": "2026-10-01"}, headers=h).json()["member_number"]
    client.get(f"/members/{n}", headers=h)
    wb = load_workbook(BytesIO(client.get("/admin/members.xlsx", headers=h).content))
    head = [c.value for c in wb.active[1]]
    wb.active.cell(2, head.index("name") + 1, "B")
    wb.active.cell(2, head.index("paid_till") + 1, date(2026, 11, 30))
    out = BytesIO()
    wb.save(out)

    def send(apply):
        return client.post(f"/admin/update-members?apply={apply}", files={"file": ("m.xlsx", out.getvalue())}, headers=h).json()

    assert len(send("false")["changes"]) == 2
    assert client.get(f"/members/{n}/details", headers=h).json()["name"] == "A"
    assert send("true")["problems"] == []
    assert send("false")["changes"] == []
    assert client.post(f"/members/{n}/status", json={"status": "on_hold", "reason": "testing"}, headers=h).status_code == 200
    assert client.post("/admin/clear-test-data", json={"confirm": "no"}, headers=h).status_code == 422
    assert client.post("/admin/clear-test-data", json={"confirm": "DELETE TEST DATA"}, headers=h).json()["removed"] == 1
    client.post("/admin/go-live", json={"confirm": "GO LIVE"}, headers=h)
    assert client.post("/admin/clear-test-data", json={"confirm": "DELETE TEST DATA"}, headers=h).status_code == 403
