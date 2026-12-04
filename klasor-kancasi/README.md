# Klasör kancası

Bu kanca ajanların iki klasörü doldurmasını önler.

- Birinci klasör ev klasörüdür: `/Users/w6x`
- İkinci klasör Belgeler klasörüdür: `/Users/w6x/Documents`

Kanca bu iki klasörün köküne yeni öğe açmayı durdurur. Öğe dosya ya da klasör olabilir.

## Kanca neyi durdurur

- Claude'un `Write` ve `NotebookEdit` araçlarıyla kökte yeni dosya açmasını durdurur.
- Kabuk komutlarını da denetler: `mkdir`, `touch`, `tee`, `cp`, `mv`, `ln`, `install` ve `rsync`.
- Yönlendirmeyi de denetler: `>`, `>>`, `&>` ve `2>`.
- `cd`, `pushd` ve `popd` komutundan sonraki göreli yolu doğru klasöre bağlar. Yönlendirme de bu klasöre bağlanır. Örneğin `cd ~ && echo x > a.log` durdurulur.
- Kabuk kalıplarının içine de bakar. Örnekler: `if`, `for`, `while`, `{ }`, `( )`, `time`, `env A=1`, `xargs` ve `bash -c`.
- `echo ~/a | xargs touch` biçiminde `echo` çıktısını da yol sayar.
- Yolu harf büyüklüğüne bakmadan karşılaştırır. macOS diski büyük ve küçük harfi aynı sayar. Örneğin `touch ~/documents/c.log` durdurulur.
- `<<<` işareti ve tırnak içindeki `<<` heredoc sayılmaz. Bu yüzden sonraki satırlar da denetlenir.
- Codex'in `cmd` ve `workdir` alanlarını da okur.
- Codex'in `apply_patch` aracında `*** Add File:` ve `*** Move to:` satırlarını denetler.
- Codex `apply_patch` komutunu kabuktan da çağırabilir. Kanca bu yamayı da denetler. Yama heredoc ile ya da `shell` dizisinde gelebilir.
- Kanca `apply_patch` sözcüğünü heredoc gövdesinde aramaz. Örneğin `cat > not.md <<'EOF'` ile yazılan metinde bu sözcük geçebilir. Bu metin yama sayılmaz.
- `sudo -u root touch ~/a` komutunda `root` değerini komut saymaz. Çalışan komut `touch` olur. `nice -n 5` ve `env -u AD` de böyle okunur.
- `git init ~/depo` ve `git clone <adres> ~/depo` komutunun açacağı klasörü denetler. Klasör adı verilmezse adı adresten çıkarır. `git -C ~ init depo` biçimini de okur.
- `unzip a.zip -d ~/cikti` komutunun klasörünü denetler.
- Komut yerine koymanın içine de bakar. Komut yerine koyma, bir komutun çıktısını başka bir komuta verir. Örnekler: ``ls `touch ~/yeni` ``, `echo "$(echo > ~/yeni)"` ve `[[ $(echo > ~/yeni) ]]`. Çift tırnak içindeki yerine koyma da denetlenir.
- Süreç yerine koymanın içine de bakar. Örnek: `cat <(touch ~/yeni)`.

## Kanca neyi durdurmaz

- Alt klasöre yazmayı durdurmaz. Örneğin `/Users/w6x/Developer/ajan-calisma/deneme/deneme.log` yazılır.
- Var olan dosyayı düzenlemeyi durdurmaz. Örneğin `/Users/w6x/AGENTS.md` düzenlenir.
- Okuma komutlarını durdurmaz. Örneğin `ls` ve `cat` çalışır.
- Tırnak içindeki `>` işaretini yönlendirme saymaz. Örneğin `echo ">" yok` çalışır.
- `#` ile başlayan yorumu komut saymaz. Örneğin `ls # sayi > 5` çalışır.
- `[[ a > b ]]` ve `(( 3 > 2 ))` karşılaştırmasını yönlendirme saymaz.
- `2>/dev/null` içindeki `2` sayısını dosya saymaz.
- Hedefi başka makinede olan `rsync` ve `scp` komutunu durdurmaz. Örnek: `rsync -a is host:/srv/x`.
- `cd -` komutunu ev klasörüne geçiş saymaz. Parantez içindeki `cd` komutu parantez dışını etkilemez.

Kanca durdurduğu işte nedeni Türkçe yazar. Mesaj doğru klasörü gösterir: `/Users/w6x/Developer/ajan-calisma/<iş-numarası>`.

## Bilinen sınırlar

- Kanca girdiyi anlayamazsa aracı durdurmaz. Bozuk bir kanca bütün ajanları durdurmasın diye bu seçildi.
- Yanlış `--ajan` değeri de aracı durdurmaz.
- Kanca dosyası yoksa ayar komutu 0 koduyla çıkar. Bu durumda araç çalışır.
- Kanca şu komutların yazdığı yolu görmez: `cp -t`, `curl -o`, `dd of=` ve `tar -C`.
- Kabuktan çağrılan `apply_patch` yamasındaki göreli yol, komutun başladığı klasöre bağlanır. Örneğin `cd x && apply_patch` komutunda `cd` hesaba katılmaz.
- `unzip -d ~` komutu dosyaları doğrudan köke açar. Kanca bu dosyaların adını bilemez. Bu yüzden komutu durdurmaz.
- Kanca bir programın kendi içinde açtığı dosyayı göremez. Örneğin `python3 betik.py` komutunun yazdığı dosya denetlenmez.
- Kanca bilinmeyen kabuk değişkenini açamaz. Örneğin `$KLASOR/x.log` yolu denetlenmez. `~`, `$HOME` ve `${HOME}` açılır.
- Kanca heredoc gövdesindeki komut yerine koymayı denetlemez. Örneğin `cat <<EOF` satırından sonraki `$(touch ~/yeni)` satırı denetlenmez.
- Kanca iç içe yerine koymayı en çok 3 kat açar. Örneğin `echo $(echo $(echo $(echo $(touch ~/yeni))))` komutu denetlenmez.
- Yerine koymanın içindeki `case` kalıbı kapanış ayracını şaşırtır. Örneğin `echo "$(case a in a) touch ~/yeni;; esac)"` komutu denetlenmez.
- Bu açıkları denetim betiği yakalar. Denetim betiği ayrı bir iştir.

## Testler

Testler sahte bir ev klasörü kullanır. Gerçek ev klasörüne hiçbir şey yazılmaz.

```bash
/usr/bin/python3 -I -B -m unittest discover -s klasor-kancasi/tests
```

Sahte ev klasörünü `KLASOR_KANCASI_EV` değişkeni verir. Kanca bu değişkeni yalnız `--test` argümanıyla okur. Ayar dosyalarındaki komutta `--test` yoktur. Bu yüzden gerçek ortamda değişken dolu olsa bile kanca gerçek ev klasörünü korur.

Kurulum betiklerinin testleri `tests/test_kurulum.py` dosyasındadır. Bu testler de yalnız geçici klasör kullanır.

## Kurulum

Kancayı kurmadan önce kullanıcıdan onay alın. Kanca bütün hesaplardaki bütün ajanları etkiler.

Kanca Git çalışma kopyasından çalışmaz. Kanca sabit bir kurulum klasöründen çalışır: `/Users/w6x/.local/share/klasor-kancasi/kanca.py`. Böylece bir ajan depodaki dosyayı değiştirse bile çalışan kanca değişmez. Bu, SecOps'un B-1 ve B-7 önerisidir.

Kurulum betikleri `kurulum/` klasöründedir:

- `kur.py kopya` kancayı birleşmiş bir commit'ten kurulum klasörüne yazar.
- `kur.py ayar` kanca kaydını Claude ve Codex ayar dosyalarına ekler.
- `guven.py` Codex güven kaydını yeniler.
- `hooks_list.py` Codex'in kanca listesini okur. `guven.py` bu betiği kullanır.

Betikler yalnız Python standart kitaplığını kullanır. Betikleri `/usr/bin/python3 -I -B` ile çalıştırın.

### Kurulum adımları

Aşağıdaki adımları sırayla yapın. Örneklerde iş numarası `AJA-0000` yazıldı. Kendi iş numaranızı yazın.

1. Ana kopyayı güncelleyin: `git -C /Users/w6x/Documents/metaops fetch origin`
2. Kurulacak commit'i seçin. Commit `origin/main` dalında olmalıdır. Örnek: `git -C /Users/w6x/Documents/metaops rev-parse origin/main`
3. Yedek klasörünü seçin. Örnek: `/Users/w6x/Developer/ajan-calisma/AJA-0000/yedek`
4. Kancayı kopyalayın:

   ```bash
   /usr/bin/python3 -I -B klasor-kancasi/kurulum/kur.py kopya \
     --depo /Users/w6x/Documents/metaops --commit <commit> \
     --yedek /Users/w6x/Developer/ajan-calisma/AJA-0000/yedek
   ```

   Betik commit `origin/main` dalında değilse durur. Betik uzak dalın tam adını kullanır: `refs/remotes/origin/main`. Yerelde aynı adla açılmış dal sayılmaz. Betik eski `kanca.py` ve `KAYNAK` dosyasını yedekler. Yeni dosya salt okunur olur. `KAYNAK` dosyası commit'i ve SHA-256 özetini tutar.

   Yedek klasörünü betik açarsa klasörün izni `0700` olur. Yedek dosyalarının izni `0600` olur. Böylece yedeği yalnız siz okursunuz.

5. Kanca kaydını ayar dosyalarına ekleyin:

   ```bash
   /usr/bin/python3 -I -B klasor-kancasi/kurulum/kur.py ayar \
     --yedek /Users/w6x/Developer/ajan-calisma/AJA-0000/yedek \
     claude=/Users/w6x/.claude/settings.json \
     claude=/Users/w6x/.config/claude-denetim/accounts/02/settings.json \
     codex=/Users/w6x/.codex/hooks.json \
     codex=/Users/w6x/.config/claude-denetim/codex-accounts/02/hooks.json
   ```

   Listeye bütün Claude hesaplarının `settings.json` dosyasını yazın. 1 Aralık 2026 Salı günü hesaplar `02` ile `06` arasıydı. Betik kayıt zaten doğruysa dosyaya dokunmaz. Eski klasör kancası kaydı varsa yenisiyle değişir. Öteki kancalar silinmez. Betik değiştirdiği her dosyayı önce yedekler.

6. Codex güven kaydını yenileyin. Bunu bir sonraki bölüm anlatır.
7. Canlı deneme yapın. Claude ve Codex köke dosya yazmayı denesin. Kanca iki denemeyi de durdurmalıdır. Alt klasöre yazma geçmelidir.

Ayar dosyalarındaki kayıt `ornek/` klasöründeki parçayla aynıdır. `kur.py` kaydı bu parçalardan okur.

| Dosya | Kullanılacak parça |
|---|---|
| Claude `settings.json` | `ornek/claude-settings.json` |
| `~/.codex/hooks.json` | `ornek/codex-hooks.json` |
| `/Users/w6x/.config/claude-denetim/codex-accounts/02/hooks.json` | `ornek/codex-hooks.json` |

Codex 01 hesabının `hooks.json` dosyası `~/.codex/hooks.json` dosyasına bağlantıdır. Bu yüzden Codex 01 için ayrı satır yazmayın. Betik bağlantının hedefine yazar. Bağlantı korunur. Bu durum 1 Aralık 2026 Salı günü görüldü.

Codex kancası `~/.codex/config.toml` dosyasında `HOOKS = true` ayarı ister.

Ayar komutu önce kanca dosyasına bakar. Dosya yoksa komut 0 koduyla çıkar ve araç çalışır. Bozuk bir kurulum bu yüzden ajanları durdurmaz.

### Codex güven kaydını yenileme

Codex yeni ya da değişmiş kancayı güven kaydı olmadan çalıştırmaz. Codex bu durumda kancayı sessizce atlar. Bu yüzden her kurulumdan sonra güven kaydını denetleyin.

1. Güven kaydını yenileyin:

   ```bash
   /usr/bin/python3 -I -B klasor-kancasi/kurulum/guven.py \
     --yedek /Users/w6x/Developer/ajan-calisma/AJA-0000/yedek \
     /Users/w6x/.codex \
     /Users/w6x/.config/claude-denetim/codex-accounts/01 \
     /Users/w6x/.config/claude-denetim/codex-accounts/02
   ```

2. Betik her hesap için Codex'e kanca listesini sorar. Codex kancanın özetini verir.
3. Kanca güvenilir değilse betik `config.toml` dosyasını yedekler. Sonra özeti güven kaydına yazar. Kayıt varsa yerinde güncellenir.
4. Betik Codex'e listeyi yeniden sorar. Kanca hâlâ güvenilir değilse betik hata verir.

Betik özeti kendisi hesaplamaz. Özeti yalnız Codex'in kendi yanıtından alır. Betik gizli bilgi okumaz ve yazmaz.

### Geri alma

Yedek klasöründeki dosya adı, asıl yolun `/` yerine `__` yazılmış biçimidir. Örneğin `Users__w6x__.codex__hooks.json` dosyası `/Users/w6x/.codex/hooks.json` dosyasının yedeğidir.

Geri almak için yedeği asıl yola kopyalayın. Örnek: `cp <yedek>/Users__w6x__.codex__hooks.json /Users/w6x/.codex/hooks.json`. `cp` bağlantının hedefine yazar. Bu yüzden bağlantı bozulmaz.

Kanca Codex 0.171.0 sürümünün kanca biçimine göre yazıldı. Codex bu sürümde Claude ile aynı `permissionDecision` çıktısını kabul eder.
