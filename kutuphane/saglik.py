"""0.5.115 (6 Aralık 2026 çıktı denetimi): kaynaktan okunan metin kullanılabilir mi.

Bozuk okunan kitaplar "hazır" olup Osmanlıcaya ve seslendirmeye gidiyordu:
  - Aristoteles: 12 kelime (kaynağın yalnız bir notu); seslendirildi.
  - Aşkın Gözyaşları #1: 18 bölüm başlığı okundu, altlarında hiç metin yoktu; seslendirme ffmpeg hatasıyla durdu.
  - İzutsu: yazı tipi kodlaması bozuk, ş/ğ/İ kontrol karakteri (17.212 yer); Türkçesi, Osmanlıcası, sesi bozuk çıktı.
Böyle kitap "hata" olur (sebebiyle), denetime, Osmanlıcaya ve seslendirmeye gitmez. kitap.json yazılmış kalır (bakılabilsin).
Kısa ama gerçek kitap (Geylani'nin Vasiyet'i, ~250 kelime) durmaz.
"""
import re

from . import kitap as K

EN_AZ_KELIME = 100            # paylaşım notları ve uyarılar çıktıktan sonra
BOS_BOLUM_ORANI = 0.7         # başlıkların bu kadarının altı boşsa (en az 5 başlık) ve metin kısaysa bölümler okunamamıştır
BOS_BOLUM_KELIME = 3000
KONTROL_ORANI = 0.002         # harflerin binde 2'si kontrol karakteriyse yazı tipi kodlaması bozuktur

_KONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _not_mu(t):
    from app import ses_suzgec as SZ
    return SZ.paylasim_notu_mu(t) or bool(re.search(r"Internet Archive|optical character recognition|archive\.org", t, re.I))


def sorun(kit, dil="tr"):
    """Kitabın metni kullanılamıyorsa sebebi (Türkçe cümle), kullanılabilirse None."""
    bloklar = K.gorunur(kit)["bloklar"]
    metin = [(b["tur"], (b["metin"].get(dil) or "").strip()) for b in bloklar]
    hepsi = "\n".join(t for _, t in metin)
    harf = sum(1 for c in hepsi if c.isalpha())
    kontrol = len(_KONTROL.findall(hepsi))
    if kontrol >= 20 and kontrol > KONTROL_ORANI * max(harf, 1):
        return (f"Metinde {kontrol} bozuk harf var (yazı tipi kodlaması: ş, ğ, İ gibi harfler okunamadı). "
                "Kitabın başka bir kaynağını (EPUB ya da başka bir PDF) ekleyin.")
    govde = sum(len(t.split()) for tur, t in metin if tur != "baslik" and t and not _not_mu(t))
    if govde < EN_AZ_KELIME:
        return f"Kaynaktan neredeyse hiç metin çıkmadı ({govde} kelime). Kaynak dosya eksik ya da yalnız resimden oluşuyor olabilir."
    basliklar = bos = 0
    for i, (tur, t) in enumerate(metin):
        if tur != "baslik":
            continue
        basliklar += 1
        sonraki = next((u for u, x in metin[i + 1:] if x), None)
        if sonraki in (None, "baslik"):
            bos += 1
    if basliklar >= 5 and bos >= BOS_BOLUM_ORANI * basliklar and govde < BOS_BOLUM_KELIME:
        return (f"Bölümlerin çoğu boş okundu ({basliklar} başlığın {bos} tanesinin altında metin yok, toplam {govde} kelime). "
                "Kaynak dosya eksik ya da okunamayan biçimde olabilir.")
    return None
