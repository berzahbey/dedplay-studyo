"""0.5.103 (30 Kasım, yapay zekâ denetimi incelemesi): (1) yapay zekânın OCR karışmasıyla açıklanan kelime önerisi artık reddedilmez
(Avrupas'mda -> Avrupa'sında: 90 kitapta 779 öneri "çok farklı"/"ne sözlükte ne kitapta var" diye atılıyordu); bölünmüş kelime
parçası ("gö- i rünür" -> "görünür") ve düz harf değişikliği (ihticâcta -> ihticâfta) yine kabul edilmez. (2) Kitabın bütününde kayıp
Türkçe harf (Şâtibî: hiç "ı" yok) öteki kitapların yazımıyla geri gelir; satır başı l/İ ("lbni" -> "İbni", cümle içi "ldim" -> "idim").
  docker run --rm -v "$PWD":/k -w /k -e PYTHONPATH=/k:/app -e TR_KELIME=/app/app/data/tr_kelime.txt berzahbey/dedplay-studyo:latest python tests/test_0603.py"""
import collections, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from kutuphane import denetim as D  # noqa: E402
from kutuphane import harf_onarim as H  # noqa: E402

B = []


def ok(k, ad):
    B.append(bool(k))
    print(("GECTI " if k else "KALDI ") + ad)


# --- (1) OCR uzaklığı ve parça denetimi
for w, d in [("Avrupas’mda", "Avrupa’sında"), ("Theopbilus", "Theophilus"), ("tavnn", "tavrın"), ("Ailah'm", "Allah'ın"),
             ("çıkıyormuşçasma", "çıkıyormuşçasına"), ("kiyametle", "kıyametle")]:
    ok(D.ocr_uzaklik(w, d) <= D.OCR_YAKIN, f"OCR yakın: {w} -> {d} ({D.ocr_uzaklik(w, d):.2f})")
for w, d in [("ihticâcta", "ihticâfta"), ("kaışı", "kavşi"), ("şürlerin", "şuurlerin"), ("rünür", "görünür")]:
    ok(D.ocr_uzaklik(w, d) > D.OCR_YAKIN, f"OCR yakın değil: {w} -> {d} ({D.ocr_uzaklik(w, d):.2f})")
ok(D.kelime_parcasi("rünür", "görünür", "zorunlu gibi gö- i ", " ve özellikle"), "bölünmüş kelime parçası: gö- i rünür")
ok(D.kelime_parcasi("maza", "namaza", "temizlik şartı. Na--", " nisbetle"), "bölünmüş kelime parçası: Na--maza")
ok(not D.kelime_parcasi("Avrupas’mda", "Avrupa’sında", "Roma’nın Kıta ", " şart koştuğu"), "tam kelime parça sayılmaz")

# --- (2) harf onarımı
def kitap(ps):
    return {"bloklar": [{"id": f"b{i}", "metin": {"tr": p}} for i, p in enumerate(ps)]}


oteki = kitap(["Bu durum olmaktadır ve onların hakkında söylenir. Allah'ın şartları açıktır; İbni Sina ve İmam Gazali dedi."] * 5
              + ["Ben orada idim, iki kitap okudum. İki kişi geldi."] * 3)
bozuk = kitap(["Bu durum olmaktadir ve onlarin hakkinda söylenir. Allah'in sartlari açiktir; lbni Sina ve lmam Gazali dedi.",
               "Ben orada ldim. lki kişi geldi."] + ["Kelime kelime metin " * 40] * 1)
genel = H.kitap_sayimi(oteki)
genel.update(H.kitap_sayimi(bozuk))
# kayıp harf ölçüsü için yeterli metin: oran eşiği yalnız 2000+ harfte çalışır; burada kayıp kümesini doğrudan veriyoruz
O = H.Onarici(bozuk, genel)
O.kayip = {"ı", "ş"}
O.iskelet = collections.defaultdict(collections.Counter)
for w, n in O.oteki.items():
    if n > 0 and not w.startswith("^"):
        O.iskelet[H._katla(w, O.kayip)][w] += n
y = O.metin(bozuk["bloklar"][0]["metin"]["tr"])
ok(y == "Bu durum olmaktadır ve onların hakkında söylenir. Allah'ın şartları açıktır; İbni Sina ve İmam Gazali dedi.", f"harf onarımı: {y}")
ok(O.metin("Ben orada ldim. lki kişi geldi.") == "Ben orada idim. İki kişi geldi.", "cümle içi l -> i, cümle başı l -> İ")
ok("ı" in H.kayip_harfler("olmaktadir onlarin hakkinda kitabi okudu " * 800), "ı'sız metin: ı kayıp")
ok(not H.kayip_harfler("Bu kitabın dili Türkçedir, ışık ve şükür içindir. " * 100), "normal metinde kayıp harf yok")
ok(O.metin("{{n0005}} su") == "{{n0005}} su", "dipnot işareti ve iki harfli kelimeye dokunulmaz")
print(f"{sum(B)}/{len(B)}")
sys.exit(0 if all(B) else 1)
