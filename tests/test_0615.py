"""0.5.115 gerileme testi (6 Aralık 2026 çıktı denetimi, 291 kitap).
1) Seslendirmede paylaşım damgası ("Tasavvuf Kütüphanesi (100+ kitap pdf)"), e-kitap uyarısı, künye bloğu okunmaz; paragraf
   içindeki web adresi, e-posta, telefon, ISBN silinir. "tel tel", "24 saat", hadisteki "Tel: Muaviye" okunur.
2) Ana metin dışı bölüm: "ara" yalnız kısa bölüm (DİA maddesi iki BİBLİYOGRAFYA arasında okunur); içerikten tanınan bölüm
   kitabın %40'ından büyükse ana metindir (başlıksız Internet Archive kitabı "kaynakça" sayılıp hiç okunmuyordu).
3) Künye: paylaşım damgası eser adı olmaz. 4) PDF katmanı: kontrol karakterli harfler katmanı bozuk saydırır (OCR'a gider).
5) Kitap sağlığı: boş metin, bölümleri boş kitap, kodlaması bozuk metin "hata" olur; kısa ama gerçek metin durmaz.
Çalıştırma: docker run --rm -v "$PWD":/k -w /k -e PYTHONPATH=/k:/app berzahbey/dedplay-studyo:latest python tests/test_0615.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import ses_suzgec as SZ
from app import textsrc as TS
from app.worker import ses_satirlari
from kutuphane import kitap as K
from kutuphane import cikti as C
from kutuphane import kaynak as KY
from kutuphane import saglik

kalan = []


def dene(ad, kosul):
    print(("GECTI " if kosul else "KALDI ") + ad)
    if not kosul:
        kalan.append(ad)


def ses(metin):
    return "\n".join(ses_satirlari(metin))


# 1) Seslendirme
for t in ("Tasavvuf Kütüphanesi (100+ kitap pdf)", "Notice", "Created with hocr-to-epub (v.1.0.0)",
          "Görme Özürlüler İçin Hazırlanmıştır", "Ekran Okuyucu, Braille'n Speak Sayesinde Bu Kitapları Dinliyoruz",
          "Bu e-kitaplar orjinal kitapların yerini tutmayacağı için eğer kitabı beğenirseniz kitapçılardan almanızı öneririz. "
          "Yayıncı kurumların ve yazarların telif haklarının ihlal edilmemesi için indirilen dökümanların 24 saat içinde silinmesi gerekmektedir.",
          "Yayın Dağıtım San. ve Tic. Ltd. Şti. Ticarethane Sokak No: 41/3-4 Sultanahmet — İSTANBUL Tel. 0212 513 67 69 "
          "Faks: 0212 511 5144 www.kitsan.com"):
    dene(f"okunmaz: {t[:45]}", t[:20] not in ses("Ana metin burada başlar ve sürer.\n" + t))
for t in ("Mestler üzerine meshin müddetini 24 saatten üç güne çıkarmaktır.",
          "O an döküldüm yaprak yaprak, söküldüm tel tel ve aradığımı buldum.",
          "Bize Ebu Ubeyde anlattı dedi, Tel: Muaviye b. Hişam'dan nakledildiğine göre böyledir.",
          "Kitabın telif hakları hakkında yazar uzun bir açıklama yapar ve bunu okuyucuya anlatır."):
    dene(f"okunur: {t[:45]}", t[:30] in ses(t))
s = ses("Hakikat kitabevi yayınladı, Arapçasını da www.hakikatkitabevi.com adresinden indirebilirsiniz. Büyük âlim böyle der.")
dene("paragraf içindeki web adresi silinir, cümle kalır", "www" not in s and "hakikatkitabevi" not in s and "Büyük âlim" in s)
s = SZ.iletisim_sil("İletişim: İstanbul GSM: 0532 -377 1145 Tel.: 0212 - 51281 21 pbx Faks: 0212 - 512 5021 "
                    "Eposta: dharma&dharma.com. ISBN 975-371-030-5 sonra metin sürer")
dene("telefon, faks, e-posta, ISBN silinir", not any(x in s for x in ("0532", "0212", "dharma", "975")) and "sonra metin sürer" in s)
dene("adres olmayan satır aynen kalır", SZ.iletisim_sil("Bu cümlede adres yok.") == "Bu cümlede adres yok.")


# 2) Ana metin dışı bölümler
def kitap(bolumler):
    kit = K.yeni({"baslik": {"tr": "Deneme"}, "yazar": {"tr": "Yazar"}, "asil_dil": "tr", "kaynak": {"tur": "dosya"}})
    for bas, ps in bolumler:
        if bas:
            K.blok_ekle(kit, "baslik", {"tr": bas}, seviye=1)
        for p in ps:
            K.blok_ekle(kit, "p", {"tr": p})
    return kit


def ses_kitap(kit):
    return "\n".join(p["tr"] for p in C.studyo_parcalari(kit) if p["name"].startswith("Parca_"))


MADDE = ["Bu madde ansiklopedinin bir maddesidir; konuyu uzun uzun anlatır ve okuyucuya bilgi verir, " * 12] * 3
BIB = ["Yazar, Eser, İstanbul 1990, s. 12."] * 6
kit = kitap([("CİM", MADDE), ("BİBLİYOGRAFYA", BIB), ("CİMMÂ", [m.replace("Bu madde", "İkinci madde") for m in MADDE]),
             ("BİBLİYOGRAFYA", BIB), ("CİMRİLİK", MADDE)])
s = ses_kitap(kit)
dene("DİA: iki bibliyografya arasındaki madde okunur", "İkinci madde" in s)
dene("DİA: bibliyografya okunmaz", "Eser, İstanbul 1990" not in s)
kit = kitap([("BİRİNCİ MES'ELE", MADDE), ("DİPNOTLAR", ["(1) Bak: Sübkî, IV, 102."] * 6),
             ("SONUÇ", ["Kısa ara not."]), ("BİBLİYOGRAFYA", BIB)])
dene("sonnotlar arasındaki kısa bölüm yine okunmaz", "Kısa ara not" not in ses_kitap(kit))
SAYFA = [f"Sayfa {i}: Niyazi-i Mısri 1694 yılında vefat etti; İstanbul ve Bursa'da bulundu, eserleri Kahire baskısıyla bilinir. "
         + "Hayatı ve görüşleri bu bölümde uzun uzun anlatılmaktadır ve okuyucu bunları dinlemelidir. " * 15 for i in range(40)]
kit = kitap([(None, SAYFA)])
dene("başlıksız kitap (sayfa sayfa paragraf, yıl + şehir) ana metindir", "Sayfa 5:" in ses_kitap(kit))
kit = kitap([("GİRİŞ", ["Ana metin paragrafıdır ve dinlenmelidir."] * 7), ("EK", [f"Yazar {i}, Eser {i}, Paris 19{50 + i}." for i in range(11)])])
dene("küçük kitapta içerikten tanınan kaynakça yine okunmaz", "Paris 1951" not in ses_kitap(kit))

# 3) Künye
dene("paylaşım damgası eser adı sayılmaz", not KY._anlamli("Tasavvuf Kütüphanesi (100+ kitap pdf)"))
dene("gerçek eser adı geçerli", bool(KY._anlamli("Modern Tasavvuf")))

# 4) PDF katmanı
bozuk = "Bu kitap \x01bn Arabî'ye göre Tasavvuf anlayı\x02ı ile bir oldu\x04unu ve kaydetmektedir. " * 60
dene("kontrol karakterli katman bozuk sayılır (OCR'a gider)", TS.katman_bozuk_mu(bozuk))
dene("aynı metin doğru harflerle bozuk sayılmaz",
     not TS.katman_bozuk_mu(bozuk.replace("\x01", "İ").replace("\x02", "ş").replace("\x04", "ğ")))

# 5) Kitap sağlığı
dene("boş metin hata", saglik.sorun(kitap([("Aristoteles", ["YAZKO-FELSEFE dergilerinden toplanmıştır."])])) is not None)
bos = kitap([(None, ["Sitemiz üzerinden yüklenen e-kitaplar görme özürlü kardeşlerimiz için hazırlanmıştır. Braille ile."]),
             (None, ["İçindekiler"])] + [(f"Bölüm {i}", []) for i in range(18)])
dene("bölümleri boş kitap hata", saglik.sorun(bos) is not None)
dene("kodlaması bozuk metin hata", saglik.sorun(kitap([("GİRİŞ", [bozuk[:400]] * 30)])) is not None)
vasiyet = kitap([(None, ["Tasavvuf Kütüphanesi (100+ kitap pdf)", "Notice",
                         "This book was produced in EPUB format by the Internet Archive.",
                         "Oğlu Abdurrezzâk'a şöyle vasiyet eyledi: Ey oğlum! Allah bize ve sana tevfik versin. " * 12])])
dene("kısa ama gerçek kitap (Vasiyet) durmaz", saglik.sorun(vasiyet) is None)
dene("normal kitap durmaz", saglik.sorun(kitap([("GİRİŞ", MADDE), ("BİRİNCİ BÖLÜM", MADDE)])) is None)

print("SONUC: HEPSI GECTI" if not kalan else f"SONUC: {len(kalan)} KALDI: " + "; ".join(kalan))
