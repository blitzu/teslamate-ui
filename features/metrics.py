"""Marimi comune: UN SINGUR calcul pentru consumul in Wh/km, folosit de toate paginile si rapoartele (Statistici consum, Sumar, Calatorii, Rapoarte, Software, detaliul cursei).

Regula (decizia proprietarului, 2026-11-29): o cursa intra in Wh/km doar daca are energie cunoscuta si pozitiva, cel putin MIN_KM kilometri si cel mult MAX_WH_KM Wh/km (peste asta e o
masuratoare gresita: autonomia sare cand masina se trezeste). Consumul unui set de curse = energia curselor valide / kilometrii curselor valide, nu energia totala / kilometrii totali;
numarul curselor omise se arata alaturi."""

MIN_KM = 1.0
MAX_WH_KM = 1500.0


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def drive_wh_km(km, kwh):
    """Wh/km al unei curse, sau None daca masuratoarea nu e valida."""
    km, kwh = _f(km), _f(kwh)
    if km is None or kwh is None or kwh <= 0 or km < MIN_KM:
        return None
    wh = kwh * 1000 / km
    return wh if wh <= MAX_WH_KM else None


def is_valid(km, kwh):
    return drive_wh_km(km, kwh) is not None


def totals(rows, km_key='distance', kwh_key='kwh'):
    """Totaluri peste cursele valide: n (toate), n_valid, km, kwh (doar valide) si wh_km (None daca nicio cursa valida)."""
    n = n_valid = 0
    km = kwh = 0.0
    for r in rows:
        n += 1
        if is_valid(r.get(km_key), r.get(kwh_key)):
            n_valid += 1
            km += float(r[km_key])
            kwh += float(r[kwh_key])
    return dict(n=n, n_valid=n_valid, skipped=n - n_valid, km=km, kwh=kwh, wh_km=kwh * 1000 / km if km > 0 else None)
