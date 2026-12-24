from helpers import headers, user


def test_books_and_rates(env):
    client, Session = env
    user(Session, "boss", "admin")
    from app.services import seed_defaults
    with Session() as s:
        seed_defaults(s)
        s.commit()
    h = headers(client, "boss")
    n = client.post("/members", json={"name": "A", "cpr": "000000001", "email": "a@b.c", "mobile": "1", "whatsapp": "1"},
                    headers=h).json()["member_number"]
    code = client.post("/library/books", json={"name": "Test", "book_no": "E1"}, headers=h).json()["barcodes"][0]
    assert client.get("/library/catalogue/barcodes?label=no", headers=h).json() == [code]
    who = client.get(f"/library/scan-person?code={n}", headers=h).json()
    body = {"id": who["id"], "barcodes": [code]}
    assert client.post("/library/issue", json=body, headers=h).status_code == 200
    assert client.post("/library/issue", json=body, headers=h).status_code == 409
    assert client.get("/library/reports/due", headers=h).json()["total"] == 0
    assert client.post("/library/return", json=body, headers=h).status_code == 200
    guest = {"name": "Visitor", "mobile": "97311111111", "id_number": "000000009"}
    gid = client.post("/library/guests", json=guest, headers=h).json()["id"]
    assert client.post("/library/issue", json={"id": gid, "guest": True, "barcodes": [code]}, headers=h).status_code == 200
    assert client.post(f"/library/guests/{gid}/end", headers=h).status_code == 409
    rate = {"subscription": "Badminton", "charge": "Badminton", "monthly_rate": "4.000", "valid_from": "2027-01-01"}
    assert client.post("/settings/rates", json=rate, headers=h).status_code == 200
    join = {"subscription": "badminton", "start": "2027-01-01"}
    assert client.post(f"/members/{n}/subscriptions", json=join, headers=h).status_code == 201
    join["family_id"] = client.post(f"/members/{n}/family", json={"relation": "child", "in_bahrain": False, "school": "Not at school yet", "name": "Child One", "date_of_birth": "2018-01-01"}, headers=h).json()["id"]
    assert client.post(f"/members/{n}/subscriptions", json=join, headers=h).status_code == 201
    assert client.post(f"/members/{n}/subscriptions", json=join, headers=h).status_code == 409
    subs = client.get(f"/members/{n}", headers=h).json()["subscriptions"]
    keys = [x["code"] for x in subs if x["code"].startswith("badminton")]
    assert len(set(keys)) == 2
    body = {"months": 1, "codes": keys, "method": "cash"}
    no = client.post(f"/members/{n}/payments", json=body, headers=h).json()["receipt_no"]
    t = client.get(f"/receipts/{no}/link", headers=h).json()["url"].split("t=")[1]
    items = client.get(f"/public/receipts/{no}?t={t}").json()["items"]
    assert [i["months"] for i in items] == [1, 1]
