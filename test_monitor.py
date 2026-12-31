import datetime as dt
import monitor as m

R = """<div>3699 zł</div><div>sty 2027</div><div>3599 zł</div><div>lut 2027</div><div>BRAK LOTÓW</div><div>kwi 2027</div>
<p>Wylot 26.02.2027: 1 440 zł/os.</p><p>Powrót 06.03.2027: 2 159 zł/os.</p>"""
I = """<b>Wylot:</b> poniedziałek, 4 sty <h6>Warszawa-Okęcie 19:30</h6> (WAW) <h6>Bangkok 11:50</h6>
<b>Powrót:</b> wtorek, 12 sty <h6>Bangkok 13:45</h6><b>4&nbsp;996 zł</b> /os."""

r = m.parse_rainbow(m.to_text(R))
assert [o["price"] for o in r] == [3699, 3599, 3599], r
i = m.parse_itaka(m.to_text(I + I), dt.date(2026, 12, 31))
assert len(i) == 1 and i[0]["price"] == 4996 and i[0]["when"].startswith("04.01.2027 – 12.01.2027, Warszawa"), i
offer = {"id": "a", "price": 3599, "limit": 3600}
assert m.select_new([offer], {}) == [offer]
assert m.select_new([offer], {"a": 3599}) == []
assert m.select_new([offer], {"a": 3700}) == [offer]
assert m.select_new([{**offer, "limit": 3000}], {}) == []
print("OK")
