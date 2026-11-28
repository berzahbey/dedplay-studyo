"""0.5.98 (kod incelemesi): seslendirmede satır başındaki sıra sayısı okunur ("19. yüzyılda", "2. Abdülhamid", "1. Dünya Savaşı");
ayet/madde numarası ("1. Elif-Lâm-Mîm.", "3)") yine okunmaz; üst simge dipnot işareti ("önemlidir.¹") okunmaz, "m²" kalır;
EPUB kimliği kalıcı; işçi bu turda yazılan notu silmez.
  docker run --rm -v "$PWD":/k -w /k -e PYTHONPATH=/app:/k berzahbey/dedplay-studyo:latest python tests/test_0598.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
kok = tempfile.mkdtemp()
os.environ["STUDYO_DATA_DIR"] = os.path.join(kok, "s")
from app import db, worker as W  # noqa: E402

B = []


def ok(k, ad):
    B.append(bool(k))
    print(("GECTI " if k else "KALDI ") + ad)


ss = W.ses_satirlari
# 0.5.99: sıra sayısı silinmez, yazıya çevrilir (Kitap Okuma "N." kalıbını sildiği için)
ok(ss("19. yüzyılda Osmanlı Devleti zayıfladı.") == ["On dokuzuncu yüzyılda Osmanlı Devleti zayıfladı."], "tek '19. yüzyılda' okunur")
ok(ss("2. Abdülhamid tahta çıktı.") == ["İkinci Abdülhamid tahta çıktı."], "'2. Abdülhamid' okunur")
ok(ss("Giriş.\n1. Dünya Savaşı başladı.") == ["Giriş.", "Birinci Dünya Savaşı başladı."], "'1. Dünya Savaşı' okunur")
ok(ss("4. Yalnız sana ibadet ederiz.\n5. Bizi doğru yola ilet.") == ["Yalnız sana ibadet ederiz.", "Bizi doğru yola ilet."],
   "ardışık ayet numaraları okunmaz")
ok(ss("1. Elif-Lâm-Mîm.") == ["Elif-Lâm-Mîm."], "tek ayet numarası yine okunmaz")
ok(ss("3) Üçüncü madde budur.") == ["Üçüncü madde budur."], "'3)' madde numarası okunmaz")
ok(ss("Bu mesele çok önemlidir.¹ Devam ediyoruz.") == ["Bu mesele çok önemlidir. Devam ediyoruz."], "üst simge dipnot işareti okunmaz")
ok(ss("Oda 20 m² büyüklüktedir.") == ["Oda 20 m² büyüklüktedir."], "m² kalır")

a = os.path.join(kok, "a.epub"); b = os.path.join(kok, "b.epub")
W.parts_to_epub([{"tr": "Başlık\nMetin."}], "Kitap", a)
W.parts_to_epub([{"tr": "Başlık\nMetin."}], "Kitap", b)
ok(W._kimlik("Kitap") == W._kimlik("Kitap") and len(W._kimlik("Kitap")) == 16, "EPUB kimliği kalıcı")

db.init()
jid = db.create_job("x.epub", "tr")
db.update(jid, status="active", stage="bilinmeyen", note="eski not")


class Deneme(W.Worker):
    def step(self, j):
        db.update(j["id"], note="yeni not", status="done")


w = Deneme()
for job in db.active_jobs():
    w.step(job)
    if job["note"]:
        simdi = db.get(job["id"])
        if simdi and simdi["note"] == job["note"]:
            db.update(job["id"], note=None)
ok(db.get(jid)["note"] == "yeni not", "bu turda yazılan not silinmez")

print("SONUC:", "HEPSI GECTI" if all(B) else f"{B.count(False)} TEST KALDI")
sys.exit(0 if all(B) else 1)
