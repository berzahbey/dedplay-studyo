"""0.5.100: cümle içindeki ayet/madde numarası okunmaz; kısaltma, sayfa ve yıl aralıkları dokunulmaz."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app.worker import ic_numaralari_sil as S, ses_satirlari

B = []


def es(a, b):
    o = S(a)
    B.append(o == b)
    print(("GECTI " if o == b else "KALDI ") + f"{a!r} -> {o!r}")


es("yapmış olduklarınızı haber veririm. 16- (Lokman, öğütlerine devam etti)",
   "yapmış olduklarınızı haber veririm. (Lokman, öğütlerine devam etti)")
es("geldin, ey Musa? 58-Öyle ise, muhakkak", "geldin, ey Musa? Öyle ise, muhakkak")
es("“Rahman ve Rahîm olan Allah adıyla” 1-Elif. Lam. Ra.", "“Rahman ve Rahîm olan Allah adıyla” Elif. Lam. Ra.")
es("sığınırım.” 200-Hac ibadetlerinizi", "sığınırım.” Hac ibadetlerinizi")
es("ile oynama. 5- \"Cidar: Duvar\" Kelimesi", "ile oynama. \"Cidar: Duvar\" Kelimesi")
# dokunulmayanlar
for x in ("Norcialı Aziz Benedictus’a (y. 480-y. 560) ayrılmıştır.", "Buhârî, Libâs 63-64; Müslim",
          "1939-1945 yılları arasında", "bkz. s. 12-15. Sonra", "II. Justinus (?-578) ile halefi", "Hz. 3-4 gün kaldı",
          "Onlar 3-5 kişiydi."):
    es(x, x)
r = ses_satirlari("Birinci ayet burada bitti. 2-İkinci ayet de bitti. 3- Üçüncüsü.")
B.append(r and "2-" not in " ".join(r) and "3-" not in " ".join(r)); print(("GECTI " if B[-1] else "KALDI ") + f"ses_satirlari: {r}")
print("SONUC:", "HEPSI GECTI" if all(B) else f"{B.count(False)} TEST KALDI")
sys.exit(0 if all(B) else 1)
