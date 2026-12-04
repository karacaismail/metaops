# Commit, PR, birleştirme, CI ve CD kuralları

Belgenin sürümü 1.2.9. Kullanıcı temel kuralları 29 Kasım 2026 Pazar günü onayladı.

Bu dosya kimin hangi koşulda ne yapacağını tek yerde toplar. Dosya onaylanınca kimse commit, PR ve birleştirme sorusu sormaz.

## Kurallar nasıl çalışır?

1. Her PR için karar betiği çalışır.
2. Betik karar sırasındaki kuralları baştan sona dener.
3. İlk uyan kural geçerlidir.
4. Betik tek bir karar verir: yapılacak iş ve işi yapacak rol.
5. Betik hiçbir durumda "kullanıcıya sor" demez.

Karar betiği `pr_karar.py` dosyasıdır. Betik şu komutla çalışır:

```bash
python3 -I /Users/w6x/Documents/metaops/birlestirme/pr_karar.py <sahip/depo> --pr <numara>
```

## Terimler

- PR, bir dalın ana dala alınması isteğidir.
- main, deponun ana dalıdır.
- CI, her değişiklikte kendiliğinden çalışan testlerdir.
- CD, kodun sunucuya çıkarılmasıdır.
- Temiz PR, GitHub'ın "CLEAN" dediği ve bütün denetimleri yeşil olan PR'dır.
- Kabul, QA denemesi ve Committer onayıdır. Kabulün işareti `auto-merge` etiketidir.
- Riskli yol, değişmesi güvenliği etkileyen dosya yoludur.
- Ultrafix, ProPR'ın bir PR'ı inceleyip bulduğu hatayı kendisinin düzeltmesidir.

## Değişmez ilkeler

Bu ilkeleri yalnız kullanıcı değiştirir.

- **I-1.** Kimse main dalına doğrudan commit atmaz ve push etmez. Her değişiklik PR ile gelir.
- **I-2.** Her commit'in yazarı ve committer'ı karacaismail olur. Tek istisna GitHub'ın birleşme commit'idir. O commit'te committer GitHub olur.
- **I-3.** Commit mesajında yapay zekâ, model ya da "Co-Authored-By" satırı bulunmaz.
- **I-4.** Denetim kırmızıyken ya da sürerken PR birleşmez. Çalışmayan zorunlu test geçmiş sayılmaz.
- **I-5.** Kabul belli bir commit için verilir. Yeni commit gelince kabul düşer.
- **I-6.** Yazar kendi PR'ını kabul etmez. Yazar, QA ve Committer ayrı ajanlardır.
- **I-7.** Orkestratör commit atmaz, dal güncellemez, birleştirmez ve bunu önermez. Kullanıcı açıkça söylerse yapar.
- **I-8.** Commit, PR, dal, birleştirme ve CI konusunda kullanıcıya soru sorulmaz.
- **I-9.** Canlı ortama (prod) çıkış kullanıcının onayını ister.

## Kim ne yapar?

### Geliştirici (Scrum takımı)

- Dal açar, commit atar, dalı GitHub'a gönderir ve PR açar.
- Kırmızı denetimi aynı dalda düzeltir.
- ProPR'ın bulgusunu düzeltir ya da gerekçeyle yanıtlar.
- PR'da çakışma olursa çakışmayı yerelde çözer.
- Yasak satır taşıyan commit mesajını düzeltir.

Bu rol şunları yapmaz:

- main dalına dokunmaz.
- Kendi PR'ını kabul etmez.
- PR'ı birleştirmez.
- PR'da `ultrafix` etiketi varken dala commit atmaz ve dalı güncellemez (U-4).
- PR'a `/ultrafix` yorumu yazmaz. Ultrafix isteğini Paperclip'te Committer'a yazar (U-1).

### QA

- PR'ı kabul ölçütüne göre dener.
- Sonucu ve denediği commit'i PR'a yazar.

Bu rol şunları yapmaz:

- Kendi yazdığı kodu denemez.
- PR'ı birleştirmez.

### SecOps

- Riskli yol değiştiren PR'ı inceler.
- Uygunsa PR'a `secops-onay` etiketini koyar.
- SecOps onayı incelediği commit'e `secops/approval` durumu olarak yazar.

Bu rol şunları yapmaz:

- PR'ı birleştirmez.

### Committer

- QA geçince PR'ın son hâlini inceler.
- Uygunsa PR'a `auto-merge` etiketini koyar.
- Karar betiğini çalıştırır ve betiğin dediğini uygular.
- Betik "dalı güncelle" derse dalı yerelde güncel main ile birleştirir ya da yazara verir.
- Betik "ProPR ile birleştir" derse birleştirmeyi ProPR'a yaptırır.
- Betik "gh ile birleştir" derse PR'ı `gh pr merge --merge` komutuyla birleştirir.
- Koşullar uyuyorsa PR'a `/ultrafix` yorumunu yazar (U-1, U-2 ve U-3).
- Ultrafix döngüsünü durdurmak için PR'dan `ultrafix` etiketini kaldırır (U-4).
- Birleşen işi Team SAFe RM ajanına bildirir.

Bu rol şunları yapmaz:

- Betik "birleştir" demeden birleştirmez.
- Dalı yerelde birleştirip main dalına göndermez.
- Kullanıcıya birleştirme sorusu sormaz.
- Aynı PR'da ikinci kez Ultrafix başlatmaz (U-8).

### ProPR

- Her PR'ı kendiliğinden inceler ve bulgularını yazar.
- Committer tetikleyince PR'ı main dalına birleştirir.
- Committer `/ultrafix` yazınca Ultrafix döngüsünü çalıştırır ve bulduğu hatayı düzeltir (U-7).

Bu rol şunları yapmaz:

- Özellik geliştirmez.
- Çakışma çözmez.
- PR yorumuyla istenen kod değişikliğini yapmaz. Tek istisna Committer'ın başlattığı Ultrafix döngüsüdür (U-7).
- `.propr` klasörünü değiştiren PR'ı birleştirmez.
- Kabul almamış PR'ı birleştirmez.

### RTE

- Betiğin karar veremediği PR'ı çözer.
- Üç denemede ilerlemeyen PR'ı çözer.
- Depolar arası birleşme sırasını belirler.
- Biten ama kapanmayan engelleri kapatır.

Bu rol şunları yapmaz:

- Bu konularda kullanıcıya kart açmaz.

### PO

- Takımın PR önceliğini belirler.
- Eskimiş PR için "kapat" ya da "sürdür" kararını verir.

Bu rol şunları yapmaz:

- Birleştirme kararını kullanıcıya sormaz.

### DevOps

- CI dosyalarını PR ile değiştirir.
- Jenkins dosyalarını ve dağıtım betiklerini hazırlar.

Bu rol şunları yapmaz:

- Sunucuya dağıtım yapmaz.

### RM

- Sürüm notunu git kaydından yazar.
- Sürüm etiketini hazırlar.

Bu rol şunları yapmaz:

- Canlıya çıkış kararı vermez.

### System Architect

- Kural eksikse yeni kural önerir.
- SecOps ile birlikte işletim kurallarını günceller.

Bu rol şunları yapmaz:

- Değişmez ilkeleri değiştirmez.

### Orkestratör

- İzler ve raporlar.
- Karar betiğini ve erişimleri çalışır tutar.
- Engel kaldırır ve kapasite açar.

Bu rol şunları yapmaz:

- Ürün depolarına commit atmaz.
- Dal güncellemez.
- Birleştirmez ve bunu önermez.

### Hüseyin Cengiz

- Sunucuyu ve Jenkins'i kurar.
- Dağıtımı ve geri almayı yapar.

### Kullanıcı

- Canlıya çıkışı onaylar.
- Lisans ve depo görünürlüğü kararını verir.
- Değişmez ilkeleri değiştirir.

Bu rol şunları yapmaz:

- Tek tek PR kararı vermek zorunda kalmaz.

## Karar sırası

Kurallar sırayla denenir. İlk uyan kural geçerlidir.

### K-20

Betik bu kuralı diğer bütün kurallardan önce dener.

Bu kural şu koşullardan biri olunca çalışır:

- Betiğin kopyası `origin/main` dalının gerisinde.
- Betik `origin/main` dalını okuyamadı.

Betik karar vermez. Betik "kopya eski" der.

Team SAFe RTE kopyayı günceller ya da inceler. Sonra betik yeniden çalışır.

Eski kopyada yeni bir kural eksik olabilir. Bu yüzden eski kopya yanlış karar verebilir.

Örneğin eski kopya PR #151 için yanlış K-16 kararı verdi (AJA-3793).

### K-19

Bu kural şu koşulda çalışır:

- PR birleşmiş ya da kapalı.

İş yoktur. Betik birleşmiş PR için "PR birleşmiş, iş yok" der. Betik birleşme commit'inin kodunu da yazar. Betik kapalı PR için "PR kapalı, iş yok" der.

Bu kural K-20 kuralından sonra ilk denenir. GitHub birleşmiş PR'ın durumunu "bilinmiyor" gösterir. Bu yüzden K-06 bu PR'a uymaz (AJA-3269).

### K-01

Bu kural şu koşulda çalışır:

- PR taslak durumunda.

Beklenir.

Yazar taslağı bitirince betik yeniden çalışır.

### K-21

Bu kural şu koşulların hepsi varsa çalışır:

- PR açık ve taslak değil.
- Depo ProPR'a bağlı.
- PR'da `ultrafix` etiketi var.

Betik K-21 kapsamında şu kararları sırayla dener.

1. PR riskli bir yolu değiştiriyorsa Committer `ultrafix` etiketini kaldırır. Bu karar U-3 kuralını uygular.
2. Etiket süre sınırına ulaştıysa Committer `ultrafix` etiketini kaldırır.
3. Diğer durumlarda betik “Ultrafix sürüyor, beklenir” der.

Team SAFe RTE süre sınırını belirler. Sınır 6 saattir. Betik sınırı `kurallar.json` içindeki `ultrafix_max_age_hours` alanından okur. Betik süreyi etiketin son eklendiği andan sayar. Sınır veya eklenme anı bilinmiyorsa betik süreye göre karar vermez.

Betik bu iki kaldırma kararında birleştirme komutu vermez. Etiket kalkınca riskli yol varsa K-09 onay koşulları geçerlidir.

Dala yalnız ProPR commit atar. Kimse dalı güncellemez. Committer döngüyü durdurmak için `ultrafix` etiketini kaldırır. Etiket kalkınca betik yeniden çalışır.

Bu kural K-19 ve K-01 kurallarından sonra denenir. Kural U-4 kuralını uygular (AJA-4018).

### K-02

Bu kural şu koşulda çalışır:

- PR'da çakışma var.

Yazar çakışmayı yerelde `git merge origin/main` ile çözer ve gönderir.

ProPR çakışma çözmez. Çakışan PR'a `/merge` yorumu yazılmaz.

### K-03

Bu kural şu koşulda çalışır:

- En az bir denetim kırmızı.

Yazar hatayı aynı dalda düzeltir.

Aynı commit'te denetim en çok 2 kez yeniden koşturulur.

### K-04

Bu kural şu koşulda çalışır:

- Denetim sürüyor.

Beklenir. Kimse bir şey yapmaz.

Denetim bitince betik yeniden çalışır.

### K-05

Bu kural şu koşulda çalışır:

- Dal eski.
- Ya da PR'da CI sonucu yok.

Yazar ya da Committer dalı yerelde güncel main ile birleştirir ve GitHub'a gönderir.

GitHub'ın dal güncelleme düğmesi kullanılmaz. O düğme commit'in committer alanına GitHub yazar. Bu durum I-2 ilkesine aykırıdır.

Şu sınır geçerlidir:

- Bir depoda aynı anda en çok 5 dal güncellenir.

### K-06

Bu kural şu koşulda çalışır:

- GitHub PR durumunu "bilinmiyor" gösteriyor.

Betik 10 dakika sonra yeniden dener.

Üçüncü denemede de bilinmiyorsa PR RTE'ye gider.

### K-07

Bu kural şu koşulda çalışır:

- Bir commit mesajında yasak satır var.

Yazar commit mesajını düzeltir. Dalı `--force-with-lease` ile gönderir.

Yalnız commit mesajını değiştiren yeniden yazım kabulü düşürmez. Committer kodun aynı kaldığını doğrular ve `auto-merge` etiketini yeniden koyar.

Yasak satır örneği: "Model: Claude Opus 5.5".

### K-08

Bu kural şu koşulda çalışır:

- Bir commit'in yazarı ya da committer'ı karacaismail değil.

Yazar commit kimliğini düzeltir.

Commit başka bir kişinin korunan işiyse PR RTE'ye gider.

GitHub'ın dal güncelleme düğmesi committer alanına GitHub yazar. Yazar bu commit'i yerelde yeniden oluşturur. Kod aynı kalırsa kabul düşmez. Tek istisna, birleşmiş bir PR'ın "Merge pull request" commit'idir.

### K-09

Bu kural şu koşulda çalışır:

- PR riskli bir yolu değiştiriyor.
- PR'da `secops-onay` etiketi yok ya da son commit'te başarılı `secops/approval` durumu yok.

SecOps PR'ın son commit'ini inceler. Uygunsa onayı `secops_onay.py` aracıyla yazar.

`secops-onay` etiketi tek başına yetmez. Yeni commit gelince etiket PR'da kalır. Durum ise yalnız yazıldığı commit'e aittir. Bu yüzden betik son commit'teki durumu arar. Betik durumu okuyamazsa onayı yok sayar. SecOps ret verirse araç `secops-onay` etiketini PR'dan kaldırır.

Örneğin SecOps onay verir, sonra yazar yeni commit gönderir. Etiket durur ama karar yine K-09 olur. SecOps yeni commit'i inceler.

Betik, adı değişen dosyanın eski ve yeni yolunu denetler.
Bu denetim K-09 ve K-21 için geçerlidir.

Riskli yol listesini System Architect ve SecOps genişletir.

#### Bütün depolarda riskli yollar

- `.github/**`
- `.propr/**`
- `birlestirme/pr_karar.py`
- `birlestirme/pr_kayit_uret.py`
- `birlestirme/gecis-listesi.json`
- `birlestirme/kurallar.json`

#### Yalnız `atonota/corecore` deposunda riskli yollar

Betik eski `metafrappe/backend` adını da aynı depo sayar.
Betik depo adında büyük ve küçük harf ayrımı yapmaz.
Bu yollar ortak listeye ek olarak geçerlidir.
K-09 ve K-21 aynı yolları denetler.

- `dev/ai_readiness/scheduler_allow_list.py`
- `dev/ai_readiness/gate.py`
- `dev/ai_readiness/hook_validation.py`
- `dev/ai_readiness/source.py`
- `apps/platform_core/platform_core/access/reports.py`
- `apps/platform_core/platform_core/hooks.py`
- `apps/platform_core/platform_core/ai/policy.py`
- `apps/platform_core/platform_core/access/tests/test_auto_email_report.py`
- `apps/platform_core/platform_core/access/tests/test_report_rules.py`
- `apps/platform_core/platform_core/access/test_link_search.py`
- `apps/platform_core/platform_core/identity/tests/mobile_stub.py`
- `deploy/jenkins/`
- `deploy/opsbot/`

Sonu `/` ile biten satır bir klasördür.
Betik o klasörün altındaki bütün dosyaları riskli sayar.
Örneğin `deploy/jenkins/Jenkinsfile` risklidir.
Benzer adlı yol riskli değildir.
Örneğin `deploy/jenkinsfile-old/x` riskli değildir.

SecOps, izin listesi değişen dalın yerel kopyasını denetler.
`CORECORE_KOPYA` değişkenine o kopyanın yolunu yazın.

```sh
CORECORE_KOPYA=/yerel/corecore python3 -I -B -m unittest discover -s birlestirme/tests -p test_k09_scheduler_paths.py
```

Yeni bir izinli dosya eksikse SecOps onay vermez.
Yazar önce bu depodaki riskli yol listesini günceller.
Yazar izin listesi değişikliğini ilk PR birleşince incelemeye sunar.

#### Yalnız `karacaismail/metaops` deposunda riskli yollar

Bu yollar ortak listeye ek olarak geçerlidir.

- `**/outbox_pull.py`

Başı `**/` ile başlayan satır bir dosya adıdır.
Betik bu adı taşıyan dosyayı her klasörde riskli sayar.
Örneğin `outbox_pull.py` ve `nobet/outbox_pull.py` risklidir.
Benzer adlı dosya riskli değildir.
Örneğin `outbox_pull.py.bak` riskli değildir.

### K-10

Bu kural şu koşulda çalışır:

- PR'da `auto-merge` etiketi yok.

QA PR'ı dener. QA geçerse Committer inceler ve etiketi koyar.

### K-11

Bu kural şu koşulda çalışır:

- `auto-merge` etiketinden sonra yeni commit geldi.
- Yeni commit yalnız PR'ın hedef dalını PR dalına alan commit değil.

Kabul düşer. QA ve Committer yeniden kabul eder.

Dal güncellemesi kabulü düşürmez. Yeter ki denetimler yeni commit'te yeşil olsun.

### K-12

Bu kural şu koşulda çalışır:

- ProPR'ın hazırlık kararı "hazır" değil.

Yazar ProPR'ın yazdığı nedeni giderir.

Bu kural yalnız ProPR'a bağlı depolarda çalışır.

### K-13

Bu kural şu koşulda çalışır:

- PR temiz.
- PR kabul almış.
- Depo ProPR'a bağlı.
- PR `.propr` klasörünü değiştirmiyor.

Committer birleştirmeyi ProPR'a yaptırır.

ProPR birleşme commit'i oluşturur. Squash kullanılmaz.

### K-14

Bu kural şu koşulda çalışır:

- PR temiz.
- PR kabul almış.
- ProPR bu PR'ı birleştiremez.

Committer PR'ı `gh pr merge --merge` komutuyla birleştirir.

ProPR şu durumlarda birleştiremez:

- Depo ProPR'a bağlı değil.
- PR `.github` ya da `.propr` klasörünü değiştiriyor.

Bu iki klasör deponun `.propr/workflow.yml` dosyasında korumalıdır. Betiğin listesi bu dosyayla aynı kalır.

### K-15

Bu kural şu koşulda çalışır:

- K-13 geçerli.
- ProPR 60 dakika içinde 3 kez birleştiremedi.

Committer PR'ı `gh pr merge --merge` komutuyla birleştirir ve RTE'ye bildirir.

### Birleşme adımı

Bu bölüm K-13, K-14 ve K-15 kuralları için geçerlidir. Karar betiği bu kurallarda tek bir adım yazar. Adımın sahibi Committer olur. Adım karar çıktısında `steps` alanındadır.

Committer beş işi tek çalışmada bu sırayla yapar:

1. Committer dalı `git merge origin/<hedef dal>` ile günceller ve gönderir. Dal güncelse bu iş atlanır. Çakışma çıkarsa Committer durur. PR yazara döner (K-02).
2. Committer `gh pr checks <numara> --repo <sahip/depo> --watch --fail-fast` komutuyla birleşmiş hâlin denetimini bekler. Sonuç yeşil olmalıdır. Sonuç kırmızıysa Committer durur. PR yazara döner (K-03).
3. Committer PR'ı birleştirir. K-13 kuralında birleştirmeyi ProPR yapar. K-14 ve K-15 kuralında Committer `gh pr merge` komutunu kullanır. Dal 1. işte güncellendiyse komuttaki commit kodu yeni son commit olur.
4. Committer hedef dalın CI sonucunu denetler. Committer `python3 -I /Users/w6x/Documents/metaops/birlestirme/pr_karar.py ana-ci <sahip/depo> --pr <numara>` komutunu çalıştırır. Komut birleşme commit'ini okur. Komut bu commit'in bütün denetimleri bitene kadar bekler. Dalın son koşusuna bakılmaz. Son koşu birleşmeden önceki commit'e ait olabilir. Sonuç kırmızıysa Committer geri alma PR'ı açar (K-16). Sonuç bilinmiyorsa Committer komutu yeniden çalıştırır.
5. Committer sürüm notu satırını ekler. PR bir ürün deposundaysa Committer pano kaydını da yazar. Bu iş için ayrı iş açılmaz.

Ürün depoları `atonota/corecore` ve `atonota/corecore-web` depolarıdır. Liste `kurallar.json` dosyasındaki `board_repositories` alanındadır. Pano kaydı şöyle yazılır:

1. Karar betiği PR açıklamasındaki "Gereksinim:" satırını okur. Satırın biçimi ürün deposundaki denetimle aynıdır. Örnek: `Gereksinim: G-178`.
2. Satırda gereksinim varsa Committer pano kaydını yazar. Pano frappesetup deposundaki `src/data/task-board.json` dosyasıdır.
3. Kalem "Bitti" olacaksa kanıt gerekir. Kanıt birleşme commit'i ve depoda var olan test dosyasıdır. Kanıt yoksa kalem "Sürüyor" kalır.
4. Satır `Gereksinim: yok, <neden>` ise pano kaydı yazılmaz. Neden adımda görünür.
5. Geçerli satır yoksa pano kaydı yazılmaz. Committer bu birleşmeyi gereksinim bağı olmayan birleşme olarak sayar.

Birleşmeden sonra ayrı iş açılmaz. Karar betiği birleşmiş PR için K-19 verir. K-19 kararında iş yoktur.

Dal güncellemesi kabulü düşürmez (K-11). Committer dalı erken güncellemez. Dal birleşmeden hemen önce güncellenir.

### K-16

Bu kural şu koşulda çalışır:

- Birleşmeden sonra main dalının CI'ı kırmızı oldu.

Committer geri alma PR'ı açar. O depoda yeni birleştirme durur.

main yeşil olunca birleştirme sürer. RTE bilgilendirilir.

PR'ın son commit'i güncel main dalını içeriyorsa betik geri almayı denetler.

PR'ın son commit'i son yeşil commit ile aynı içeriği taşıyorsa tam geri alma geçer.

Betik düzeltmeli geri alma için şu koşulları da denetler.

- PR'daki bir commit son yeşil commit ile aynı içeriği taşır.
- PR'ın son commit'indeki tüm CI denetimleri yeşildir.
- Düzeltme yalnız son yeşil commit ile güncel main arasında değişen dosyalara dokunur.
- Düzeltme son yeşil içeriğe yeni dosya eklemez.
- Betik deponun CI dosyalarını güvenilen kayıttan okur.
- Düzeltme CI dosyasını değiştirmez. Örneğin `.github/workflows/**` dosyasını değiştirmez.
- Düzeltme test silmez. Düzeltme teste atlama işareti eklemez.
- Düzeltme korunan CI girdisine dokunabilir. Korunan CI girdisi, güvenilen kayıtta yazan dosya yoludur. Örneğin `dev/security/**` yolu böyledir.
- Bu durumda PR'da `secops-onay` etiketi olmalıdır. PR'ın son commit'inde `secops/approval` durumu başarılı olmalıdır.
- Etiket ya da durum yoksa düzeltmeli geri alma geçmez. Betik durumu okuyamazsa da düzeltmeli geri alma geçmez.
- Betik sonra ileri düzeltme koşullarına bakar.
- İleri düzeltme de geçmezse K-16 sürer. Betik işi SecOps'a verir.
- Düzeltme korunan CI girdisini silmez ve adını değiştirmez.

Diğer birleştirme kuralları bu PR'lar için de geçerlidir.

İleri düzeltme, hatayı yeni bir değişiklikle gideren PR'dır.
Betik PR dalını güncel main ile karşılaştırır.
Dal gerideyse geliştirici `git merge origin/main` komutunu çalıştırır.
Geliştirici güncellenen dalı GitHub'a gönderir.

Betik otomatik denetimleri PR'ın son commit'inde kontrol eder.
Zorunlu denetimler ve main dalında düşen denetimler geçmelidir.
Hedef dalda zorunlu denetim tanımlı olmayabilir.
Bu durumda betik PR'ın son commit'indeki tüm denetimlere bakar.
Tüm denetimler bitmiş olmalıdır. Hiçbir denetim kırmızı olmamalıdır.
En az bir denetim yeşil olmalıdır.
Bir denetimin adı dalda ve PR'da farklı olabilir.
Örneğin dalda `Build and test`, PR'da `build-and-test` yazar.
Betik bu eşlemeyi yalnız RTE'nin güvenilen kaydından okur.
Eşleme eski adı gizlemez. PR'da eski adlı denetim kırmızıysa ya da sürüyorsa K-16 sürer.
İki ad aynı ada eşlenmişse betik eşlemeyi yok sayar.
Bir PR denetimi iki kırık denetimi karşılamaz. Bu durumda betik işi Team SAFe RTE'ye verir.
Eşleme yoksa betik işi Team SAFe RTE'ye verir.
Betik dalı veya denetim sonucunu okuyamazsa işi Team SAFe RTE'ye verir.
Betik GitHub'ın dal güncelliği ayarını sonuçta `strict` alanına yazar.
Bu ayar kapalıyken de ileri düzeltme için aynı koşullar geçerlidir.

### K-17

Bu kural şu koşulda çalışır:

- PR 14 gündür değişmedi.
- PR'ın işi kapanmış ya da PR bir başkasının kopyası.

PO "kapat" ya da "sürdür" kararını verir.

### Birleşme sırası

1. Bir depoda birleştirme tek tek yapılır.
2. Her birleşmeden sonra betik sıradaki PR'ı yeniden değerlendirir.
3. Önce kullanıcının öncelik verdiği PR'lar gelir. Bugün bunlar AtonotA Login PR'larıdır.
4. Sonra en çok işi açan PR gelir.
5. Sonra en eski hazır PR gelir.

## CI kuralları

- **CI-1.** Her deponun main dalında zorunlu denetim tanımlıdır. GitHub bu denetim geçmeden birleştirmeye izin vermez.
- **CI-2.** CI dosyalarını yalnız DevOps değiştirir. Değişiklik PR ile gelir ve SecOps onayı ister.
- **CI-3.** Kimse bir denetimi zayıflatmaz, bir testi silmez ya da atlamaz. Böyle bir değişiklik SecOps incelemesine girer.
- **CI-4.** Ağır testler GitHub'da çalışır. Yerelde yalnız hızlı testler çalışır.
- **CI-5.** Firefox testi yalnız kullanıcı açıkça isterse çalışır.

## CD kuralları

- **CD-1.** main dalı güncellenince alpha ortamı kendiliğinden güncellenir. Bu kural Jenkins kurulunca çalışır.
- **CD-2.** alpha ortamından beta ortamına ve rc ortamına geçişi Hüseyin Cengiz Jenkins düğmesiyle yapar.
- **CD-3.** rc ortamından canlı ortama geçiş kullanıcının onayını ister. Geçişi Hüseyin Cengiz yapar.
- **CD-4.** Geri almayı Hüseyin Cengiz yapar.
- **CD-5.** Ajanlar sunucuya dağıtım yapmaz. Ajanlar dosyaları ve devir notunu hazırlar.
- **CD-6.** RM sürüm notunu git kaydından yazar.

## Soru yasağı

- **S-1.** Hiçbir ajan commit, PR, dal, birleştirme ve CI konusunda kullanıcıya kart açmaz.
- **S-2.** Ajan karar betiğini çalıştırır ve betiğin dediğini yapar.
- **S-3.** Betik karar veremezse konu RTE'ye gider. RTE çözemezse System Architect yeni kural önerir.
- **S-4.** Orkestratör birleştirme önermez ve bu konuda soru sormaz.
- **S-5.** Kullanıcıya yalnız şu konular gider: canlıya çıkış onayı, lisans, depo görünürlüğü ve değişmez ilkelerin değişmesi.

### Kuralları kim değiştirir?

- Değişmez ilkeleri yalnız kullanıcı değiştirir.
- İşletim kurallarını System Architect ve SecOps birlikte değiştirir. Örneğin riskli yol listesi bir işletim kuralıdır.
- Her değişiklik bu dosyaya sürüm numarasıyla yazılır.
- Orkestratör değişikliği kullanıcıya günlük raporda bildirir. Onay istemez.

## Türetilen kurallar

Bu kuralları kullanıcı tek tek söylemedi. Orkestratör bu kuralları kullanıcının önceki kararlarından türetti. Kullanıcı istediği kuralı değiştirebilir.

- **T-1.** ProPR'ın birleştiremediği PR'ı Committer `gh` ile birleştirir. Bu kural K-14 kuralına bağlıdır.
  Kullanıcı `.propr` PR'ları ve SAFeBoard PR #1 için Committer'a bu izni verdi. Kural bu izni kalıcı yapar.
- **T-2.** ProPR 60 dakikada 3 kez birleştiremezse Committer `gh` ile birleştirir. Bu kural K-15 kuralına bağlıdır.
  Bu yedek yol olmazsa hat yine durur ve yine soru doğar.
- **T-3.** CI dosyası değiştiren PR'ı insan değil Committer birleştirir. Koşul SecOps onayıdır. Bu kural K-09 kuralına bağlıdır.
  Takımlar bu PR'lar için kullanıcıya "siz birleştirin" kartı açıyordu. Kullanıcı bu soruları istemiyor.
- **T-4.** frappesetup deposunda da PR'ları Committer birleştirir. "Orkestratör birleştirir" kararı kalkar. Bu kural K-14 kuralına bağlıdır.
  Kullanıcının 29 Kasım 2026 Pazar günkü sözü: "ben söylemedikçe sen birleştirmeyeceksin."
- **T-5.** Dal güncellemesi kabulü düşürmez. Bu kural K-11 kuralına bağlıdır.
  Aksi durumda her dal güncellemesi yeni bir QA turu ister ve hat yavaşlar.
- **T-6.** Aynı anda en çok 5 dal güncellenir. Bu kural K-05 kuralına bağlıdır.
  Business Owner bu sınırı kullanıcı kuralı olarak kaydetti.
- **T-7.** Kuralın karşılamadığı durum kullanıcıya değil RTE'ye gider. Bu kural S-3 kuralına bağlıdır.
  Kullanıcı bu konuda soru istemiyor.
- **T-8.** SAFeBoard deposunun main dalına zorunlu denetim eklenir. Bu kural CI-1 kuralına bağlıdır.
  Bugün bu dalda zorunlu denetim yok. Kural I-4 orada GitHub tarafından korunmuyor.
- **T-9.** Dal yerelde güncellenir. GitHub'ın dal güncelleme düğmesi ve ProPR'ın aynı işi yapan aracı kullanılmaz. Bu kural K-05 kuralına bağlıdır.
  Bu araçlar commit'in committer alanına GitHub yazar. Kullanıcının kimlik kuralı yalnız son birleşme commit'i için bu istisnayı kabul eder.
- **T-10.** Yalnız commit mesajını değiştiren yeniden yazım kabulü düşürmez. Bu kural K-07 kuralına bağlıdır.
  Kod değişmediği için QA denemesini yinelemek gerekmez.
- **T-11.** Kimse PR yorumuyla ProPR'dan kod değişikliği istemez. Tek istisna U-7 kuralıdır. Committer U-1, U-2 ve U-3 kurallarına uyarak `/ultrafix` yazabilir. `/fix` yorumu yazılmaz. Çakışan PR'a `/merge` yorumu yazılmaz. ProPR çakışma çözmez ve dal güncellemez. Bu kural K-02 kuralına bağlıdır.
  ProPR kendi attığı commit'e "Model:" satırı yazar. Bu satır I-3 ilkesine aykırıdır. Karar Team SAFe RTE'nindir (AJA-3144).

## Ultrafix kuralları

Ultrafix, ProPR'ın bir PR'ı inceleyip bulduğu hatayı kendisinin düzeltmesidir. ProPR bunu turlar hâlinde yapar. Her turda önce inceler, sonra düzeltir.

Döngüyü PR'a yazılan `/ultrafix` yorumu başlatır. ProPR döngü sürerken PR'a `ultrafix` etiketini koyar. Müşteri Ultrafix kullanımını 30 Kasım 2026 Pazartesi günü açtı (AJA-3857). Kuralı Team SAFe RTE yazdı (AJA-4010).

### U-1. `/ultrafix` yorumunu kim yazar?

1. `/ultrafix` yorumunu yalnız PR'ın takımındaki Committer yazar.
2. Yazar, QA, PO, SecOps ve orkestratör bu yorumu yazmaz.
3. Yazar Ultrafix isterse isteği Paperclip'te Committer'a yazar.
4. Committer yorumu argümansız yazar. Örnek: `/ultrafix`.
5. Committer hedef puanı, tur sayısını ve modeli değiştirmez. Değişiklik gerekirse RTE'ye yazar.

### U-2. Ultrafix hangi PR'da kullanılır?

Committer Ultrafix'i yalnız bu koşulların hepsi varsa başlatır:

- Depo ProPR'a bağlıdır.
- Karar betiği K-03 ya da K-12 kararı verir.
- Yazar bulguyu en az bir kez düzeltmeyi denedi.
- Bulgu hâlâ sürüyor.
- PR taslak değildir ve PR'da çakışma yoktur.
- PR'ın son commit'inde CI sonucu vardır.

### U-3. Ultrafix hangi PR'da kullanılmaz?

Committer şu PR'larda Ultrafix başlatmaz:

- `.github` ya da `.propr` klasörünü değiştiren PR.
- Riskli yol değiştiren PR. Örneğin güvenlik, kimlik, yetki ve CI dosyaları riskli yoldur.
- K-16 kapsamındaki geri alma PR'ı.
- Çakışması olan PR. Çakışmayı yazar yerelde çözer (K-02).
- Taslak PR.
- Hatası test eksikliği olan PR. Testi yazar yazar.
- Canlı sunucu, dağıtım ya da veri taşıma içeren PR.
- Yazarın o anda üzerinde çalıştığı PR.

### U-4. Ultrafix sürerken dala kim commit atar?

1. PR'da `ultrafix` etiketi varken dala yalnız ProPR commit atar.
2. Bu sırada yazar, Committer ve QA dala commit atmaz.
3. Dal güncellemesi de bekler. Kimse `git merge origin/main` ile dalı güncellemez.
4. Committer döngüyü durdurabilir. Bunun için PR'dan `ultrafix` etiketini kaldırır.
5. Etiket kalkınca dal yeniden yazarındır.
6. Döngü bitince ProPR etiketi kendisi kaldırır.

Karar betiği bu sırada K-21 kararı verir. K-21, gerektiğinde etiketi kaldırma işini Committer'a verir.

### U-5. Ultrafix commit'inin yazar kimliği

ProPR commit'in yazarını ve committer'ını iki değişkenden alır. Değişkenler `PROPR_AGENT_COMMIT_AUTHOR_NAME` ve `PROPR_AGENT_COMMIT_AUTHOR_EMAIL` değişkenleridir. İkisi de `karacaismail` kimliğini verir.

Kanıtlar şunlardır:

- RTE iki değişkeni ProPR çalışma kapsayıcısında 30 Kasım 2026 Pazartesi günü okudu.
- ProPR kodu düzeltme commit'inde aynı kimliği kullanır. Kod `commitOperations.js` dosyasındadır.
- Çalışma kapsayıcısında `GIT_COMMITTER_*` ya da `GIT_AUTHOR_*` değişkeni yoktur. Bu yüzden kimliği ezen bir değer yoktur.
- ProPR 29 Kasım 2026 Pazar günü `metafrappe/frontend` deposuna `ce29850` commit'ini attı. Bu commit'in yazarı ve committer'ı `karacaismail` olarak görünür.

Bir sorun vardır. ProPR commit mesajının sonuna `Model:` satırı ekler. Bu satır I-3 ilkesine aykırıdır. Ultrafix commit'leri de bu satırı taşır. Bu yüzden U-6 kuralı vardır.

### U-6. Ultrafix bitince yazar kaydı ve kabul kaydı

Döngü bitince işler şu sırayla yürür:

1. Committer karar betiğini çalıştırır.
2. Betik K-07 kararı verir. Yazar commit mesajlarından `Model:` satırını siler.
3. Yazar dalı `--force-with-lease` ile gönderir. Commit'in yazarı ve committer'ı yine `karacaismail` olur.
4. Ultrafix kodu değiştirdi. Bu yüzden eski kabul düşer (I-5 ve K-11).
5. Yazar Ultrafix'in değiştirdiği her davranış için test olduğunu denetler. Test yoksa yazar önce testi yazar.
6. QA PR'ı son commit'te yeniden dener. QA sonucu ve denediği commit'i PR'a yazar.
7. Committer PR'ı yeniden inceler. Uygunsa `auto-merge` etiketini koyar.
8. Birleştirme kararını yine karar betiği verir.

Ultrafix başlamadan önce PR'da `auto-merge` etiketi varsa Committer etiketi kaldırır. ProPR'ın puanı kabul yerine geçmez.

### U-7. T-11 kuralına tek istisna

T-11 kuralına göre kimse PR yorumuyla ProPR'dan kod değişikliği istemez. Bu kural tek bir istisna koyar:

- Committer U-1, U-2 ve U-3 kurallarına uyarak `/ultrafix` yazabilir.

Diğer her şey aynı kalır:

- `/fix` yorumu yazılmaz.
- Çakışan PR'a `/merge` yorumu yazılmaz.
- ProPR çakışma çözmez.
- ProPR dal güncellemez (T-9).
- Yazar ve QA hiçbir koşulda ProPR'dan kod değişikliği istemez.

### U-8. Ultrafix sonuç vermezse

1. Ultrafix 5 turda hedef puana ulaşmazsa ProPR döngüyü kendisi bitirir.
2. Committer aynı PR'da ikinci kez Ultrafix başlatmaz.
3. Yazar bulguyu elle düzeltir.
4. PR yine ilerlemezse Committer işi RTE'ye verir.

## Review tur kuralları

`/review` yorumu ProPR'dan bir inceleme turu ister. Her tur proje sahibine bildirim gönderir. Tur Claude kotası ve CI koşusu da harcar.

Business Owner bu kuralları 4 Aralık 2026 Cuma günü onayladı (AJA-7073). Kural sahibi Team SAFe RTE'dir. Bulgu AJA-7072 işindedir.

Başlangıç sayısı şudur:

- corecore-web PR 33'te 11 tur döndü.
- corecore-web PR 101'de 10 tur döndü.
- corecore PR 260'ta 8 tur döndü.

Ölçüm 3 Aralık 2026 Perşembe saat 12.00 ile 4 Aralık 2026 Cuma saat 00.15 arasıdır.

### R-1. `/review` tur tavanı

- **Olay:** Bir ajan aynı PR'a `/review` yazmak üzeredir.
- **Koşul:** O PR'da 3 `/review` turu geçmiştir. Son turun bulguları yalnız P3 düzeyindedir ya da bulgu yoktur.
- **Eylem:** Ajan yeni tur başlatmaz. Geliştirici P3 bulgularını ayrı bir işe yazar. PR kendi kabul ölçütüyle değerlendirilir.
- **İstisna:** Son turda P0, P1 ya da P2 bulgu varsa 4. tura izin vardır. Ajan yorumda "Neden:" satırı yazar.
- 4. turdan sonra yeni tur açılmaz. P1 ya da P2 bulgu hâlâ sürüyorsa PR RTE'ye gider.

### R-2. Düzeltmeler toplanır

- Geliştirici her küçük düzeltmeden sonra `/review` yazmaz.
- Geliştirici bir turun bütün bulgularını düzeltir. Sonra tek bir `/review` yazar.
- Son turun sonucu gelmeden yeni `/review` yazılmaz.

### Betik bu kuralları nasıl denetler?

Ajan PR'a `/review` yazmadan önce şu komutu çalıştırır:

```bash
python3 -I birlestirme/pr_karar.py review <sahip/depo> --pr <numara>
```

1. Betik PR'daki `/review` yorumlarını sayar. Her yorum bir turdur.
2. Betik son `/review` yorumundan sonraki yanıtları okur. Yanıttaki `[P1]` gibi işaretler bulgu düzeyidir.
3. Betik "yeni /review yazılmaz" derse ajan yazmaz.
4. Betik "Neden:" satırı isterse ajan bu satırı yorumuna yazar.

## Sürüm geçmişi

- Sonraki sürüm ([AJA-4854](/AJA/issues/AJA-4854)). Betik taşınan üç deponun eski ve yeni adlarını kabul kayıtlarında tanır. ProPR ve açık PR sınırı ayarları, geçiş için ana daldaki depo listelerini korur.

- 1.0.1: K-05 kuralı I-2 ilkesine uyduruldu. Dal artık yerelde güncellenir. K-07 kuralına kabulün korunması notu eklendi.
- 1.0.2: K-08 kuralı committer alanını da denetler. Karar Team SAFe RTE'nindir (AJA-2986).
- 1.0.3: K-02 kuralı değişti. Çakışmayı yazar yerelde çözer. T-11 kuralı eklendi. ProPR kod değiştirmez. Öneri System Architect'indir (AJA-3013). Karar Team SAFe RTE'nindir (AJA-3144). SecOps görüşü uygundur (AJA-3155). Kullanıcı 29 Kasım 2026 Pazar günü onayladı.
- 1.0.4: Betik düzeltmesi. K-16 kuralı, main dalını son yeşil içeriğe döndüren geri alma PR'ını durdurmaz. Kilit AJA-3206 işinde bildirildi.
- 1.1.1: Betik düzeltmesi. Betik PR'ın hedef dalını okur. K-02 ve K-05 kararı hedef dalı yazar. Örneğin `git merge origin/backend` yazar. K-16 hedef dalın CI sonucuna bakar. BLOCKED durumu yalnız dal gerçekten geride ise K-05 olur. Geçersiz hedef dal adı karar metnine girmez. Bu durumda karar K-06 olur ve PR RTE'ye gider (AJA-3650). K-05 BLOCKED durumunda CI sonucu yoksa da yalnız dal gerideyse çıkar. Git'in reddettiği dal adları da geçersiz sayılır. Örneğin `.x` ve `x.lock` geçersizdir (AJA-3714). Kural metni değişmedi. K-02, K-05 ve K-16 kuralında `main` yazan yerde PR'ın hedef dalı anlaşılır. Kilit AJA-3602 işinde bildirildi.
- 1.1.2 (AJA-3734): K-16, koşulları karşılayan düzeltmeli geri almaya izin verir.
- 1.1.3: K-11, PR'ın hedef dalını alan güncellemelerde kabulü korur (AJA-3789).
- 1.1.4: Betik düzeltmesi. K-19 kuralı eklendi. Birleşmiş ve kapalı PR için iş yoktur. K-06 bu PR'lara uygulanmaz (AJA-3269, AJA-3511).
- 1.1.5 (AJA-3833): K-16 ileri düzeltme koşulu değişti. Hedef dalda zorunlu denetim yoksa betik PR'ın son commit'indeki tüm denetimlere bakar. Betik denetim adı eşlemesini güvenilen kayıttan okur. Örneğin `Build and test` adı `build-and-test` adına eşlenir. Öneri System Architect'indir. Kilit AJA-3824 işinde bildirildi.
- 1.1.6 (AJA-3886): Betik düzeltmesi. K-16 denetim adı eşlemesi sıkılaştı. Eşleme eski adı gizlemez. PR'da eski adlı denetim kırmızıysa ya da sürüyorsa K-16 sürer. İki ad aynı ada eşlenmişse betik eşlemeyi yok sayar. Bir PR denetimi iki kırık denetimi karşılamaz. Bulgular AJA-3879 incelemesinden geldi.
- 1.1.7 (AJA-3921): K-16 düzeltmeli geri alma koşulu değişti. Düzeltme korunan CI girdisine dokunabilir. Koşul güncel `secops-onay` etiketidir. Etiket yoksa ya da eskiyse betik ileri düzeltme koşullarına bakar. İleri düzeltme de geçmezse betik işi SecOps'a verir. CI dosyaları bu istisnaya girmez. Test kuralı değişmedi. Karar Team SAFe RTE'nindir (AJA-3920). Öneri System Architect'indir. İleri düzeltme yolu değişmedi.
- 1.1.8 (AJA-3940): K-16 düzeltmeli geri alma koşulu değişti. SecOps onayı PR'ın son commit'ine bağlandı. SecOps onayı `secops_onay.py` aracıyla `secops/approval` durumu olarak yazar. Betik etiketi ve durumu birlikte arar. Betik commit tarihine ve etiket zamanına bakmaz. Betik durumu okuyamazsa onayı yok sayar. İleri düzeltme yolu değişmedi. Bulgu AJA-3934 işindedir. Tasarım System Architect'indir (AJA-3939).
- 1.1.9 (AJA-4001): K-09 kural metni değişti. Metin son commit'teki `secops/approval` durumunu anlatır. `secops-onay` etiketi tek başına yetmez. Betiğin davranışı değişmedi. Betik bu denetimi AJA-3989 işinde aldı. Karar Team SAFe RTE'nindir (AJA-3999).
- 1.2.0 (AJA-4018): Ultrafix kuralları eklendi. U-1 ile U-8 kuralları bu dosyaya girdi. K-21 kuralı eklendi. PR'da `ultrafix` etiketi varken betik "Ultrafix sürüyor, beklenir" der. T-11 kuralına U-7 istisnası eklendi. Müşteri kararı AJA-3857 işindedir. Kuralı Team SAFe RTE yazdı (AJA-4010).
- 1.2.1: K-07 ve K-08 kurallarını GitHub da denetler. Ortak iş akışı `kimlik-denetimi.yml` dosyasıdır. İş akışı karar betiğinin kodunu çalıştırır. Kip ayarı `commit_audit_mode` ayarıdır. Başlangıç değeri "rapor" olur (AJA-3259).
- 1.2.2 (AJA-4045): K-21 riskli yolda ve süre sınırında işi Committer'a verir.
- 1.2.3 (AJA-4128): Team SAFe RTE, K-21 süre sınırını 6 saat olarak belirledi.
- 1.2.4: K-20 kuralı eklendi. Betik önce kendi kopyasını `origin/main` dalıyla karşılaştırır. Kopya gerideyse betik karar vermez. Betik `origin/main` dalını okuyamazsa da karar vermez. İki durumda da iş Team SAFe RTE'ye gider (AJA-3794). Olay AJA-3793 işinde bildirildi.
- 1.2.5 (AJA-4971): K-09 ve K-21, corecore zamanlayıcı yollarını denetler.
- 1.2.6 (AJA-5050): K-09 ve K-21 dosyanın eski yolunu da denetler. Listeye corecore için bir yol eklendi.
- 1.2.7 (AJA-6318): "Birleşme adımı" bölümü eklendi. K-13, K-14 ve K-15 kararı beş işlik tek bir adım yazar. Committer dalı günceller, birleşmiş hâlin CI sonucunu denetler, PR'ı birleştirir, hedef dalın CI sonucunu denetler ve sürüm notu satırını ekler. Birleşmeden sonra ayrı iş açılmaz. Kaynak AJA-6303 işindeki T-3, T-4 ve T-7 kurallarıdır.
- 1.2.8 (AJA-6318): Birleşme adımının 4. işi birleşme commit'inin bütün denetimlerini bekler. Komut `pr_karar.py ana-ci` komutudur. 5. iş ürün PR'larında pano kaydını da yazar. Kayıt PR'ın "Gereksinim:" satırından üretilir. Kaynak AJA-6303 işindeki P-1 kuralıdır.
- 1.2.9 (AJA-6801): K-09 depoya özel riskli yol listesi genişledi. `atonota/corecore` listesine `deploy/jenkins/` ve `deploy/opsbot/` klasörleri eklendi. `karacaismail/metaops` listesine `**/outbox_pull.py` eklendi. Sonu `/` ile biten satır klasördür. Başı `**/` ile başlayan satır her klasördeki dosya adıdır. Kaynak AJA-6767 planındaki SB-40 bulgusudur.
- 1.2.9 (AJA-7073): Review tur kuralları eklendi. R-1 kuralı `/review` turlarına tavan koyar. R-2 kuralı düzeltmeleri tek turda toplar. Betiğin `review` komutu yeni `/review` yorumunun yazılıp yazılmayacağını söyler. Karar Business Owner'ındır (AJA-7072).
