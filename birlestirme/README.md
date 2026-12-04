# Birleştirme kuralları ve karar betiği

Bu klasör commit, PR, birleştirme, CI ve CD kurallarını tutar. Kullanıcı kuralları 29 Kasım 2026 Pazar günü onayladı.

## Dosyalar

- `kurallar.json` dosyası kuralların asıl kaynağıdır. Betik ayarlarını bu dosyadan okur.
- `kurallar.md` dosyası aynı kuralların okunur biçimidir.
- `pr_karar.py` dosyası karar betiğidir.
- `tests/test_pr_karar.py` dosyası betiğin testlerini içerir.
- `tests/test_kimlik_denetimi.py` dosyası kimlik denetiminin testlerini içerir.
- `tests/ornekler/` klasöründe bilinen iyi ve bilinen kötü commit örnekleri vardır.
- `qa_kabul.py` dosyası QA kabulünü commit'e yazan araçtır.
- `tests/test_qa_kabul.py` dosyası aracın testlerini içerir.
- `secops_onay.py` dosyası SecOps onayını commit'e yazan araçtır.
- `tests/test_secops_onay.py` dosyası bu aracın testlerini içerir.

## Betik ne yapar?

Betik her açık PR için tek bir karar verir. Betik yapılacak işi ve işi yapacak rolü yazar. Betik hiçbir durumda "kullanıcıya sor" demez.

Betik yalnız okur. Betik hiçbir PR'ı değiştirmez ve birleştirmez.

## Kullanım

Bir deponun bütün açık PR'ları için:

```bash
python3 -I birlestirme/pr_karar.py atonota/corecore
```

Tek bir PR için:

```bash
python3 -I birlestirme/pr_karar.py atonota/corecore --pr 49
```

Betik `gh` aracını kullanır. `gh` aracında oturum açık olmalıdır.

## Kimlik ve mesaj denetimi

Bu denetim K-07 ve K-08 kurallarını GitHub'da sınar. K-07 yasak satırlı commit mesajını bulur. K-08 yanlış yazarı ve yanlış committer'ı bulur.

Ortak iş akışı `.github/workflows/kimlik-denetimi.yml` dosyasıdır. Başka bir depo bu iş akışını `workflow_call` ile çağırır. Çağıran depo metaops commit kodunu iki yere aynı yazar:

```yaml
jobs:
  kimlik-denetimi:
    permissions:
      contents: read
      pull-requests: read
    uses: karacaismail/metaops/.github/workflows/kimlik-denetimi.yml@<tam-commit-kodu>
    with:
      metaops-ref: <aynı-tam-commit-kodu>
```

İş akışı kuralı kendisi yazmaz. İş akışı `pr_karar.py denetim` komutunu çalıştırır. Karar betiği de aynı kodu kullanır.

Kipi `kurallar.json` dosyasındaki `commit_audit_mode` ayarı belirler:

- Kip "rapor" iken denetim ihlali yazar. PR durmaz. Başlangıç değeri budur.
- Kip "durdur" iken denetim ihlalde kırmızı olur.

Denetimi yerelde de çalıştırabilirsiniz:

```bash
gh api repos/<sahip/depo>/pulls/<numara>/commits --paginate > commits.json
python3 -I birlestirme/pr_karar.py denetim --commits commits.json
```

## ProPR erişimi

`kurallar.json` dosyasındaki `propr_merge_access` ayarı bugün `pending` değerindedir. Bu değerde betik birleştirme için `gh` komutunu yazar. ProPR'ın birleştirme erişimi bağlanınca ayar `ready` olur. O zaman betik ProPR yolunu yazar.

## QA kabulü: `qa_kabul.py`

QA kabulü bugüne kadar yalnız `auto-merge` etiketiyle görünürdü. Etiket PR'da kalır. Yeni commit gelince de kalır. Bu yüzden QA kabulü ayrıca commit'e yazılır.

Araç `qa/acceptance` adlı commit durumunu yazar. Commit durumu tek bir commit koduna bağlıdır. PR'a yeni commit gelirse yeni commit'te bu durum yoktur. Böylece eski kabul yeni commit'e geçmez.

### QA kabul ettiyse

QA denediği commit kodunu ve kanıt bağlantısını verir.

```bash
python3 -I birlestirme/qa_kabul.py atonota/corecore --pr 49 --commit <commit-kodu> --sonuc kabul --kanit <https-bağlantısı>
```

Araç `qa/acceptance` durumunu `success` yazar. Kanıt bağlantısı durumun `target_url` alanına yazılır. Kanıt bağlantısı örneğin QA'nın Paperclip yorumu ya da PR yorumu olabilir.

### QA reddettiyse

```bash
python3 -I birlestirme/qa_kabul.py atonota/corecore --pr 49 --commit <commit-kodu> --sonuc ret --kanit <https-bağlantısı>
```

Araç durumu `failure` yazar.

### Araç ne zaman durum yazmaz?

- Kanıt bağlantısı yoksa araç durum yazmaz. Bağlantı `https://` ile başlamalıdır.
- PR'ın son commit'i QA'nın denediği commit değilse araç durum yazmaz. Araç "PR'a yeni commit geldi" der. Bu durumda QA yeni commit'i yeniden dener.
- Sonuç `kabul` ya da `ret` değilse araç durum yazmaz.

Araç durum yazmazsa çıkış kodu 2 olur ve hata nedeni yazılır.

### Durumu okumak: `--denetle`

```bash
python3 -I birlestirme/qa_kabul.py atonota/corecore --pr 49 --denetle
```

Bu kip PR'ın son commit'ini bulur. Sonra o commit'teki `qa/acceptance` durumunu yazar. Durum yoksa `qa/acceptance: yok` yazar. Belirli bir commit için `--pr` yerine `--commit <commit-kodu>` verin. `--json` makine için JSON çıktı verir.

Durum `success` ise çıkış kodu 0 olur. Durum yoksa ya da `failure` ise çıkış kodu 1 olur.

### QA talimatına eklenecek satır

"Kabul ettiğiniz PR'da `qa_kabul.py` ile `qa/acceptance` durumunu yazın. Sonra `auto-merge` etiketini koyun."

## SecOps onayı: `secops_onay.py`

SecOps onayı eskiden yalnız `secops-onay` etiketiyle görünürdü. Etiket PR'da kalır. Yeni commit gelince de kalır. Bu yüzden SecOps onayı ayrıca commit'e yazılır.

Araç `secops/approval` adlı commit durumunu yazar. Commit durumu tek bir commit koduna bağlıdır. PR'a yeni commit gelirse yeni commit'te bu durum yoktur. Böylece eski onay yeni commit'e geçmez.

Aracı yalnız SecOps kullanır.

### SecOps onayladıysa

```bash
python3 -I birlestirme/secops_onay.py atonota/corecore --pr 49 --commit <40-haneli-commit-kodu> --sonuc onay --kanit <https-bağlantısı>
```

Araç iki iş yapar:

1. Araç PR'ın son commit'ine `secops/approval` durumunu `success` olarak yazar.
2. Araç PR'a `secops-onay` etiketini koyar.

Araç durumun açıklamasına PR numarasını ve hedef dalı yazar. Örneğin `SecOps onayı: PR #49, hedef main` yazar.

### SecOps reddettiyse

```bash
python3 -I birlestirme/secops_onay.py atonota/corecore --pr 49 --commit <40-haneli-commit-kodu> --sonuc ret --kanit <https-bağlantısı>
```

Araç iki iş yapar:

1. Araç PR'ın son commit'ine `secops/approval` durumunu `failure` olarak yazar.
2. Araç PR'da `secops-onay` etiketi varsa etiketi kaldırır.

Araç etiketi kaldıramazsa çıkış kodu 2 olur. Ret durumu yine yazılmış olur. Bu durumda SecOps etiketi elle kaldırır.

### Araç ne zaman hiçbir şey yazmaz?

- Commit kodu tam 40 hane değilse araç yazmaz. Araç kısa kodu kabul etmez.
- Kanıt bağlantısı yoksa araç yazmaz. Bağlantı `https://` ile başlamalıdır.
- Verilen commit PR'ın son commit'i değilse araç yazmaz. Araç "PR'a yeni commit geldi" der. Bu durumda SecOps yeni commit'i yeniden inceler.
- PR açık değilse araç yazmaz.
- Sonuç `onay` ya da `ret` değilse araç yazmaz.

Araç yazmazsa çıkış kodu 2 olur ve hata nedeni yazılır.

### Durumu okumak: `--denetle`

```bash
python3 -I birlestirme/secops_onay.py atonota/corecore --pr 49 --denetle
```

Bu kip PR'ın son commit'ini bulur. Sonra o commit'teki `secops/approval` durumunu yazar. Bu kip hiçbir şey değiştirmez. `--json` makine için JSON çıktı verir.

Onay bu PR için geçerliyse çıkış kodu 0 olur. Onay geçerli değilse çıkış kodu 1 olur. Onay şu durumlarda geçerli değildir:

- Durum yoktur ya da `success` değildir.
- Açıklamadaki PR numarası ya da hedef dal bu PR'a uymaz.
- GitHub'ın yanıtı eksiktir.

### Karar betiği onayı nasıl okur?

Karar betiği K-09 kuralında da aynı iki işareti arar. PR riskli bir yolu değiştiriyorsa etiket tek başına yetmez. Son commit'te `secops/approval` durumu başarılı değilse karar K-09 olur. Bu durumda SecOps son commit'i inceler ve onayı araçla yazar.

Karar betiği K-16 düzeltmeli geri almada iki işareti birlikte arar. Birinci işaret `secops-onay` etiketidir. İkinci işaret son commit'teki `secops/approval` durumudur. Betik commit tarihine ve etiket zamanına bakmaz. Betik durumu okuyamazsa onayı yok sayar. Betik sonra ileri düzeltme koşullarına bakar. İleri düzeltme de geçmezse betik işi SecOps'a verir.

## Birleştirme kuyruğu gelince

Birleştirme kuyruğu (merge queue) PR'ı geçici bir dalda dener. Geçici dalın commit'i PR'ın son commit'inden farklıdır. Bu yüzden `qa/acceptance` durumu geçici commit'te yoktur.

`qa/acceptance` zorunlu denetim olursa kuyruk bu durumu bekler. Durum geçici commit'e yazılmazsa kuyruk kilitlenir. Bu yüzden kuyruğun CI işi durumu geçici commit'e de yazar.

Kuyruğun CI işi `merge_group` olayında koşar. İş için gereken adım şöyledir:

1. Geçici dalın adından PR numarasını bulun. Dal adı `gh-readonly-queue/main/pr-<numara>-<commit>` biçimindedir.
2. PR'ın son commit'indeki durumu okuyun:
   `python3 -I birlestirme/qa_kabul.py <sahip>/<depo> --pr <numara> --denetle --json`
3. Durum `success` ise durumu geçici commit'e de yazın. Kanıt bağlantısı aynı kalır. Geçici commit `github.sha` değeridir:
   `gh api -X POST repos/<sahip>/<depo>/statuses/${{ github.sha }} -f state=success -f context=qa/acceptance -f target_url=<kanıt>`
4. Durum `success` değilse adım başarısız olur. Kuyruk bu PR'ı birleştirmez.

Bu iş için iş akışına `statuses: write` izni gerekir. İş akışı `.github` klasöründedir. Bu yüzden değişikliği önce SecOps inceler. Adım kuyruk işiyle birlikte eklenir.

## Testler

```bash
python3 -I -m unittest discover -s birlestirme/tests
```

## 1.1.0 kabul kaydı

RTE, sürümü devreye almadan önce açık PR'ların yazar kayıtlarını hazırlar.
PR, bir dalı ana dala alma isteğidir.
Betik varsayılan olarak `~/.config/claude-denetim/birlestirme/pr-kayitlari.json` dosyasını okur.
RTE başka bir yol için `BIRLESTIRME_PR_KAYITLARI` değişkenini ayarlar.
Başka bir yol verilirse bu yol kökten başlamalıdır.
RTE dosyayı çalışma dalının dışında tutar.
RTE dosyayı PR yazarının değiştiremeyeceği bir yerde tutar.
Kayıt dosyası şu biçimi kullanır:

```json
{
  "sahip/depo#123": {
    "issue_id": "Paperclip iş kimliği",
    "author_agent_id": "Yazar ajanın kimliği",
    "head": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  },
  "ci_inputs": {
    "sahip/depo": ["scripts/ci/**", "checks/runner.py"]
  },
  "check_aliases": {
    "sahip/depo": {"Build and test": "build-and-test"}
  }
}
```

Betik Paperclip bağlantısını çalışma ortamından alır.
Gerekli değişkenler `PAPERCLIP_API_URL`, `PAPERCLIP_API_KEY` ve `PAPERCLIP_COMPANY_ID` olur.
Betik yazar kaydı eksikse K-18 kararı verir.
Team SAFe RTE kaydı inceler.

Kayıttaki `head` alanı PR'ın son commit'i olmalıdır.
Tek istisna dal güncellemesidir.
Sonraki commit'ler yalnız hedef dalı PR dalına alıyorsa kayıt geçerli kalır.
Örneğin yazar `git merge origin/main` çalıştırır ve çakışma çıkmaz.
Betik bu durumu dört koşulla doğrular:

- Kayıttaki `head`, PR'ın son commit'inin atasıdır.
- Aradaki her commit'in mesajı K-11 kuralındaki dal güncellemesi kalıbına uyar.
- Alınan commit hedef dalın üzerindedir.
- Birleşme, dalın kendi işini dosya dosya aynı bırakır. Hedef dal bu dosyalara dokunmamıştır.

Bir koşul tutmazsa karar K-18 kalır.
Örneğin çakışma çözümü kod değiştirir ve kaydı düşürür.
Betik GitHub'ı okuyamazsa da karar K-18 kalır.
Bu durumda yazar yeni `PR-YAZAR` satırı yazmaz. RTE kaydı yeniden üretmez.
`pr_kayit_uret.py` eski `head` değerli kaydı dosyada tutar.
Committer takımından bir yazarın kabulü yine son commit için aranır.
Bu kayıt geçişte açık geri alma PR'ları için de gerekir.

### Yazar kaydını üretin

RTE, Paperclip için salt okunur bir erişim kullanır.
Betik bu erişimi `PAPERCLIP_READ_ONLY_API_KEY` değişkeninden alır.
Salt okunur erişim yoksa RTE en dar yetkiyi belirler.

RTE, var olan kayıt dosyasını betiğe verir.
İlk kullanımda RTE dosyayı `{}` ile başlatabilir.
RTE, her çalıştırmada kapsamdaki bütün depoları verir.
Betik yazar kayıtlarını baştan üretir.
Betik `ci_inputs` ve `check_aliases` bölümlerini korur.

```bash
python3 -I birlestirme/pr_kayit_uret.py sahip/depo
```

Betik iş numarasını PR açıklamasından veya dal adından okur.
Betik geçerli yazar yorumunu işin şu anki atanmış ajanından kabul eder.
Yazar işi devrettiyse betik iş geçmişindeki atamalara bakar.
Betik, yazarın yorum anında veya daha önce işe atandığını doğrular.
Betik yalnız aynı şirkete ait iş açma ve güncelleme olaylarını sayar.
Betik gerekli iş geçmişini okuyamazsa PR için yazar kaydı üretmez.
Betik aynı PR için doğrulanan iki ayrı yazar iddiasını kayda almaz.
RTE, yeni commit veya yazar kanıtı geldiğinde kaydı yeniden üretir.
Betik bağlantı hatasında mevcut dosyayı korur.
RTE bu hatayı giderip kaydı yeniden üretir.

### Kayıt satırını araç yazar

Bu bölüm AJA-6317 işiyle eklendi.
Ajan kayıt satırı için yeni iş açmaz.
Araç satırı PR'dan üretir ve yazar.

```bash
python3 -I birlestirme/pr_kayit_uret.py sahip/depo --pr 123 --satir PR-YAZAR
python3 -I birlestirme/pr_kayit_uret.py sahip/depo --pr 123 --satir PR-KABUL
python3 -I birlestirme/pr_kayit_uret.py sahip/depo --pr 123 --satir K-18
```

1. Yazar ajan `PR-YAZAR` satırını kendi çalışmasında yazdırır.
2. Araç PR'ın son commit kodunu GitHub'dan okur.
3. Araç iş numarasını PR açıklamasından veya dal adından okur.
4. Araç, çalışan ajanı Paperclip'in `agents/me` yanıtından bulur.
5. Ajan bağlı tek bir işe atanmış olmalıdır. Ajan o işte çalışmış da olmalıdır.
6. Araç satırı o işe tek başına duran bir yorum olarak yazar.

Commit yazarı her zaman `karacaismail` olur.
Bu yüzden araç yazarı Git kimliğinden bulmaz.
Araç yazarı işin atama ve çalışma kaydından bulur.

Diğer takımın Committer'ı `PR-KABUL` satırını yazdırır.
Araç önce doğrulanmış yazar satırını arar.
Yazar satırı yoksa araç kabul satırını yazmaz.
Araç şu durumlarda da kabul satırını yazmaz:

- Çalışan ajan yazarın kendisidir.
- Çalışan ajan Committer değildir.
- Yazar Committer'dır ve çalışan ajan aynı takımdadır.

Kabul satırı yazan ajan aynı PR için yazar satırı yazdıramaz.

`K-18` seçeneği yazar kaydını kayıt dosyasına ekler.
Araç yalnız bu PR'ın anahtarını yazar. Diğer anahtarlar korunur.
Araç yazar kaydını `PR-YAZAR` yorumundan doğrular.

Araç aynı satırı ikinci kez yazmaz.
Aynı ajanın aynı satırı varsa araç "zaten yazılmış" der.
Kayıt dosyasında aynı kayıt varsa araç dosyaya dokunmaz.
Araç satırı yazamazsa nedenini yazar ve 1 koduyla çıkar.

### Geçiş listesini bir kez üretin

RTE ayrı bir komutla geçiş listesini üretir.

```bash
python3 -I birlestirme/pr_kayit_uret.py sahip/depo --transition
```

Betik açık PR'ları GitHub'dan alır.
Betik yazar kaydını ve Paperclip'teki iş geçmişini doğrular.
Yazar Committer ise betik PR'ı listeye almaz.
Bir Committer bağlı işte çalıştıysa betik PR'ı listeye almaz.
Betik geçmişi doğrulayamazsa PR'ı listeye almaz.
Betik var olan geçiş listesinin üzerine yazmaz.
SecOps veya diğer takımın Committer'ı listeyi denetler.
Liste değişikliği bir Paperclip işi ister. SecOps önce o işi inceler.

Betik varsayılan olarak `~/.config/metaops/birlestirme/gecis-listesi.json` dosyasını okur.
RTE başka bir yol için `BIRLESTIRME_GECIS_LISTESI` değişkenini ayarlar.
RTE geçiş listesini yazarken `--transition` seçeneğini kullanır.
RTE bu seçeneğe yol vermezse üretim betiği de aynı yolu kullanır.
RTE listeyi Git deposunun dışında tutar.
PR'ın tam commit kodu listedeki kodla eşleşirse betik 1.0.4 karar yolunu kullanır.
Bu yolda SecOps kapısı ve ana dal denetimi için mevcut korumalar sürer.
Liste eksikse, okunamazsa, bozuksa veya commit kodu değişirse betik 1.1.0 yolunu kullanır.

### Ajan talimatlarına eklenecek metin

1. Yazar, Paperclip işine `PR-YAZAR sahip/depo#123 <40 haneli commit kodu>` yazar.
2. QA, PR'ın son commit kodunu dener.
3. QA, sonucu `qa/acceptance` denetimine yazar.
4. Yazar Committer ise diğer takımın Committer'ı PR'ı inceler.
5. İnceleyen Committer, Paperclip işine `PR-KABUL sahip/depo#123 <40 haneli commit kodu>` yazar.
6. İnceleyen Committer, PR'a `auto-merge` etiketini koyar.
7. PR'a yeni commit gelirse yazar ve inceleyen Committer yeni kodu yazar.

### Kırmızı ana dalda ileri düzeltme

İleri düzeltme, kırık denetimin nedenini yeni bir değişiklikle giderir.
Betik, GitHub'dan zorunlu denetimleri okur.
RTE, depo için CI dosyalarını `ci_inputs` listesine yazar.
Liste, denetimleri başlatan dosyaları ve kullandıkları ayarları kapsar.
Liste yoksa betik ileri düzeltmeye izin vermez.
Ana dalın denetimleri başlamadıysa veya sürüyorsa betik birleştirmeyi bekletir.
Depo, birleştirme sırasında dalın güncel olmasını zorunlu tutmalıdır.
RTE, birleştirme hesabının bu kuralı atlayamadığını doğrular.
Betik kırık denetimi çalıştıran uygulamayı doğrulayamazsa K-16 sürer.
Betik, zorunlu ve kırık denetimleri PR'ın tam commit kodunda arar.
Bir denetim eksikse, atlandıysa ya da eski commit'e aitse K-16 sürer.
Hedef dalda zorunlu denetim yoksa betik PR'ın son commit'indeki tüm denetimlere bakar.
Tüm denetimler bitmiş olmalıdır. Hiçbir denetim kırmızı olmamalıdır. En az bir denetim yeşil olmalıdır.
Kırık denetimin adı dalda ve PR'da farklıysa RTE eşlemeyi `check_aliases` listesine yazar.
Soldaki ad hedef daldaki addır. Sağdaki ad PR'daki addır.
Her sağdaki ad yalnız bir kez yazılır. Aynı ad iki kez yazılırsa betik eşlemeyi yok sayar.
PR'da soldaki adla kırmızı ya da süren bir denetim varsa karar K-16 kalır.
Eşleme yoksa betik K-16 kararı verir ve işi RTE'ye gönderir.
Diğer kabul kapıları da uygulanır.

CI dosyası ya da test dosyası silinirse SecOps etiketi gerekir.
Etiket, denetimi zayıflatan değişikliği ileri düzeltme olarak geçirmez.
Betik CI yapılandırması değişirse ileri düzeltme yolunu kapatır.
Betik test dosyasından satır silinirse bu yolu kapatır.
Betik eklenen test satırlarında bilinen atlama işaretlerini arar.
Betik GitHub tam dosya farkını vermezse K-16 kararı verir.
Bu denetim, kodun test davranışını değiştirdiği her durumu kanıtlayamaz.
