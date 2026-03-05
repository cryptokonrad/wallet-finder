# Wallet Tracker

Automatyczny skaner profitowych walletów pod copy trading.

Bot moze:
- sam odkrywac aktywne wallety z najnowszych transakcji `pump.fun`
- opcjonalnie laczyc to z reczna lista `candidate_wallets`
- automatycznie rankowac znalezione adresy

Bot analizuje wskazane adresy przez Twoje RPC i rankuje je po:
- liczbie zamkniętych trade'ów
- średniej kwocie wejścia
- aktywności w ostatnich dniach
- net PnL
- win rate
- profit factor
- średnim czasie trzymania

Wynik zapisuje się do:
- `state/ranked_wallets.json`

## Instalacja
```powershell
cd C:\Users\konra\wallet_trackercom
pip install -r requirements.txt
```

## Konfiguracja
```powershell
python main.py --setup
```

Najważniejsze pola:
- `RPC URL`
- `Candidate wallets` - opcjonalna lista adresów rozdzielona przecinkami
- `Auto discover wallets` - czy sam ma znajdowac aktywne wallety
- `Discovery lookback minutes` - jak daleko wstecz patrzec przy discovery
- `Discovery max pump signatures` - ile ostatnich tx `pump.fun` przeskanowac
- `Discovery max wallets` - maksymalna liczba znalezionych walletów do analizy
- `Lookback hours` - ile godzin wstecz analizować
- `Max average buy SOL` - maksymalna średnia kwota wejścia
- `Min closed trades` - minimalna liczba zamkniętych trade'ów
- `Min active days` - minimalna liczba aktywnych dni
- `Refresh minutes` - co ile minut robić kolejny scan
- `Auto loop` - czy działać w pętli automatycznie

## Start
```powershell
python main.py
```

Jeśli `Auto loop = true`, skaner działa sam cyklicznie.
Jeśli `Auto loop = false`, robi jeden scan i kończy.
