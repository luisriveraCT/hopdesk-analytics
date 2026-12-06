# -*- coding: utf-8 -*-
"""
===============================================================================
 ESTADO DE FLUJO DE EFECTIVO — método indirecto, mes por mes
===============================================================================
POR QUÉ CUADRA AL PESO
----------------------
Toda póliza cuadra: en un mes, la suma de (debe − haber) de TODAS las cuentas
es cero. Separando las cuentas en efectivo, resultados y el resto del balance:

    Δ efectivo = utilidad del mes − Σ (debe − haber) del resto del balance

Así que si cada cuenta de balance que no es efectivo cae en UN renglón, la
suma de los renglones es el Δ efectivo, por construcción. Lo que se verifica
no es la suma: es que no sobre nada (`residuo`, que solo sale distinto de cero
si a los datos les falta un lado de alguna póliza) y que cada cuenta tenga su
renglón. Lo que ninguna regla reconoce va a «operación, sin clasificar», y se
ve: nunca se adivina ni se esconde.

LOS RENGLONES
-------------
Operación     utilidad neta + D&A (del Estado de Resultados)
              + diferencia cambiaria de la deuda en dólares (no es efectivo)
              + intereses netos (se presentan en financiamiento)
              ± Δ clientes, inventarios, proveedores, impuestos, otros operativos
Inversión     activo fijo (compras netas de bajas, obras en proceso e
              intangibles) · inversiones de tesorería
Financiamiento deuda con costo · préstamos entre empresas del grupo ·
              intereses pagados y cobrados · capital

  · La D&A se suma de vuelta con la del Estado de Resultados; lo que la
    depreciación acumulada se mueva de más o de menos (bajas, ajustes) va al
    activo fijo. La suma no cambia.
  · LA DEUDA EN DÓLARES se revalúa cada mes: su saldo en pesos sube o baja con
    el tipo de cambio sin que se mueva un peso de caja. Si eso se quedara en el
    Δ deuda, la operación saldría castigada por la pérdida cambiaria y el
    financiamiento inflado por algo que no es efectivo. Se estima como saldo
    en dólares × Δ tipo de cambio (el saldo en dólares es el saldo en pesos
    del cierre anterior entre su tipo de cambio; el tipo de cambio es el FIX
    de Banxico del cierre de cada mes, o, sin él, el inferido de las facturas,
    y se declara cuál se usó), y NUNCA pasa de la diferencia
    cambiaria que la contabilidad ya registró en el mes ni va en sentido
    contrario: un mes cuya revaluación aún no se corre no recibe una partida
    que no está en los libros. Se suma en operación y se resta de la deuda.
  · Los préstamos entre empresas (cuentas de deudores y acreedores diversos
    con el nombre de otra empresa del grupo) son financiamiento: lo comercial
    entre ellas pasa por clientes y proveedores.

FLUJO LIBRE (dos renglones de cierre, fuera de la suma)
-----------
Flujo libre de la empresa = operación + inversión en activo fijo
              Lo que genera el negocio para todos los que lo financian: la
              operación ya viene antes de intereses. Las inversiones de
              tesorería NO restan: mover caja a un fondo no es invertir en el
              negocio, es guardar el efectivo en otro lado.
Flujo libre al accionista = flujo libre de la empresa + intereses + deuda
              + préstamos entre empresas del grupo
              Lo que le queda al capital después de atender y mover la deuda.
              En el Grupo los préstamos entre empresas se anulan solos. El
              renglón de capital no entra: es en qué se usa ese flujo, no de
              dónde sale.
La inversión en activo fijo es NETA DE BAJAS (ver abajo) y se presenta con ese
nombre. Es la única definición de flujo libre del tablero: las razones la
toman de aquí.

LIMITACIONES
------------
  · El resto del efecto cambiario (efectivo, clientes y proveedores en
    dólares) no se separa: queda dentro de cada renglón.
  · El activo fijo sale neto de bajas: no hay extracción de altas. Un mes con
    una venta grande de activo muestra poca inversión (o una entrada), y su
    flujo libre sube por esa venta.
===============================================================================
"""
from __future__ import annotations

import json
import os
import re
import statistics
from collections import Counter, defaultdict
from typing import Dict, List, Optional

AQUI = os.path.dirname(os.path.abspath(__file__))
DATOS_ERP = os.path.join(AQUI, 'datos_erp')

RENGLONES = (
    ('operacion', 'utilidad_neta'), ('operacion', 'dya'),
    ('operacion', 'cambiaria_deuda'), ('operacion', 'mas_intereses'), ('operacion', 'clientes'),
    ('operacion', 'inventarios'), ('operacion', 'proveedores'),
    ('operacion', 'impuestos'), ('operacion', 'otros_operativos'),
    ('operacion', 'sin_clasificar'),
    ('inversion', 'activo_fijo'), ('inversion', 'tesoreria'),
    ('financiamiento', 'deuda'), ('financiamiento', 'prestamos_grupo'),
    ('financiamiento', 'intereses'), ('financiamiento', 'capital'),
)
SECCION = dict((r, s) for s, r in RENGLONES)
# A qué renglón puede mandar una regla una cuenta de balance ('efectivo' la
# saca de los renglones: es lo que el estado explica).
DESTINOS = {r for _, r in RENGLONES
            if r not in ('utilidad_neta', 'dya', 'cambiaria_deuda', 'mas_intereses', 'intereses')}
DESTINOS |= {'efectivo', 'dep_acumulada'}

_IMPUESTOS = ('iva', 'isr', 'ieps', 'impuesto', 'impuestos', 'retenido', 'retenidos',
              'retencion', 'retenciones', 'imss', 'infonavit', 'sar', 'ptu',
              'contribuciones', 'tax', 'taxes', 'withholding')
_TESORERIA = ('casa de bolsa', 'inversiones', 'inversion', 'fondo de inversion',
              'mercado de dinero', 'bank', 'banco', 'investments', 'brokerage')
_OPERATIVOS = ('anticipo', 'anticipos', 'pagos anticipados', 'seguro', 'seguros',
               'deposito', 'depositos', 'garantia', 'garantias', 'sueldos', 'nomina',
               'acreedores', 'deudores', 'provision', 'provisiones', 'prestaciones',
               'vacaciones', 'aguinaldo', 'funcionarios', 'empleados', 'gastos',
               'prepaid', 'deposits', 'accrued')
_USD = ('usd', 'dolar', 'dolares', 'dlls', 'dls', 'us')
# Lo que se está construyendo es inversión, aunque cuelgue del circulante: las
# naves de una empresa que construye para rentar pasan por «obras en proceso».
_OBRAS = ('obras en proceso', 'obra en proceso', 'construcciones en proceso',
          'construccion en proceso', 'proyectos en proceso', 'construction in progress')
# Intangibles: activo que se compra (inversión); su amortización acumulada va
# como la depreciación acumulada.
_INTANGIBLES = ('programas de computo', 'licencias', 'software', 'intangible',
                'intangibles', 'marcas', 'patentes')
_AMORTIZACION = ('amortizacion', 'amortizaciones', 'amortization')
_CAMBIARIA = ('tipo de cambio', 'cambiaria', 'cambiarias', 'diferencia en cambios',
              'exchange')
# LOS INTERESES VAN EN FINANCIAMIENTO (decisión del 5-dic-2026): la operación
# tiene que decir cuánto efectivo genera el negocio ANTES de cómo se financia;
# con una empresa muy endeudada, dejar sus intereses en la operación esconde
# justo eso. Se mueven los NETOS —pagados y cobrados—: los de los préstamos
# entre empresas son un pago en una y un cobro en otra, y solo así se anulan
# en el Grupo. Los moratorios se quedan: son un recargo, no costo de financiarse.
_INTERES = ('interes', 'intereses', 'interest')
_NO_INTERES = ('moratorio', 'moratorios', 'late')


class ErrorReglaFlujo(ValueError):
    """Una regla del estado de flujo mal formada."""


def _norm(t):
    from erp.clasificador_cuentas import normalizar
    return normalizar(t)


def _hay(terminos, texto):
    return any(re.search(r'\b' + re.escape(t) + r'\b', texto) for t in terminos)


def validar_reglas(reglas) -> List[Dict]:
    """[{id, renglon, cuentas?|nombre?, empresas?, porque}] del cliente."""
    out = []
    for r in reglas or []:
        if not isinstance(r, dict) or not r.get('id'):
            raise ErrorReglaFlujo('Cada regla de flujo necesita un "id".')
        if r.get('renglon') not in DESTINOS:
            raise ErrorReglaFlujo(f"Regla {r['id']}: renglón desconocido {r.get('renglon')!r}.")
        if not (r.get('cuentas') or r.get('nombre')):
            raise ErrorReglaFlujo(f"Regla {r['id']}: hace falta «cuentas» o «nombre».")
        if not str(r.get('porque') or '').strip():
            raise ErrorReglaFlujo(f"Regla {r['id']}: falta el porqué.")
        out.append(dict(r, nombre=[_norm(x) for x in r.get('nombre') or []]))
    return out


def clasificar(codigo, cuentas, empresa, ic_codigos, reglas=()) -> Optional[str]:
    """El renglón de UNA cuenta de detalle de balance ('efectivo' si es caja y
    bancos), o None si no es de balance. Gana la primera que aplique:
    regla del cliente › efectivo › préstamos del grupo › impuestos › deuda ›
    activo fijo › tesorería › clientes, inventarios, proveedores › capital ›
    otros operativos › sin clasificar."""
    import mapeo_kpis as mk
    cta = cuentas.get(codigo) or {}
    if cta.get('es_acumulativa') or cta.get('clase') not in ('ACTIVO', 'PASIVO', 'CAPITAL'):
        return None
    nombre = _norm(cta.get('nombre', ''))
    rama = ' '.join(mk._cadena_nombres(codigo, cuentas))
    for r in reglas:
        if r.get('empresas') and empresa not in r['empresas']:
            continue
        if codigo in (r.get('cuentas') or []) or (r['nombre'] and _hay(r['nombre'], nombre)):
            return r['renglon']
    rubro = mk.rubro_de_cuenta(codigo, cuentas)
    if rubro == 'efectivo':
        return 'efectivo'
    if codigo in ic_codigos or rubro == 'partes_relacionadas':
        return 'prestamos_grupo'
    if cta['clase'] != 'CAPITAL' and _hay(_IMPUESTOS, rama):
        return 'impuestos'
    if rubro == 'deuda_con_costo':
        return 'deuda'
    if rubro == 'activo_fijo':
        return 'activo_fijo'
    if rubro == 'depreciacion_acumulada':
        return 'dep_acumulada'
    if cta['clase'] == 'ACTIVO' and _hay(_OBRAS, rama):
        return 'activo_fijo'
    if cta['clase'] == 'ACTIVO' and _hay(_INTANGIBLES, rama):
        return 'dep_acumulada' if _hay(_AMORTIZACION, nombre) else 'activo_fijo'
    if cta['clase'] == 'ACTIVO' and _hay(_TESORERIA, nombre):
        return 'tesoreria'
    if rubro == 'cuentas_x_cobrar':
        return 'clientes'
    if rubro == 'inventarios':
        return 'inventarios'
    if rubro == 'cuentas_x_pagar':
        return 'proveedores'
    if cta['clase'] == 'CAPITAL':
        return 'capital'
    if _hay(_OPERATIVOS, rama):
        return 'otros_operativos'
    return 'sin_clasificar'


def es_usd(nombre: str) -> bool:
    return _hay(_USD, _norm(nombre))


# ---------------------------------------------------------------------------
# Tipo de cambio de cierre de mes
# ---------------------------------------------------------------------------
def tipos_cambio_facturas(docs) -> Dict[str, float]:
    """{periodo: tipo de cambio} del último día del mes con facturas en dólares
    REGISTRADAS EL MISMO DÍA de su fecha (las capturadas después traen el tipo
    de cambio del día de captura). Se toma el más frecuente de ese día."""
    pordia = defaultdict(Counter)
    for d in docs:
        f = (d.get('fecha') or '')[:10]
        r = d.get('tipo_cambio') or 0
        if d.get('moneda') == 'USD' and r > 1 and f and f == (d.get('fecha_registro') or '')[:10]:
            pordia[f][round(r, 4)] += 1
    tc = {}
    for dia in sorted(pordia):
        tc[dia[:7]] = pordia[dia].most_common(1)[0][0]
    return tc


FUENTE_BANXICO = 'FIX de Banxico (cierre de mes)'
FUENTE_FACTURAS = ('inferido de las facturas en dólares registradas el mismo día '
                   '(no hay FIX de Banxico: falta BANXICO_TOKEN)')


def cargar_tipos_cambio(inis, cargador=None, info=None) -> Dict[str, float]:
    """El FIX de cierre de mes de Banxico (datos_erp/tipos_cambio_banxico.json,
    ver erp/tipo_cambio_banxico) si existe; si no, el inferido de las facturas.
    `info['fuente_tc']` dice cuál se usó, para declararlo."""
    info = info if info is not None else {}
    ruta = os.path.join(DATOS_ERP, 'tipos_cambio_banxico.json')
    if os.path.exists(ruta):
        with open(ruta, encoding='utf-8') as fh:
            d = json.load(fh)
        if d.get('USD'):
            info['fuente_tc'] = FUENTE_BANXICO
            return {p: float(v) for p, v in d['USD'].items() if v}
    info['fuente_tc'] = FUENTE_FACTURAS
    if cargador is None:
        import extraer_facturacion as ef
        cargador = ef.cargar
    docs = []
    for ini in inis:
        for tipo in ('venta', 'compra'):
            try:
                docs.extend(cargador(ini, tipo))
            except FileNotFoundError:
                pass
    return tipos_cambio_facturas(docs)


# ---------------------------------------------------------------------------
# El estado
# ---------------------------------------------------------------------------
def _anterior(p):
    a, m = map(int, p.split('-'))
    a, m = (a, m - 1) if m > 1 else (a - 1, 12)
    return f'{a:04d}-{m:02d}'


def estado_empresa(empresa, cuentas, saldos, ic_codigos=(), reglas=(), tc=None,
                   criterio=None) -> Dict[str, Dict]:
    """{periodo: {renglón: monto, 'delta_efectivo', 'residuo', 'cuentas_sin_clasificar',
    'efectivo_final', secciones}} de una empresa. Montos = efecto en caja
    (+ entra, − sale). Se omite el renglón de apertura, que no es un mes."""
    import mapeo_kpis as mk
    renglon = {}
    for c in cuentas:
        r = clasificar(c, cuentas, empresa, set(ic_codigos), reglas)
        if r:
            renglon[c] = r
    resultados = {c for c, x in cuentas.items() if not x.get('es_acumulativa')
                  and x.get('clase') in ('INGRESO', 'COSTO', 'GASTO', 'FINANCIERO', 'OTRO')}
    cambiarias = {c for c in resultados if cuentas[c].get('clase') == 'FINANCIERO'
                  and _hay(_CAMBIARIA, _norm(cuentas[c].get('nombre', '')))}
    deuda_usd = {c for c, r in renglon.items() if r == 'deuda' and es_usd(cuentas[c]['nombre'])}
    intereses = {c for c in resultados if cuentas[c].get('clase') == 'FINANCIERO'
                 and _hay(_INTERES, _norm(cuentas[c].get('nombre', '')))
                 and not _hay(_NO_INTERES, _norm(cuentas[c].get('nombre', '')))}
    mov = defaultdict(lambda: defaultdict(float))       # periodo → cuenta → debe−haber
    saldo_fin = defaultdict(dict)                        # cuenta → periodo → saldo
    for s in saldos:
        c = s['codigo']
        p = f'{s["anio"]:04d}-{s["mes"]:02d}'
        if c in deuda_usd or renglon.get(c) == 'efectivo':
            saldo_fin[c][p] = s.get('saldo_final', 0.0)
        if s.get('es_apertura') or (c not in renglon and c not in resultados):
            continue
        mov[p][c] += s['debe'] - s['haber']

    def saldo_al(c, p):
        ks = [k for k in saldo_fin[c] if k <= p]
        return saldo_fin[c][max(ks)] if ks else 0.0

    out = {}
    for p in sorted(mov):
        m = mov[p]
        f = dict.fromkeys((r for _, r in RENGLONES), 0.0)
        utilidad = -sum(v for c, v in m.items() if c in resultados)
        f['utilidad_neta'] = utilidad
        a, mes = map(int, p.split('-'))
        dya = mk.depreciacion_del_periodo(saldos, cuentas, a, mes, criterio)
        f['dya'] = dya
        delta_ef = sum(v for c, v in m.items() if renglon.get(c) == 'efectivo')
        sin = []
        for c, v in m.items():
            r = renglon.get(c)
            if r in (None, 'efectivo'):
                continue
            if r == 'dep_acumulada':
                f['activo_fijo'] += -v
                continue
            f[r] += -v
            if r == 'sin_clasificar' and abs(v) >= 0.005:
                sin.append(c)
        f['activo_fijo'] -= dya              # la D&A ya se sumó en operación
        neto_intereses = sum(v for c, v in m.items() if c in intereses)    # + = gasto
        f['mas_intereses'] = neto_intereses
        f['intereses'] = -neto_intereses
        # La revaluación de la deuda en dólares: de financiamiento a operación.
        q = _anterior(p)
        if tc and p in tc and q in tc and deuda_usd:
            k = (tc[p] - tc[q]) / tc[q]
            est = -sum(saldo_al(c, q) for c in deuda_usd) * k        # + = pérdida
            registrada = sum(v for c, v in m.items() if c in cambiarias)   # + = pérdida
            reval = (est if abs(est) <= abs(registrada) else registrada) \
                if est * registrada > 0 else 0.0
            f['cambiaria_deuda'] = reval
            f['deuda'] -= reval
        suma = sum(f.values())
        for s_ in ('operacion', 'inversion', 'financiamiento'):
            f[s_] = sum(v for r, v in f.items() if SECCION.get(r) == s_)
        f['delta_efectivo'] = delta_ef
        f['residuo'] = round(delta_ef - suma, 2)
        _flujo_libre(f)
        f['efectivo_final'] = sum(saldo_al(c, p) for c, r in renglon.items() if r == 'efectivo')
        f['cuentas_sin_clasificar'] = sorted(sin)
        out[p] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in f.items()}
    return out


# Los dos renglones de cierre: no son parte de la suma que cuadra con la caja.
FLUJO_LIBRE = ('fcf_empresa', 'fcf_accionista')


def _flujo_libre(f) -> None:
    """Pone en el mes `fcf_empresa` y `fcf_accionista` (ver el encabezado)."""
    f['fcf_empresa'] = f['operacion'] + f['activo_fijo']
    f['fcf_accionista'] = (f['fcf_empresa'] + f['intereses'] + f['deuda']
                           + f['prestamos_grupo'])


def estado_grupo(por_empresa: Dict[str, Dict[str, Dict]]) -> Dict[str, Dict]:
    """La suma de las empresas, mes por mes. El efectivo del grupo es la suma
    del de sus empresas; los préstamos entre ellas se anulan en financiamiento
    cuando los dos lados concilian, y lo que no, queda en ese renglón."""
    out = {}
    pers = sorted({p for e in por_empresa.values() for p in e})
    claves = [r for _, r in RENGLONES] + ['operacion', 'inversion', 'financiamiento',
                                          'delta_efectivo', 'residuo', 'efectivo_final',
                                          *FLUJO_LIBRE]
    for p in pers:
        filas = [e[p] for e in por_empresa.values() if p in e]
        out[p] = {k: round(sum(f.get(k, 0.0) for f in filas), 2) for k in claves}
        out[p]['cuentas_sin_clasificar'] = sorted(
            {c for f in filas for c in f.get('cuentas_sin_clasificar', [])})
    return out


def calcular(cliente, empresas, desde_anio=None, info=None) -> Dict[str, Dict]:
    """{empresa: estado, '__CONSOL__': grupo} con las reglas del cliente.
    `info` recibe de dónde salió el tipo de cambio ('fuente_tc')."""
    import consolidacion as co
    import mapeo_kpis as mk
    reglas = validar_reglas(getattr(cliente.politica, 'reglas_flujo', []))
    nombres = {e.iniciales: e.nombre for e in cliente.empresas if e.activa}
    vocab = co.vocabulario(nombres)
    tc = cargar_tipos_cambio(empresas, info=info)
    out = {}
    for ini in empresas:
        cuentas, saldos = mk.cargar_empresa(ini)
        ic = set(co.detectar_candidatas(cuentas, ini, vocab))
        est = estado_empresa(ini, cuentas, saldos, ic, reglas, tc, cliente.normas)
        if desde_anio:
            est = {p: v for p, v in est.items() if int(p[:4]) >= desde_anio}
        out[ini] = est
    out['__CONSOL__'] = estado_grupo({k: v for k, v in out.items()})
    return out
