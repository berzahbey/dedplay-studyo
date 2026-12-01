"""0.5.104: şehadet "lâ ilâhe" geçişinden sayılır (tek l, bitişik, illâ hû); tekil selâm, elhamdülilah, te'âlâ varyantları.
0.5.102: Osmanlıca çıktıda Latin harfli Arapça kalıpların (şehadet, tekbir, besmele, selâm …) doğru yazılıp yazılmadığı.
Türkçe satırdaki kalıp sayısı, Osmanlıca satırdaki doğru yazım sayısından fazlaysa fark kadar yanlış sayılır (salt okur)."""
import re
PATS={
 "tekbir":r"allah[-ü û'’]*u?\s*ekber",
 "sehadet":r"(?<![a-zçğıöşüâîû])l[aâ] ?[iıî]l[aâ]h[ea]?(?![a-zçğıöşüâîû])",
 "besmele":r"bism[iı]?[iıl]l[aâ]h",
 "salavat":r"sallall[aâ]h[uü]",
 "radiyallahu":r"rad[ıi]yall[aâ]h[uü]",
 "elhamdulillah":r"el[- ]?hamd[uüûıi]{0,2}[ '’-]?l[iu]ll?[aâ][ -]?h",
 "subhanallah":r"s[uü]bh[aâ]n(e)?ll[aâ]h",
 "insallah":r"\bin[şs]all[aâ]h",
 "masallah":r"\bm[aâ][şs]all[aâ]h",
 "esselamu":r"(es-?)?sel[aâ]m[uü]n? aleyk(?:[uüû]m|e)",
 "aleyhisselam":r"aleyhiss?el[aâ]m",
 "estagfirullah":r"esta[gğ]firull[aâ]h",
 "celle":r"celle celal",
 "teala":r"teb[aâ]reke ve t[ae]?['’]?[aâ]l[aâe]",
}
DOGRU={"tekbir":[r"الله ?اكبر"],"sehadet":[r"لا اله(?![ء-ي])"],
 "besmele":[r"بسم ?الله"],"salavat":[r"صلی ?الله"],"radiyallahu":[r"رضی ?الله"],"elhamdulillah":[r"الحمد ?لله"],
 "subhanallah":[r"سبحان ?الله"],"insallah":[r"ان ?شاء ?الله",r"انشاالله",r"انشاءالله"],"masallah":[r"ما ?شاء ?الله",r"ماشاالله"],
 "esselamu":[r"سلام ?علیك"],"aleyhisselam":[r"علیه ?السلام"],"estagfirullah":[r"استغفر ?الله"],"celle":[r"جل ?جلاله"],"teala":[r"تبارك ?و ?تعال"]}
def norm(s):
  return re.sub(r"[ً-ْٰ‌ٔ]","",s).replace("ي","ی").replace("ى","ی")
def yanlis(t,o):
  """(kalıp, tr'deki sayı, osm'de doğru sayısı) — yanlış olanlar"""
  on=norm(o); r=[]
  for k,p in PATS.items():
    m=len(re.findall(p,t.lower()))
    if m:
      d=sum(len(re.findall(q,on)) for q in DOGRU[k])
      if d<m: r.append((k,m-d))
  return r
