from helpers import headers, user


def test_receipt_collection_reverse(env):
    client, Session = env
    user(Session, "boss", "admin")
    from app.services import seed_defaults
    with Session() as s:
        seed_defaults(s)
        s.commit()
    h = headers(client, "boss")
    n = client.post("/members", json={"name": "A", "cpr": "000000001", "email": "a@b.c", "mobile": "1", "whatsapp": "1"},
                    headers=h).json()["member_number"]
    paid = client.post(f"/members/{n}/payments", json={"months": {"membership": 6}, "codes": ["membership"], "method": "card"}, headers=h)
    if paid.status_code == 422:
        paid = client.post(f"/members/{n}/payments", json={"months": 6, "codes": ["membership"], "method": "card"}, headers=h)
    no = paid.json()["receipt_no"]
    url = client.get(f"/receipts/{no}/link", headers=h).json()["url"]
    t = url.split("t=")[1]
    r = client.get(f"/public/receipts/{no}?t={t}").json()
    assert (r["net"], r["vat"], r["gross"]) == ("16.500", "1.500", "15.000")
    assert [i["months"] for i in r["items"]] == [6, 6, 6]
    assert client.get(f"/public/receipts/{no}?t=bad").status_code == 404
    assert client.get(f"/public/receipts/{no}/qr?t={t}").status_code == 200
    assert client.get("/collection", headers=h).json()["total"] == "16.500"
    assert client.post(f"/receipts/{no}/reverse", json={"reason": "wrong entry"}, headers=h).status_code == 200
    assert client.get("/collection", headers=h).json()["total"] == "0.000"
