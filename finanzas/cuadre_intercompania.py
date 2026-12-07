# -*- coding: utf-8 -*-
"""
===============================================================================
 CUADRE INTERCOMPAÑÍA — lo que A le facturó a B contra lo que B le compró a A
===============================================================================
EL PROBLEMA QUE LO HIZO NECESARIO
---------------------------------
En diciembre de 2026 una empresa del grupo emitió decenas de facturas a otra, todas
fechadas el 30 de noviembre, por servicios de enero a noviembre. La que
compraba las registró cada una con la fecha del mes del servicio. Los dos lados
tenían las facturas, pero cada uno en un mes distinto: de enero a octubre el
grupo cargaba el costo sin el ingreso que lo compensa, y en noviembre el
ingreso sin el costo. La consolidación eliminaba el MÍNIMO de los dos lados en
cada mes, así que el resto quedaba dentro del grupo como venta o como gasto con
terceros. Nada lo marcó.

QUÉ COMPRUEBA
-------------
Por cada pareja vendedor→comprador y cada mes:

    venta  = subtotal de las facturas normales, no canceladas, de A a B
    compra = subtotal de las facturas de compra de B a A

Lo esperado es 1 a 1: no hay una «costumbre» de la empresa que respetar, como
en lo facturado contra los ingresos. Fuera de tolerancia es FALLA.

  · Tolerancia: max(1 % del lado mayor, 50 mil pesos).
  · DESFASE DE UN MES: dos meses SEGUIDOS fuera de tolerancia que juntos
    quedan dentro de media tolerancia son una factura del día último registrada
    el primero del mes siguiente. Se informa aparte y no es falla.

POR QUÉ, ADEMÁS, FACTURA POR FACTURA
------------------------------------
Una diferencia de varios millones no dice qué hacer. La explicación sí: la factura
de compra trae en `referencia` el folio con que el proveedor la emitió, así que
cada compra se busca en las ventas de su pareja y la diferencia de cada mes se
reparte, al peso, en:

  · otra_fecha        la misma factura, fechada en otro mes en cada lado
  · venta_sin_compra  el comprador no la registró
  · compra_sin_venta  el vendedor no la tiene (o no con ese folio)
  · otro_importe      el mismo folio con otro subtotal

La suma de las partidas de un mes es exactamente su diferencia: toda factura
o se empareja o queda sola, y cada caso aporta su importe al mes de cada lado.

Una diferencia explicada sigue siendo FALLA: una factura fechada diez meses
después en un lado es justo lo que descompone los meses del grupo.

LO QUE NO VE
------------
Las notas de crédito no vienen en la extracción (solo facturas y
cancelaciones). Si un lado emite una nota y el otro la registra, el cuadre no
la ve en ninguno de los dos.
===============================================================================
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

TOLERANCIA_PCT = 0.01
TOLERANCIA_PISO = 50_000.0
# Emparejar por importe a las facturas que el folio no encontró: mismo
# subtotal (al peso) y a lo más tantos días de distancia. Sirve para las
# compras capturadas sin referencia; con más días se emparejarían por
# casualidad dos facturas recurrentes del mismo importe.
DIAS_POR_IMPORTE = 31


def tolerancia(venta: float, compra: float) -> float:
    return max(TOLERANCIA_PISO, TOLERANCIA_PCT * max(abs(venta), abs(compra)))


def contraparte_ic(ini: str, doc: Dict, mapa: Dict[str, str]) -> Optional[str]:
    """Iniciales de la empresa del grupo con que es la factura, o None.

    La MISMA regla que usa la consolidación: el RFC, o el código del socio de
    negocio de esa empresa, buscado en el registro intercompañía."""
    rfc = (doc.get('rfc') or '').strip().upper()
    cc = (doc.get('contraparte_id') or '').strip().upper()
    return mapa.get(rfc) or mapa.get(f'{ini}:{cc}')


def llave_ref(texto) -> str:
    """'FEE 1009-0951' → 'FEE10090951': solo letras y números, en mayúsculas."""
    return re.sub(r'[^0-9A-Z]', '', str(texto or '').upper())


def numero_final(texto) -> str:
    """El último grupo de dígitos, sin ceros a la izquierda ('A 0350' → '350')."""
    g = re.findall(r'\d+', str(texto or ''))
    if not g:
        return ''
    return g[-1].lstrip('0') or '0'


def facturas_ic(docs: Dict[Tuple[str, str], Iterable[Dict]],
                mapa: Dict[str, str]) -> List[Dict]:
    """Las facturas entre empresas del grupo, de los dos lados, normalizadas.

    `docs` = {(iniciales, 'venta'|'compra'): [factura, …]} tal como las deja
    la extracción. Solo cuentan las normales y no canceladas."""
    out = []
    for (ini, tipo), lista in docs.items():
        for d in lista:
            if d.get('clase_documento') != 'normal' or d.get('cancelada'):
                continue
            otra = contraparte_ic(ini, d, mapa)
            if not otra or otra == ini or not d.get('anio'):
                continue
            vend, comp = (ini, otra) if tipo == 'venta' else (otra, ini)
            out.append({
                'lado': tipo, 'vendedor': vend, 'comprador': comp,
                'periodo': f'{d["anio"]:04d}-{d["mes"]:02d}',
                'fecha': d.get('fecha') or '', 'folio': d.get('folio'),
                'ref': d.get('referencia') or '', 'subtotal': d.get('subtotal') or 0.0,
                'registro': d.get('fecha_registro') or '',
            })
    return out


def _dias(a: str, b: str) -> int:
    import datetime as dt
    try:
        return abs((dt.date.fromisoformat(a[:10]) - dt.date.fromisoformat(b[:10])).days)
    except ValueError:
        return 10 ** 6


def emparejar(ventas: List[Dict], compras: List[Dict]):
    """(parejas, ventas_solas, compras_solas) de UNA pareja de empresas.

    1. Por folio: la referencia de la compra contra la referencia de la venta
       (o contra su folio, o el número final contra el folio). Si hay varias
       candidatas, la del mismo subtotal.
    2. Lo que quedó solo, por importe: mismo subtotal y a lo más
       DIAS_POR_IMPORTE días de distancia.
    Cada factura se usa una vez. `parejas` = [(venta, compra, 'folio'|'importe')]."""
    por_ref, por_folio = defaultdict(list), defaultdict(list)
    for v in ventas:
        if llave_ref(v['ref']):
            por_ref[llave_ref(v['ref'])].append(v)
        if v.get('folio') is not None:
            por_folio[str(v['folio'])].append(v)
    usadas, parejas, solas_c = set(), [], []
    for c in compras:
        k = llave_ref(c['ref'])
        cands = (por_ref.get(k) or por_folio.get(k) or por_folio.get(numero_final(c['ref']))
                 or []) if k else []
        libres = [v for v in cands if id(v) not in usadas]
        if not libres:
            solas_c.append(c)
            continue
        v = next((x for x in libres if abs(x['subtotal'] - c['subtotal']) <= 0.5), libres[0])
        usadas.add(id(v))
        parejas.append((v, c, 'folio'))
    solas_v = [v for v in ventas if id(v) not in usadas]
    # 2. por importe
    por_importe = defaultdict(list)
    for v in solas_v:
        por_importe[round(v['subtotal'])].append(v)
    quedan_c = []
    for c in solas_c:
        cands = [v for v in por_importe.get(round(c['subtotal']), [])
                 if id(v) not in usadas and abs(v['subtotal'] - c['subtotal']) <= 0.5
                 and _dias(v['fecha'], c['fecha']) <= DIAS_POR_IMPORTE]
        if not cands:
            quedan_c.append(c)
            continue
        v = min(cands, key=lambda x: _dias(x['fecha'], c['fecha']))
        usadas.add(id(v))
        parejas.append((v, c, 'importe'))
    return parejas, [v for v in solas_v if id(v) not in usadas], quedan_c


def partidas(parejas, solas_v, solas_c) -> Dict[str, List[Dict]]:
    """{periodo: [partida]}: lo que cada factura aporta a la diferencia
    (venta − compra) de cada mes. Sumadas, dan la diferencia del mes al peso."""
    out = defaultdict(list)

    def pon(p, tipo, imp, v=None, c=None, otro=None):
        d = v or c
        out[p].append({'tipo': tipo, 'importe': imp, 'folio': d.get('folio'),
                       'ref': (c or v).get('ref', ''), 'fecha': d.get('fecha', ''),
                       'otro_mes': otro})
    for v, c, _ in parejas:
        if v['periodo'] != c['periodo']:
            pon(v['periodo'], 'otra_fecha', v['subtotal'], v=v, otro=c['periodo'])
            pon(c['periodo'], 'otra_fecha', -c['subtotal'], c=c, otro=v['periodo'])
        elif abs(v['subtotal'] - c['subtotal']) > 0.005:
            pon(v['periodo'], 'otro_importe', v['subtotal'] - c['subtotal'], v=v, c=c)
    for v in solas_v:
        pon(v['periodo'], 'venta_sin_compra', v['subtotal'], v=v)
    for c in solas_c:
        pon(c['periodo'], 'compra_sin_venta', -c['subtotal'], c=c)
    return out


def _desfases(serie: Dict[str, Tuple[float, float]], fuera: List[str]) -> set:
    orden = sorted(serie)
    malos, des = set(fuera), set()
    for p, q in zip(orden, orden[1:]):
        if p in malos and q in malos and _consecutivos(p, q):
            v = serie[p][0] + serie[q][0]
            c = serie[p][1] + serie[q][1]
            if abs(v - c) <= tolerancia(v, c) / 2:
                des |= {p, q}
    return des


def _consecutivos(p: str, q: str) -> bool:
    a, m = map(int, p.split('-'))
    b, n = map(int, q.split('-'))
    return (b * 12 + n) - (a * 12 + m) == 1


def cuadre(facturas: List[Dict], desde: str, hasta: str) -> Dict:
    """El cuadre de todas las parejas en los meses desde ≤ p < hasta.

    Se empareja con TODAS las facturas, no solo las de la ventana: una venta de
    la ventana cuya compra cayó fuera es una factura fechada en otro mes, no
    una venta sin compra.

    Devuelve {'parejas': {'A→B': {p: mes}}, 'fallas', 'desfases', 'sin_par'},
    donde mes = {venta, compra, diferencia, tolerancia, estado, partidas} y
    estado ∈ ok | desfase | falla (las partidas solo en lo que no es ok)."""
    grupos = defaultdict(lambda: ([], []))
    for f in facturas:
        grupos[(f['vendedor'], f['comprador'])][0 if f['lado'] == 'venta' else 1].append(f)
    res = {'parejas': {}, 'fallas': [], 'desfases': [], 'sin_par': []}
    for (a, b), (vs, cs) in sorted(grupos.items()):
        serie = defaultdict(lambda: [0.0, 0.0])
        for f in vs:
            serie[f['periodo']][0] += f['subtotal']
        for f in cs:
            serie[f['periodo']][1] += f['subtotal']
        # El desfase se busca en TODA la serie y se informa solo en la
        # ventana: el primer mes de la ventana puede compensar con el anterior.
        completa = {p: tuple(x) for p, x in serie.items() if p < hasta}
        fuera = [p for p, (v, c) in completa.items() if abs(v - c) > tolerancia(v, c)]
        des = _desfases(completa, fuera)
        serie = {p: x for p, x in completa.items() if p >= desde}
        if not serie:
            continue
        par, solas_v, solas_c = emparejar(vs, cs)
        expl = partidas(par, solas_v, solas_c)
        meses = {}
        for p, (v, c) in sorted(serie.items()):
            est = 'ok' if p not in fuera else ('desfase' if p in des else 'falla')
            meses[p] = {'venta': round(v, 2), 'compra': round(c, 2),
                        'diferencia': round(v - c, 2),
                        'tolerancia': round(tolerancia(v, c), 2), 'estado': est}
            if est != 'ok':
                meses[p]['partidas'] = expl.get(p, [])
                (res['fallas'] if est == 'falla' else res['desfases']).append(
                    {'vendedor': a, 'comprador': b, 'periodo': p,
                     'diferencia': round(v - c, 2)})
        res['parejas'][f'{a}→{b}'] = meses
        for lado, solas in (('venta', solas_v), ('compra', solas_c)):
            for f in solas:
                if desde <= f['periodo'] < hasta:
                    res['sin_par'].append({
                        'vendedor': a, 'comprador': b, 'lado': lado,
                        'periodo': f['periodo'], 'fecha': f['fecha'],
                        'folio': f['folio'], 'ref': f['ref'],
                        'importe': round(f['subtotal'], 2), 'registro': f['registro']})
    return res


def resumir(partidas_mes: List[Dict]) -> List[str]:
    """Las partidas de un mes, agrupadas por causa, en una línea cada causa."""
    nombres = {'otra_fecha': 'fechada(s) en otro mes en el otro lado',
               'venta_sin_compra': 'venta(s) sin compra',
               'compra_sin_venta': 'compra(s) sin venta',
               'otro_importe': 'con otro importe en cada lado'}
    por = defaultdict(list)
    for x in partidas_mes:
        por[x['tipo']].append(x)
    out = []
    for tipo in ('otra_fecha', 'venta_sin_compra', 'compra_sin_venta', 'otro_importe'):
        xs = por.get(tipo)
        if not xs:
            continue
        tot = sum(x['importe'] for x in xs)
        det = ''
        if tipo == 'otra_fecha':
            otros = sorted({x['otro_mes'] for x in xs})
            det = f" ({otros[0]}{'…' + otros[-1] if len(otros) > 1 else ''})"
        grandes = sorted(xs, key=lambda x: -abs(x['importe']))[:3]
        folios = ', '.join(str(x['ref'] or x['folio']) for x in grandes)
        out.append(f'{len(xs)} {nombres[tipo]}{det}: {tot:+,.0f} · {folios}'
                   + ('…' if len(xs) > 3 else ''))
    return out


def por_mes(res: Dict) -> Dict[str, Dict]:
    """{periodo: {'diferencia', 'sin_conciliar': [{a, b, diferencia, estado}]}}
    para el consolidado: lo que cada mes del grupo trae sin cuadrar."""
    out = {}
    for par, meses in res['parejas'].items():
        a, b = par.split('→')
        for p, m in meses.items():
            o = out.setdefault(p, {'diferencia': 0.0, 'sin_conciliar': []})
            o['diferencia'] = round(o['diferencia'] + m['diferencia'], 2)
            if m['estado'] != 'ok':
                o['sin_conciliar'].append({'a': a, 'b': b, 'diferencia': m['diferencia'],
                                           'estado': m['estado']})
    return out


def cargar(cliente, inis: List[str], cargador=None) -> List[Dict]:
    """Las facturas IC de las empresas conectadas, de los dos lados."""
    if cargador is None:
        import extraer_facturacion as ef
        cargador = ef.cargar
    docs = {}
    for ini in inis:
        for tipo in ('venta', 'compra'):
            try:
                docs[(ini, tipo)] = cargador(ini, tipo)
            except FileNotFoundError:
                docs[(ini, tipo)] = []
    return facturas_ic(docs, cliente.mapa_interco())
