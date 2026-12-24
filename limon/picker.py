"""
limon.picker
------------
Terminalde numaralı seçim listesi (yalnızca stdlib; Windows/macOS/Linux'ta aynı çalışır).
Girdi/çıktı fonksiyonları dışarıdan verilir, böylece test edilebilir.
"""

from typing import Callable, List, Optional

PAGE = 25


def choose_model(
    suggested: str,
    fetch: Callable[[], List[str]],
    ask: Optional[Callable[[str], str]] = None,
    say: Optional[Callable[[str], None]] = None,
    current: str = "",
) -> str:
    """Select a modeltirir ve model kimliğini döndürür.

    Liste sağlayıcıdan canlı çekilir (fetch). Çekilemezse hata gösterilir ve
    model adı elle yazılır. Girdiler:
      <numara>   listeden seç      /metin   filtrele (/ tek başına: filtreyi kaldır)
      <ad>       listede olmasa da bu model adını kullan
      Enter      önerilen/mevcut modeli koru

    `ask`/`say` verilmezse default `input`/`print` kullanılır; defaultlar
    import anında bağlanmaz, böylece testler ve sarmalayıcılar `builtins.input`
    değiştirdiğinde de doğru fonksiyon çağrılır.
    """
    ask = ask or input
    say = say or print
    default = suggested or current
    try:
        models = list(fetch())
    except Exception as e:  # ağ, anahtar, kota... seçimi engellemesin
        say(f"Could not fetch the live model list: {e}")
        models = []

    if not models:
        name = ask(f"Model name [{default}]: ").strip()
        return name or default

    # Önerilen/mevcut model en üstte; listede yoksa da seçenek olarak gösterilir.
    ordered = [m for m in models if m != default]
    if default:
        ordered.insert(0, default)
    flt = ""
    while True:
        shown = [m for m in ordered if flt.lower() in m.lower()] if flt else ordered
        say("")
        if not shown:
            say(f"'{flt}' matches no models. Enter / to clear the filter")
        for i, m in enumerate(shown[:PAGE], 1):
            tags = []
            if m == default:
                tags.append("default" if m not in models else "selected/recommended")
                if m not in models:
                    tags[-1] += ", not in list"
            say(f"  {i:>2}. {m}" + (f"  ({tags[0]})" if tags else ""))
        if len(shown) > PAGE:
            say(f"  … {len(shown) - PAGE} more models — filter with /text")
        raw = ask(f"Model [number / name / /filter / Enter={default}]: ").strip()
        if not raw:
            return default
        if raw.startswith("/"):
            flt = raw[1:].strip()
            continue
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= min(len(shown), PAGE):
                return shown[idx - 1]
            say(f"Invalid number: {raw} (1-{min(len(shown), PAGE)})")
            continue
        return raw  # listede olmayan özel/yeni model adı
