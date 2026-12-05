# -*- coding: utf-8 -*-
"""
===============================================================================
 TIPO DE CAMBIO FIX DE BANXICO — el del cierre de cada mes
===============================================================================
    BANXICO_TOKEN=... python finanzas/erp/tipo_cambio_banxico.py [--desde 2019-01-01]

Baja la serie SF43718 (tipo de cambio FIX, pesos por dólar) del servicio del
banco central y guarda, por mes, el FIX del último día hábil con dato:

    datos_erp/tipos_cambio_banxico.json = {"fuente": ..., "USD": {"2026-11": 19.72, ...}}

Es la tasa con que Contabilidad revalúa los saldos en dólares al cierre. La usa
el estado de flujo (flujo_efectivo) para separar la revaluación de la deuda en
dólares; sin este archivo usa la inferida de las facturas, y lo dice.

El token se lee de la variable de entorno BANXICO_TOKEN: nunca se escribe en
el repositorio ni en el archivo de salida, ni se imprime.
===============================================================================
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
SALIDA = os.path.join(os.path.dirname(AQUI), 'datos_erp', 'tipos_cambio_banxico.json')
SERIE = 'SF43718'
URL = 'https://www.banxico.org.mx/SieAPIRest/service/v1/series/{serie}/datos/{ini}/{fin}'


def _pedir(url, token, timeout=30):
    req = urllib.request.Request(url, headers={'Bmx-Token': token, 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def cierres_de_mes(respuesta) -> dict:
    """{AAAA-MM: FIX del último día con dato} de una respuesta del servicio.
    Los días sin dato («N/E») se saltan."""
    datos = respuesta['bmx']['series'][0].get('datos') or []
    ultimo = {}
    for d in datos:
        try:
            dia = dt.datetime.strptime(d['fecha'], '%d/%m/%Y').date()
            v = float(str(d['dato']).replace(',', ''))
        except (KeyError, ValueError):
            continue
        p = f'{dia.year:04d}-{dia.month:02d}'
        if p not in ultimo or dia > ultimo[p][0]:
            ultimo[p] = (dia, v)
    return {p: v for p, (_, v) in sorted(ultimo.items())}


def actualizar(token, desde, hasta=None, pedir=_pedir, salida=SALIDA) -> dict:
    hasta = hasta or dt.date.today().isoformat()
    url = URL.format(serie=SERIE, ini=desde, fin=hasta)
    usd = cierres_de_mes(pedir(url, token))
    if not usd:
        raise ValueError('el servicio no devolvió datos de la serie')
    out = {'fuente': f'Banxico {SERIE} (FIX), último día hábil de cada mes',
           'consultado': dt.datetime.now().isoformat(timespec='seconds'), 'USD': usd}
    os.makedirs(os.path.dirname(salida), exist_ok=True)
    tmp = salida + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, salida)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--desde', default='2019-01-01')
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    token = os.environ.get('BANXICO_TOKEN', '').strip()
    if not token:
        print('  sin BANXICO_TOKEN: el estado de flujo usará el tipo de cambio inferido '
              'de las facturas (y lo dice).')
        return 0
    try:
        out = actualizar(token, a.desde)
    except Exception as e:                                       # noqa: BLE001
        print(f'  aviso: no se pudo consultar el FIX ({type(e).__name__}); se conserva '
              f'el archivo anterior si lo hay.')
        return 0
    meses = sorted(out['USD'])
    print(f'  FIX de cierre: {len(meses)} meses ({meses[0]} a {meses[-1]}); '
          f'{meses[-1]} = {out["USD"][meses[-1]]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
