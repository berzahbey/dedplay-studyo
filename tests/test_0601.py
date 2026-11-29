"""0.5.101: çevirici yeniden başlarken (bağlantı hatası) kitap "sadece Türkçe" bırakılmaz; çevirici gelene kadar beklenir.
Çeviri hatası (bağlantı dışı) eskisi gibi uyarıyla biter."""
import os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import requests
from kutuphane import depo

B = []
def ok(k, ad): B.append(bool(k)); print(("GECTI " if k else "KALDI ") + ad)

durum = {}
depo.K = types.SimpleNamespace(yukle=lambda y: {"bolumler": []}, kaydet=lambda k, y: None)
depo.kitap_yolu = lambda kid: "/yok"
depo.durum_asama = lambda kid, m: durum.setdefault("asama", []).append(m)
depo.durum_yaz = lambda kid, **kw: durum.update(kw)
depo.time = types.SimpleNamespace(sleep=lambda s: None)
depo.OSM_BAGLANTI_DENEME = 5

say = {"n": 0}
def cevir_iki_kez_kopuk(kit, cb, zorla=False):
    say["n"] += 1
    if say["n"] <= 2:
        raise requests.exceptions.ConnectionError("Remote end closed connection without response")
depo.osmanlica = types.SimpleNamespace(kitabi_cevir=cevir_iki_kez_kopuk)
depo._osmanlica("k1")
ok(say["n"] == 3 and durum.get("uyari", "x") is None, f"bağlantı iki kez koptu, üçüncüde çevrildi, uyarı yok (deneme {say['n']})")
ok(any("bekleniyor" in m for m in durum["asama"]), "beklerken aşama yazılır")

durum.clear(); say["n"] = 0
def hep_kopuk(kit, cb, zorla=False):
    say["n"] += 1; raise requests.exceptions.ConnectionError("refused")
depo.osmanlica = types.SimpleNamespace(kitabi_cevir=hep_kopuk)
depo._osmanlica("k2")
ok(say["n"] == 6 and "sadece Türkçe" in durum.get("uyari", ""), "çevirici hiç gelmezse sınırdan sonra eskisi gibi uyarı")

durum.clear(); say["n"] = 0
def bozuk(kit, cb, zorla=False):
    say["n"] += 1; raise ValueError("bozuk cevap")
depo.osmanlica = types.SimpleNamespace(kitabi_cevir=bozuk)
depo._osmanlica("k3")
ok(say["n"] == 1 and "sadece Türkçe" in durum.get("uyari", ""), "bağlantı dışı hata beklenmeden uyarıyla biter")
print("SONUC:", "HEPSI GECTI" if all(B) else f"{B.count(False)} TEST KALDI")
sys.exit(0 if all(B) else 1)
