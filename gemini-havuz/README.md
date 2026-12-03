# Gemini hesap havuzu

Team SAFe RM, birleşen değişikliği canlı kurulum kuralına göre kurar.
`claude-havuz` ve `gemini-havuz` klasörlerini yan yana tutar.
Paperclip, Gemini ajanının komutu olarak `gemini-havuz/agy` dosyasını kullanır.

- `CLAUDE_HAVUZ_DIR` iki komutun ortak durum klasörünü belirler.
- `GEMINI_GERCEK_BIN` gerçek `agy` dosyasının yolunu belirler.
- `GEMINI_HAVUZ_G01_HOME` birinci hesabın ev klasörünü belirler.
  Ayar boşsa kullanıcının ev klasörü kullanılır.
- `GEMINI_HAVUZ_G02_HOME` ikinci hesabın ev klasörünü belirler.
  Klasör hazır değilse havuz hesabı atlar.
- `GEMINI_HAVUZ_HESAPLAR` eşit kullanımda seçim sırasını belirler.
  Varsayılan sıra `g02 g01` olur. Yalnız ilk hesap için `g01` kullanın.
- `CLAUDE_HAVUZ_GEMINI=1`, Claude havuzundaki Gemini yolunu açar.
  `sinirlar.json` dosyası yönlendirmeye açık rolleri belirler.

Havuz, sonuç veya araç olayı yaymadan kota hatası alırsa diğer hesabı dener.
İki hesap da kapalıysa Claude havuzu açık bir Claude hesabı arar.
ACP sarmalayıcısı oturum açılırken ortak doluluk işaretlerini okur.
Başlamış bir ACP oturumu aynı hesapta kalır.

`gecis.log` seçilen hesabın kısa adını taşır.
İki hesabın gerçek oturum ayrımını orkestratör doğrular.

Havuz varsa `gemini-<hesap>.olcum` dosyasındaki son kota ölçümünü okur.
Dosya kalan payı `haftalik_kalan` ve `bes_saat_kalan` alanlarında tutar.
`yenilenme` alanı kotanın açılacağı Unix zamanını saniye olarak taşır.
Bu komutlar ölçüm için ek ağ isteği göndermez.
