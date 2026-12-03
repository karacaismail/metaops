# Klasör denetimi

Bu betik ev klasörünün ve Belgeler klasörünün kökünü denetler. Kaynak iş AJA-5271 kaydıdır.

Ajanlar bu iki klasörün köküne dosya yazmamalıdır. Betik kökteki her öğeyi izin listesiyle karşılaştırır. Listede olmayan öğe bir ihlaldir.

## Betik ne yapar?

- Betik yalnız iki kökü okur: `/Users/w6x` ve `/Users/w6x/Documents`.
- Betik alt klasörlere inmez.
- Betik hiçbir dosyayı silmez, taşımaz ve yazmaz.
- Betik gizli dosyaları da denetler. Örneğin `.aja3826` bir ihlal olabilir.

## Çalıştırma

```bash
python3 -I klasor-denetimi/klasor_denetimi.py
```

Betik varsayılan olarak şu listeyi okur: `/Users/w6x/.config/claude-denetim/klasor-izin.txt`. Bu liste depoya girmez. Liste kullanıcının klasör adlarını taşır.

Testte kökleri ve listeyi parametreyle verin:

```bash
python3 -I klasor-denetimi/klasor_denetimi.py --ev <klasör> --belgeler <klasör> --liste <dosya>
```

`--sessiz` seçeneği yalnız ihlalleri yazar.

## Çıkış kodları

| Kod | Anlamı |
|---|---|
| 0 | İhlal yok. |
| 1 | En az bir ihlal var. Betik ihlal eden öğelerin tam yolunu yazar. |
| 2 | İzin listesi ya da kök klasör okunamadı. |

## İzin listesinin biçimi

Örnek dosya `klasor-izin.ornek.txt` dosyasıdır.

- Her satırda bir izin vardır. Biçim `<kök>/<ad>` olur.
- Kök `ev` ya da `belgeler` olur.
- Ad bir desen olabilir. Örneğin `ev/.claude.json.backup.*` yazılabilir.
- ` # ` işaretinden sonrası nottur. Açık işe bağlı öğenin bitiş koşulu buraya yazılır.
- Örnek not: `AJA-5181 işi kapanınca izin biter.`

Betik notlu izinleri raporda ayrıca yazar. Listede olup yerinde olmayan öğeleri de yazar. Bu öğelerin izni listeden çıkarılabilir.

## Testler

```bash
python3 -I -B -m unittest discover -s klasor-denetimi/tests
```

Testler geçici bir klasörle çalışır. Testler gerçek ev klasörüne yazmaz.
