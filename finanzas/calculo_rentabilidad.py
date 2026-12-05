# -*- coding: utf-8 -*-
"""
===============================================================================
 EL CÁLCULO COMPLETO DE LA RENTABILIDAD, CUENTA POR CUENTA
===============================================================================
Lo que el tablero necesita para la tabla «Cálculo de rentabilidad»: de los
ingresos a la utilidad neta, con cada renglón abierto en categoría → cuenta →
regla.

CADA CUENTA VA A UN SOLO RENGLÓN
--------------------------------
Los renglones se arman con EXACTAMENTE los mismos criterios con que se publican
las cifras del tablero (mapeo_kpis.fila_financiera), así que la tabla no puede
contar otra historia:

  ingresos         cuentas de clase Ingreso (sin las no recurrentes)
  costo_servicio   costo + gasto que el detective reconoce como costo directo o
                   como D&A operativa (detective_costos.costo_por_funcion)
  dya              el resto de la D&A del gasto (mapeo_kpis.es_depreciacion_gasto)
  gasto_operacion  el resto del costo y el gasto
  no_recurrentes   «otros ingresos no recurrentes»: las cuentas de clase
                   Ingreso o Costo que las reglas marcan no recurrentes (venta
                   de activo fijo o de un inmueble, y el costo de lo vendido)
  diferencia_ic    solo en el Grupo: lo vendido menos lo comprado entre
                   empresas del grupo (ver consolidacion), debajo de la operación
  financiero       clases Financiero y Otro (van después de la operación)
  impuestos        el impuesto a la utilidad, que se saca del gasto

y los subtotales salen de sumar renglones:

  utilidad bruta        = ingresos − costo del servicio
  EBITDA recurrente     = utilidad bruta − gasto de operación
                          + la D&A que va dentro del costo del servicio
  EBITDA                = EBITDA recurrente + otros ingresos no recurrentes
  utilidad de operación = EBITDA − D&A (toda: la del costo y la de fuera)
  utilidad neta         = utilidad de operación + diferencia intercompañía
                          − financiero − impuestos

El renglón «más: D&A dentro del costo del servicio» existe porque el margen
bruto es por función —el costo de prestar el servicio incluye la depreciación
de los equipos con que se presta— y el EBITDA, por definición, va antes de toda
D&A. Sin ese renglón la columna no suma.

SIGNO
-----
Todo viaja con el signo de su EFECTO EN LA UTILIDAD: ingreso +, costo −. Así
cada subtotal es la suma simple de lo que tiene arriba y cada nivel abierto
suma exactamente su padre.

LA ELIMINACIÓN INTERCOMPAÑÍA
----------------------------
La del Grupo es la que ya publica el tablero (exportar_kpis.serie_consolidada):
todo lo vendido al grupo sale de los ingresos; todo lo comprado al grupo sale
del costo, primero del costo del servicio (lo que las empresas tenían ahí como
intercompañía) y el resto del gasto de operación; y lo vendido menos lo
comprado va a su propio renglón, `diferencia_ic`. La utilidad no se mueve.
===============================================================================
"""
from __future__ import annotations

import os
import sys
from collections import defaultdict
from typing import Dict, List, Optional

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.join(AQUI, 'erp'))

from erp.clasificador_cuentas import es_impuesto_a_la_utilidad  # noqa: E402
import mapeo_kpis as mk                                         # noqa: E402

RENGLONES = ('ingresos', 'costo_servicio', 'gasto_operacion', 'no_recurrentes',
             'dya', 'diferencia_ic', 'financiero', 'impuestos')
CLASES = ('INGRESO', 'COSTO', 'GASTO', 'FINANCIERO', 'OTRO')


def renglon_de_cuenta(codigo: str, cuentas: Dict[str, Dict], clasif: Dict[str, Dict],
                      criterio: str = None) -> Optional[tuple]:
    """(renglón, es_dya) de una cuenta de resultados, o None si no entra al
    estado (acumulativa o fuera de las clases de resultados).

    `es_dya` dice si la cuenta es D&A del gasto con el mismo criterio con que
    el tablero suma la D&A al EBITDA; en el costo del servicio es la que el
    renglón «más: D&A dentro del costo» devuelve."""
    cta = cuentas.get(codigo)
    if not cta or cta.get('es_acumulativa') or cta.get('clase') not in CLASES:
        return None
    clase = cta['clase']
    c = clasif.get(codigo) or {}
    # Venta de activo fijo o de un inmueble, y el costo de lo vendido: su
    # propio renglón (mismo criterio que mapeo_kpis.fila_financiera). Los
    # gastos no deducibles, aunque también son no recurrentes, son gasto.
    if c.get('categoria') == 'no_recurrente' and clase in ('INGRESO', 'COSTO'):
        return 'no_recurrentes', False
    if clase == 'INGRESO':
        return 'ingresos', False
    if clase in ('FINANCIERO', 'OTRO'):
        return 'financiero', False
    if clase == 'GASTO' and es_impuesto_a_la_utilidad(codigo, cuentas):
        return 'impuestos', False
    es_dya = clase == 'GASTO' and mk.es_depreciacion_gasto(codigo, cuentas, criterio)
    en_costo = (c.get('categoria') == 'costo_directo'
                or (c.get('categoria') == 'dya' and c.get('subcategoria') == 'operativa'))
    if en_costo:
        return 'costo_servicio', es_dya
    if es_dya:
        return 'dya', True
    return 'gasto_operacion', False


def calculo_empresa(cuentas: Dict[str, Dict], saldos: List[Dict], clasif: Dict[str, Dict],
                    desde_anio: int = None, criterio: str = None) -> Dict:
    """Las cuentas de resultados de UNA empresa con su renglón y su regla, y su
    efecto en la utilidad mes por mes. Forma compacta, para el tablero:

        {'cuentas': [{c, n, r, d, cat, sub, conf, regla, origen, ic, porque, ruta}],
         'montos':  {periodo: [[índice de cuenta, efecto], …]}}   (solo ≠ 0)

    r = renglón; d = 1 si es D&A (ver renglon_de_cuenta). Se omite el renglón de
    apertura, que no es un mes, igual que el Estado de Resultados."""
    renglon = {}
    for codigo in cuentas:
        x = renglon_de_cuenta(codigo, cuentas, clasif, criterio)
        if x:
            renglon[codigo] = x
    acum = defaultdict(lambda: defaultdict(float))
    for s in saldos:
        if s.get('es_apertura') or s['codigo'] not in renglon:
            continue
        if desde_anio and s['anio'] < desde_anio:
            continue
        acum[f'{s["anio"]:04d}-{s["mes"]:02d}'][s['codigo']] += s['haber'] - s['debe']
    usadas = sorted({k for m in acum.values() for k, v in m.items() if abs(v) >= 0.005})
    idx = {k: i for i, k in enumerate(usadas)}
    lista = []
    for codigo in usadas:
        r, d = renglon[codigo]
        c = clasif.get(codigo) or {}
        evid = c.get('evidencia', '')
        lista.append({
            'c': codigo, 'n': cuentas[codigo].get('nombre', ''), 'r': r, 'd': 1 if d else 0,
            'cat': c.get('categoria', 'sin_clasificar'), 'sub': c.get('subcategoria', ''),
            'conf': c.get('confianza', 'baja'), 'regla': c.get('regla', ''),
            'origen': c.get('grupo_regla', ''), 'ic': 1 if c.get('es_intercompania') else 0,
            'porque': evid.split(' [')[0],
            'ruta': evid.split('cuenta: ')[-1].rstrip(']') if 'cuenta: ' in evid else '',
        })
    montos = {}
    for p, m in sorted(acum.items()):
        fila = [[idx[k], round(v, 2)] for k, v in sorted(m.items(), key=lambda kv: idx.get(kv[0], -1))
                if k in idx and abs(v) >= 0.005]
        if fila:
            montos[p] = fila
    return {'cuentas': lista, 'montos': montos}


def renglones_del_mes(calc: Dict, periodo: str) -> Dict[str, float]:
    """Totales por renglón (con signo de efecto) y subtotales de un mes."""
    tot = dict.fromkeys(RENGLONES, 0.0)
    dya_costo = 0.0
    for i, v in calc['montos'].get(periodo, []):
        cta = calc['cuentas'][i]
        tot[cta['r']] += v
        if cta['r'] == 'costo_servicio' and cta['d']:
            dya_costo += v
    return subtotales(tot, dya_costo)


def subtotales(tot: Dict[str, float], dya_costo: float) -> Dict[str, float]:
    """De renglones con signo de efecto a los subtotales. `dya_costo` es el
    efecto (negativo) de la D&A que va dentro del costo del servicio."""
    ub = tot['ingresos'] + tot['costo_servicio']
    mas_dya = -dya_costo
    ebitda_rec = ub + tot['gasto_operacion'] + mas_dya
    ebitda = ebitda_rec + tot['no_recurrentes']
    dya_total = tot['dya'] + dya_costo
    uo = ebitda + dya_total            # la D&A ya viene con signo de costo
    neta = uo + tot['diferencia_ic'] + tot['financiero'] + tot['impuestos']
    return {**tot, 'utilidad_bruta': ub, 'mas_dya_costo': mas_dya,
            'ebitda_recurrente': ebitda_rec, 'ebitda': ebitda,
            'dya_total': dya_total, 'utilidad_operacion': uo, 'utilidad_neta': neta}


def eliminacion_grupo(fila_grupo: Dict) -> Dict[str, float]:
    """La eliminación intercompañía de UN mes, por renglón y con signo de
    efecto, a partir de la fila del Grupo que publica el tablero."""
    e = fila_grupo.get('ic_eliminado') or 0.0
    compras = fila_grupo.get('ic_compras_eliminadas')
    compras = e if compras is None else compras
    icd = fila_grupo.get('costo_ic_directo') or 0.0
    # `fuera_de_cuentas` NO es un renglón: es la parte de la eliminación del
    # gasto que el comprador registró en cuentas no marcadas como IC. Viaja
    # aparte para que la tabla la muestre con su nombre.
    return {'ingresos': -e, 'costo_servicio': icd, 'gasto_operacion': compras - icd,
            'diferencia_ic': e - compras,
            'fuera_de_cuentas': fila_grupo.get('ic_fuera_de_cuentas') or 0.0}


def comparar_con_publicado(r: Dict[str, float], fila: Dict, tolerancia: float = 0.01) -> List[str]:
    """Diferencias entre los renglones de la tabla y lo que el tablero publicó
    para ese mes (vacía = cuadra). `fila` es una fila de la serie de kpis."""
    pares = (
        ('ingresos', r['ingresos'], fila.get('ingresos')),
        ('costo_servicio', -r['costo_servicio'], fila.get('costo_servicio')),
        ('ebitda', r['ebitda'], fila.get('ebitda')),
        ('ebitda_recurrente', r['ebitda_recurrente'], fila.get('ebitda_recurrente')),
        ('ebit', r['utilidad_operacion'], fila.get('ebit')),
        ('depreciacion', -r['dya_total'], fila.get('depreciacion')),
        ('utilidad_neta', r['utilidad_neta'], fila.get('utilidad_neta')),
    )
    return [f'{k}: tabla {a:,.2f} vs publicado {b:,.2f}'
            for k, a, b in pares if b is not None and abs(a - b) > tolerancia]


def renglones_grupo(calculo: Dict[str, Dict], eliminacion: Dict[str, Dict],
                    periodo: str) -> Dict[str, float]:
    """Los renglones del Grupo de un mes: la suma de las empresas más la
    eliminación intercompañía."""
    tot = dict.fromkeys(RENGLONES, 0.0)
    dya_costo = 0.0
    for calc in calculo.values():
        r = renglones_del_mes(calc, periodo)
        for k in RENGLONES:
            tot[k] += r[k]
        dya_costo -= r['mas_dya_costo']
    elim = eliminacion.get(periodo) or {}
    for k in RENGLONES:
        tot[k] += elim.get(k) or 0.0
    return subtotales(tot, dya_costo)


def verificar_contra_series(calculo: Dict[str, Dict], eliminacion: Dict[str, Dict],
                            series: Dict[str, List[Dict]], clave_grupo: str) -> List[str]:
    """Cada empresa y el Grupo, mes por mes: la tabla contra lo publicado.
    Vacía = la tabla dice exactamente lo mismo que el resto del tablero."""
    fallos = []
    for clave, serie in series.items():
        if clave != clave_grupo and clave not in calculo:
            continue
        for f in serie:
            if f.get('es_apertura') or f.get('ingresos') is None:
                continue
            if clave == clave_grupo:
                if f.get('origen_costo') != 'detective':
                    continue
                r = renglones_grupo(calculo, eliminacion, f['periodo'])
            else:
                r = renglones_del_mes(calculo[clave], f['periodo'])
            for d in comparar_con_publicado(r, f):
                fallos.append(f'{clave} {f["periodo"]} {d}')
    return fallos
