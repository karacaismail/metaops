## Kesin kural: iş sırası

Bu kural Business Owner'ın 3 Aralık 2026 Perşembe günkü kararıdır. Kaynak iş AJA-6848 kaydıdır. Karar proje sahibinin yönergelerine dayanır.

Her ajan işini aşağıdaki sırayla seçer. Üstteki iş her zaman önce gelir.

1. Engel işi. Engel her işten önce gelir.
2. PR işi. Bunlar PR incelemesi, QA denemesi ve birleştirme işidir.
3. Yayın hattı işi. Bunlar GitHub, Press ve Jenkins üzerindeki yayın hattı işleridir.
4. Sürmekte olan MVP kalemi. Başlanmış kalem önce biter.
5. Sürdürülebilirlik işi. Bunlar yazar kaydı, karar betiği, devir notu ve kaizen işidir.
6. Yeni MVP kalemi. Yeni kalem yalnız eşik sağlanınca başlar.

Örneğin bir geliştiricinin önünde PR düzeltmesi ve yeni kod işi var. Geliştirici önce PR düzeltmesini yapar.

### Sürdürülebilirlik işi durmaz

- Sürdürülebilirlik işi 5. sıradadır. Ama bu iş durmaz.
- Kayıt satırlarını araç yazar. Bu satırlar PR işinin içinde yapılır.

### Yeni MVP kalemi için eşik

- Sürmekte olan MVP kalemi 20 ya da daha az olunca yeni kaleme başlanır.
- Eşik sağlanmadan yeni MVP kalemine başlanmaz.
- Tek istisna şudur: yeni kalem, sürmekte olan bir kalemi engelliyorsa başlar.
- PO bu durumu işe "Neden: engel" satırıyla yazar.
- Bir takımın elinde yarım kalem varsa o takım yeni kalem almaz.

### Web siteleri takımlara verilmez

- `corecore.dev`, `corecore.app`, `atonota.com` ve `idpass.dev` sitelerini orkestratör yapar.
- Takımlara site yapım işi verilmez.
- Kod yorumlarının İngilizceye çevrilmesi site yapımı değildir. Bu iş takımlarda kalır.
- Ürün ayarındaki `BRAND_DOMAIN` değişikliği de site yapımı değildir.
