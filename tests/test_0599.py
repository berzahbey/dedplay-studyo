"""0.5.99 (çıktı denetimi, 90 kitap): seslendirmede sıra sayıları yazıyla (Kitap Okuma "N." kalıbını siliyor, Roma rakamını harf harf
okuyordu), h./m. yıl, "yy.", satır başı "3- " madde numarası, OCR'lı "[lO]" dipnot işareti, tarama notu ve gövdeye karışmış kaynak
satırı ("Darakutnî, IV, 227.") okunmaz.
  docker run --rm -v "$PWD":/k -w /k -e PYTHONPATH=/app:/k berzahbey/dedplay-studyo:latest python tests/test_0599.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app.ses_sayi import sesli_sayilar as S, sira  # noqa: E402
from app.worker import ses_satirlari  # noqa: E402

B = []


def ok(k, ad):
    B.append(bool(k))
    print(("GECTI " if k else "KALDI ") + ad)


ok([sira(n) for n in (1, 10, 19, 100, 200, 1000, 1453)] ==
   ["birinci", "onuncu", "on dokuzuncu", "yüzüncü", "iki yüzüncü", "bininci", "bin dört yüz elli üçüncü"], "sıra sayısı yazımı")
ok(S("Bu bakımdan III. Selim devri önemlidir.") == "Bu bakımdan üçüncü Selim devri önemlidir.", "III. Selim")
ok(S("XIX. yüzyılda yaşadı.") == "On dokuzuncu yüzyılda yaşadı.", "XIX. yüzyıl (satır başında büyük harf)")
ok(S("Bizans mücadelelerinin IV./X. asırdaki kahramanı") == "Bizans mücadelelerinin dördüncü / onuncu asırdaki kahramanı", "IV./X. asır")
ok(S("IV. FAS İDRİS KELİMESİ") == "Dördüncü FAS İDRİS KELİMESİ", "başlıkta Roma rakamı")
ok(S("III — MİLLİ MÜDAFAA") == "Üçüncü MİLLİ MÜDAFAA", "satır başı 'III —'")
ok(S("BÖLÜM IV İBNU'L-ARABİ") == "BÖLÜM dört İBNU'L-ARABİ", "BÖLÜM IV")
ok(S("Devrim'in 200. yıldönümü") == "Devrim'in iki yüzüncü yıldönümü", "200. yıldönümü")
ok(S("Bu 3. ve 4. maddeler") == "Bu üçüncü ve dördüncü maddeler", "3. ve 4. maddeler")
ok(S("13. yy. sonlarında") == "On üçüncü yüzyıl sonlarında", "yy. -> yüzyıl")
ok(S("bu durum h. 300 veya m. 900 yıllarında") == "bu durum hicrî 300 veya milâdî 900 yıllarında", "h./m. yıl")
ok(S("Yazar C. Snouck ve V. Hugo geldi.") == "Yazar C. Snouck ve V. Hugo geldi.", "ad baş harfleri Roma rakamı sanılmaz")
ok(S("Sayısı 45. Bu çok.") == "Sayısı 45. Bu çok.", "cümle sonundaki sayı sıra sayısı sanılmaz")
ok(S("B. 3961. Abbas – uğruluk.") == "B. 3961. Abbas – uğruluk.", "beyit numarası 'B. 3961.' sıra sayısı sanılmaz")
ok(S("s. 45. sayfada") == "s. 45. sayfada", "sayfa 's. 45.' sıra sayısı sanılmaz")
ok(S("VIII ila IX. yüzyıl") == "sekizinci ila dokuzuncu yüzyıl" and S("VI-VII. yüzyıllar") == "altıncı-yedinci yüzyıllar", "Roma rakamı aralığı")
ok(S("Ebû Dâvûd, Lukata h. 10; Hudud 13") == "Ebû Dâvûd, Lukata h. 10; Hudud 13", "iki haneli 'h. 10' hadis numarası hicrî sanılmaz")
ok(S("Hillai (h.76) daha önce") == "Hillai (hicrî 76) daha önce" and S("H. 33 (m. 654) yılında") == "hicrî 33 (milâdî 654) yılında",
   "iki haneli hicrî yıl parantezde ya da yıl ile")
ok(ses_satirlari("Giriş metni burada.\n23- Büyünün Zararı: 27\n24- Safların Düzgünlüğü: 25\n25- Güvenlik Bölgesi: 63\nSonra metin.")
   == ["Giriş metni burada.", "Sonra metin."], "madde numaralı içindekiler ('23- Başlık: 27') okunmaz")
ok(S("M.ESED") == "M.ESED" and S("L. öl") == "L. öl", "tek harf M/L/C/D ad baş harfi sayılır")
ok(S("IV.CİLD") == "Dördüncü CİLD", "bitişik 'IV.CİLD' boşlukla")
ok(S("IV.3.2 Varlık") == "IV.3.2 Varlık" and S("1 0. BÖLÜM") == "1 0. BÖLÜM", "bölüm numarası 'IV.3.2' ve bölünmüş '1 0.' dokunulmaz")
ok(S("İstanbul. 1975. HENRY SÉROUYA") == "İstanbul. 1975. HENRY SÉROUYA" and S("s.- 528. a.g.e.") == "s.- 528. a.g.e.",
   "kaynakçadaki yıl ve sayfa sıra sayısı sanılmaz")
s = ses_satirlari("Giriş.\n3- Temiz bir yerde durmak.\n1-Sıfat Probleminin Ortaya Çıkışı\n3-5 kişi geldi.\n"
                  "Bu caiz degildir[lO] ve dan[ll] budur.\nThe Internet Archive was founded in 1996.\n"
                  "Suyûtî, ed-Dürru'l-Mensur, III, 60.\nDarakutnî, III, 77, IV, 227-228.\n1. Dünya Savaşı başladı.")
ok(s == ["Giriş.", "Temiz bir yerde durmak.", "Sıfat Probleminin Ortaya Çıkışı", "3-5 kişi geldi.", "Bu caiz degildir ve dan budur.",
         "Birinci Dünya Savaşı başladı."], f"ses satırları: {s}")
print("SONUC:", "HEPSI GECTI" if all(B) else f"{B.count(False)} TEST KALDI")
sys.exit(0 if all(B) else 1)
