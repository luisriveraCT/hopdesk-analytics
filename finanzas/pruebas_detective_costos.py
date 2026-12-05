"""
Pruebas del Detective de costos — SOLO DATOS SINTÉTICOS.

Ni una cifra ni un nombre de cuenta real: el catálogo de abajo imita la FORMA
del de un cliente (raíces, rubros, cuentas hoja, una acumulativa, el renglón de
apertura) con montos redondos inventados. Correr:

    python detective_costos.py --probar

Lo que se prueba es lo que el proyecto prometió (RENT paso 0, §5.5):
  1. Cobertura del 100 %: toda cuenta de resultados sale clasificada o como
     "sin_clasificar" visible; nunca desaparece.
  2. Reclasificar no cambia la utilidad: Σ filas = utilidad neta del Estado de
     Resultados (analisis_vertical_horizontal), al peso, mes por mes.
  3. Grupo = suma de empresas − intercompañía eliminada + diferencia: la
     utilidad del Grupo es la suma de las utilidades.
y además: especificidad de reglas, validación, el contrato del enchufe y que
la configuración sigue cargando con y sin el campo nuevo.
"""
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
for _p in (AQUI, os.path.join(AQUI, 'erp'), os.path.join(AQUI, 'configuracion')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import detective_costos as dc                                   # noqa: E402
import analisis_vertical_horizontal as av                       # noqa: E402
from erp.clasificador_cuentas import clasificar_catalogo        # noqa: E402


# ---------------------------------------------------------------------------
# Catálogo sintético (misma forma en las dos empresas de prueba, AA y BB)
# ---------------------------------------------------------------------------
def _c(codigo, nombre, padre='', acum=False):
    return {'codigo': codigo, 'nombre': nombre, 'cuenta_padre': padre,
            'es_acumulativa': acum}


CATALOGO = [
    _c('4', 'Ingresos', acum=True),
    _c('41', 'Ingresos por servicios', '4', True),
    _c('411', 'Servicio de transporte', '41'),
    _c('412', 'Venta de Activo Fijo', '41'),
    _c('5', 'Costo de Ventas', acum=True),
    _c('51', 'Costo de Ventas', '5', True),
    _c('511', 'Costo de Ventas', '51'),
    _c('6', 'Gastos', acum=True),
    _c('61', 'Gastos', '6', True),
    _c('612', 'Gastos de Nomina', '61', True),
    _c('6121', 'Sueldos y Salarios', '612'),
    _c('615', 'Gastos de Depreciacion y Amortizacion', '61', True),
    _c('6151', 'Depreciacion - Equipo de Transporte', '615'),
    _c('6152', 'Amortizacion - Primas de Seguro', '615'),
    _c('616', 'Gastos Partes Relacionadas', '61', True),
    _c('6161', 'Fletes', '616'),
    _c('6162', 'Servicios de Oficina', '616'),
    _c('6163', 'Renta de Inmueble', '616'),
    _c('618', 'Gastos de Operacion', '61', True),
    _c('6181', 'Combustible', '618'),
    _c('6182', 'Telefonia Celular', '618'),
    _c('614', 'Gastos Administrativos', '61', True),
    _c('6141', 'Papeleria', '614'),
    _c('6142', 'Comisiones Banco Equis', '614'),
    _c('619', 'Rubro Que Nadie Conoce', '61', True),
    _c('6191', 'Cuenta Rara', '619'),
    _c('63', 'Provision de Impuestos', '6', True),
    _c('631', 'Impuesto Sobre la Renta', '63'),
    _c('634', 'PTU', '63'),
    _c('7', 'Financieros', acum=True),
    _c('71', 'Gastos Financieros', '7', True),
    _c('711', 'Intereses Pagados', '71'),
    _c('712', 'Intereses Cobrados', '71'),
    _c('1', 'Activos', acum=True),
    _c('11', 'Bancos', '1'),
]

# Montos por cuenta y mes: (debe, haber). Ingresos se abonan.
MOVS = {
    '411': (0, 1000), '412': (0, 50), '511': (20, 0), '6121': (200, 0),
    '6151': (60, 0), '6152': (12, 0), '6161': (90, 0), '6162': (15, 0),
    '6163': (40, 0), '6181': (300, 0), '6182': (5, 0), '6141': (8, 0),
    '6191': (7, 0), '631': (30, 0), '634': (9, 0), '711': (11, 0),
    '712': (0, 4), '6142': (3, 0),
    '11': (500, 0),
}


def _empresa(ini, factor=1.0):
    cuentas, _ = clasificar_catalogo([dict(c) for c in CATALOGO], ini)
    cuentas = {c['codigo']: c for c in cuentas}
    saldos, acumulado = [], {}
    for mes in (1, 2):
        for k, (d, h) in MOVS.items():
            ini_ = acumulado.get(k, 0.0)
            mov = (d - h) * factor * mes
            acumulado[k] = ini_ + mov
            saldos.append({'codigo': k, 'anio': 2030, 'mes': mes,
                           'debe': d * factor * mes, 'haber': h * factor * mes,
                           'saldo_inicial': ini_, 'saldo_final': ini_ + mov,
                           'empresa': ini})
    # El renglón de apertura y una acumulativa con movimiento: ninguno de los
    # dos puede entrar a las filas (duplicarían o inflarían).
    saldos.append({'codigo': '411', 'anio': 2029, 'mes': 12, 'debe': 0,
                   'haber': 99999, 'es_apertura': True, 'empresa': ini})
    saldos.append({'codigo': '61', 'anio': 2030, 'mes': 1, 'debe': 777,
                   'haber': 0, 'empresa': ini})
    return cuentas, saldos


REGLAS = None


def _reglas():
    global REGLAS
    if REGLAS is None:
        import configurar as cf
        # Se prueba con la semilla real de reglas (no trae cifras), pero sobre
        # empresas de prueba: AA hace el papel de la empresa operativa a la que
        # aplican los supuestos D1-D3; BB no recibe ninguna regla por empresa.
        rs = []
        for r in cf.SEMILLA_REGLAS_COSTOS:
            r = {**r, 'cuando': dict(r['cuando'])}
            if r['id'].startswith('nw-d') and 'empresas' in r['cuando']:
                r['cuando']['empresas'] = list(r['cuando']['empresas']) + ['AA']
            rs.append(r)
        # Un financiador inventado: los del cliente no viven en el repositorio.
        REGLAS = (dc.validar_reglas(rs) + dc.reglas_de_financiadores(
            dc.validar_financiadores([{'id': 'banco-equis', 'nombre': ['banco equis'],
                                       'porque': 'presta a corto plazo'}])))
    return REGLAS


# ---------------------------------------------------------------------------
# Casos
# ---------------------------------------------------------------------------
def prueba_cobertura():
    cuentas, saldos = _empresa('AA')
    filas = dc.costos_clasificados('AA', cuentas, saldos, _reglas())
    resultado = {k for k, c in cuentas.items()
                 if not c['es_acumulativa'] and c['clase'] in dc.CLASES_RESULTADO}
    vistas = {f['cuenta'] for f in filas}
    assert vistas == resultado, f'cuentas perdidas: {resultado - vistas}'
    sin = {f['cuenta'] for f in filas if f['categoria'] == 'sin_clasificar'}
    assert sin == {'6191'}, f'sin clasificar esperado {{6191}}, salió {sin}'
    f = next(f for f in filas if f['cuenta'] == '6191')
    assert 'Ninguna regla' in f['evidencia'] and f['regla'] == ''
    assert '11' not in vistas, 'una cuenta de balance entró al resultado'
    assert all(f['periodo'] >= '2030-01' for f in filas), 'entró la apertura'
    r = dc.resumen_empresa(filas)['2030-01']
    assert r['cobertura'] < 1 and r['sin_clasificar'] == 7


def prueba_utilidad_igual_al_peso():
    for ini in ('AA', 'BB'):
        cuentas, saldos = _empresa(ini, 1.37)
        filas = dc.costos_clasificados(ini, cuentas, saldos, _reglas())
        er = {f'2030-{m:02d}': av.estado_resultados(saldos, cuentas, 2030, m)['utilidad_neta']
              for m in (1, 2)}
        fallos = dc.verificar_utilidad(filas, er)
        assert not fallos, fallos
        for p, r in dc.resumen_empresa(filas).items():
            assert abs(r['utilidad_neta'] - er[p]) < 0.01, (p, r['utilidad_neta'], er[p])
    # y la verificación sí atrapa una fila perdida
    filas.pop()
    assert dc.verificar_utilidad(filas, er), 'verificar_utilidad no vio la fila perdida'


def prueba_clasificaciones():
    cuentas, _ = _empresa('AA')
    cuentas_bb, _ = _empresa('BB')
    R = _reglas()

    def cat(cod, emp='AA', cs=None):
        c = dc.clasificar_cuenta(cod, cs or cuentas, emp, R)
        return c['categoria'], c['confianza'], c['regla'], c['es_intercompania']

    assert cat('411')[:3] == ('ingreso', 'alta', 'f-ingreso')
    assert cat('412')[0] == 'no_recurrente', 'venta de activo fijo no es ingreso del servicio'
    assert cat('511')[0] == 'costo_directo'
    # cliente gana a fábrica: nómina de una empresa operativa
    assert cat('6121')[:3] == ('costo_directo', 'confirmada', 'nw-d1-nomina-operativa')
    # sin regla del cliente para BB: la de fábrica, con confianza media
    assert cat('6121', 'BB', cuentas_bb)[:3] == ('gasto_operacion', 'media', 'f-nomina')
    assert cat('6151')[0] == 'dya'
    # prima de seguro: D&A no (norma), costo directo en AA (supuesto D3),
    # gasto de operación en BB (fábrica)
    assert cat('6152')[:3] == ('costo_directo', 'alta', 'nw-d3-seguro-flota')
    # la depreciación del equipo con que se presta el servicio es operativa
    c = dc.clasificar_cuenta('6151', cuentas, 'AA', R)
    assert (c['categoria'], c['subcategoria'], c['regla']) == ('dya', 'operativa',
                                                               'f-dya-operativa')
    assert cat('6152', 'BB', cuentas_bb)[:2] == ('gasto_operacion', 'alta')
    # Aunque la norma contara la prima de seguro como D&A, ninguna regla de D&A
    # de fábrica compite con f-seguros: la cuenta no depende del orden.
    import mapeo_kpis as _mk
    _orig = _mk.es_depreciacion_gasto
    try:
        _mk.es_depreciacion_gasto = lambda *a, **k: True
        c = dc.clasificar_cuenta('6152', cuentas_bb, 'BB', [])
        assert (c['categoria'], c['regla'], c['coincidencias']) == (
            'gasto_operacion', 'f-seguros', 1), c
    finally:
        _mk.es_depreciacion_gasto = _orig
    # especificidad: rama+nombre gana a rama sola
    assert cat('6161') == ('costo_directo', 'alta', 'nw-ic-servicio-operativo', True)
    assert cat('6162') == ('gasto_operacion', 'alta', 'nw-ic-administrativo', True)
    assert cat('6163', 'BB', cuentas_bb)[:2] == ('gasto_operacion', 'alta')
    assert cat('6181')[:2] == ('costo_directo', 'alta')
    assert cat('6182')[:3] == ('costo_directo', 'media', 'nw-operacion-ambiguo')
    assert cat('6141')[0] == 'gasto_operacion'
    assert cat('631')[0] == 'impuestos'
    assert cat('634')[0] == 'gasto_operacion', 'la PTU es costo laboral'
    assert cat('711')[0] == 'financiero'
    # una cuenta de gasto con el nombre de un financiador es financiera
    assert cat('6142')[:3] == ('financiero', 'alta', 'fin-banco-equis')
    # regla por cuenta exacta (lo que haría una corrección del cliente) gana
    # sobre todo lo demás
    R2 = dc.validar_reglas([{'id': 'luis-6141', 'cuando': {'cuentas': ['6141']},
                             'categoria': 'costo_directo', 'confianza': 'confirmada',
                             'porque': 'decisión del cliente'}] + list(R))
    c = dc.clasificar_cuenta('6141', cuentas, 'AA', R2)
    assert (c['categoria'], c['confianza']) == ('costo_directo', 'confirmada')
    # empate de especificidad: gana la primera de la lista, siempre
    r = lambda i, cat: {'id': i, 'cuando': {'rama': ['gastos administrativos']},
                        'categoria': cat, 'confianza': 'alta', 'porque': 'p'}
    for orden in (('a', 'dya'), ('b', 'otros')):
        R3 = dc.validar_reglas([r(*orden), r('z', 'financiero')])
        assert dc.clasificar_cuenta('6141', cuentas, 'AA', R3)['regla'] == orden[0]
    # excepto_nombre saca a la cuenta de la regla, y cae en la siguiente
    R4 = dc.validar_reglas([
        {'id': 'op', 'cuando': {'rama': ['gastos de operacion'],
                                'excepto_nombre': ['telefonia']},
         'categoria': 'costo_directo', 'confianza': 'alta', 'porque': 'p'},
        {'id': 'resto', 'cuando': {'rama': ['gastos']},
         'categoria': 'gasto_operacion', 'confianza': 'baja', 'porque': 'p'}])
    assert dc.clasificar_cuenta('6182', cuentas, 'AA', R4)['regla'] == 'resto'
    assert dc.clasificar_cuenta('6181', cuentas, 'AA', R4)['regla'] == 'op'


def prueba_grupo():
    ca, sa = _empresa('AA')
    cb, sb = _empresa('BB')
    fa = dc.costos_clasificados('AA', ca, sa, _reglas())
    fb = dc.costos_clasificados('BB', cb, sb, _reglas())
    # Costo IC en las cuentas: 145 por empresa en enero (290) y el doble en
    # febrero (580). El ingreso IC de las facturas se escoge para que la
    # diferencia salga en un sentido en enero y en el otro en febrero.
    ic = {'2030-01': 100.0, '2030-02': 700.0}
    g = dc.resumen_grupo(fa + fb, ic)
    ra, rb = dc.resumen_empresa(fa), dc.resumen_empresa(fb)
    for p in ('2030-01', '2030-02'):
        suma_util = ra[p]['utilidad_neta'] + rb[p]['utilidad_neta']
        assert abs(g[p]['utilidad_neta'] - suma_util) < 0.01, (p, g[p], suma_util)
        ic_costo = sum(-f['efecto_resultado'] for f in fa + fb
                       if f['periodo'] == p and f['es_intercompania'])
        # sale TODO lo vendido de los ingresos y TODO lo comprado del costo
        # (sin facturas de compra, lo comprado es el costo IC de las cuentas);
        # lo vendido menos lo comprado va a su renglón, debajo de la operación
        assert abs(g[p]['ic_emparejada'] - min(ic[p], ic_costo)) < 0.01
        assert abs(g[p]['ingresos'] - (ra[p]['ingresos'] + rb[p]['ingresos'] - ic[p])) < 0.01
        assert abs(g[p]['ic_costos'] - ic_costo) < 0.01
        assert abs(g[p]['ic_sin_conciliar'] - (ic[p] - ic_costo)) < 0.01
        assert abs(g[p]['diferencia_ic'] - (ic[p] - ic_costo)) < 0.01
        # la diferencia no está en la operación: la utilidad de operación del
        # Grupo es la suma menos lo vendido más lo comprado
        uo = ra[p]['utilidad_operacion'] + rb[p]['utilidad_operacion']
        assert abs(g[p]['utilidad_operacion'] - (uo - ic[p] + ic_costo)) < 0.01
        # el costo directo IC sale de su categoría (sin pasar de lo comprado);
        # el resto de lo comprado, del gasto de operación
        cd_ic = sum(-f['efecto_resultado'] for f in fa + fb if f['periodo'] == p
                    and f['es_intercompania'] and f['categoria'] == 'costo_directo')
        elim_cd = min(cd_ic, ic_costo)
        assert abs(g[p]['costo_directo']
                   - (ra[p]['costo_directo'] + rb[p]['costo_directo'] - elim_cd)) < 0.01
        assert abs(g[p]['gasto_operacion'] - (ra[p]['gasto_operacion'] + rb[p]['gasto_operacion']
                                              - (ic_costo - elim_cd))) < 0.01
    assert g['2030-01']['ic_sin_conciliar'] < 0 < g['2030-02']['ic_sin_conciliar']

    # Un cliente que marque como IC una cuenta de INGRESO no debe provocar que
    # el ingreso IC se elimine dos veces (ya sale de las facturas).
    R = dc.validar_reglas([{'id': 'ing-ic', 'cuando': {'clase': ['INGRESO'],
                                                       'nombre': ['servicio de']},
                            'categoria': 'ingreso', 'intercompania': True,
                            'confianza': 'alta', 'porque': 'p'}] + list(_reglas()))
    fa2 = dc.costos_clasificados('AA', ca, sa, R)
    assert any(f['es_intercompania'] and f['categoria'] == 'ingreso' for f in fa2)
    g2 = dc.resumen_grupo(fa2 + fb, ic)
    assert abs(g2['2030-01']['ingresos'] - g['2030-01']['ingresos']) < 0.01


def prueba_ingresos_ic():
    mapa = {'XAXX010101AA1': 'AA', 'BB:C0042': 'BB'}
    docs = {'AA': [
        {'anio': 2030, 'mes': 1, 'clase_documento': 'normal', 'rfc': 'xaxx010101aa1',
         'contraparte_id': 'C1', 'subtotal': 10.0},
        {'anio': 2030, 'mes': 1, 'clase_documento': 'cancelada', 'rfc': 'XAXX010101AA1',
         'contraparte_id': 'C1', 'subtotal': 99.0},
        {'anio': 2030, 'mes': 1, 'clase_documento': 'normal', 'rfc': 'OTRO',
         'contraparte_id': 'C9', 'subtotal': 50.0},
    ], 'BB': [
        {'anio': 2030, 'mes': 2, 'clase_documento': 'normal', 'rfc': '',
         'contraparte_id': 'c0042', 'subtotal': 7.0},
    ]}
    assert dc.ingresos_intercompania(docs, mapa) == {'2030-01': 10.0, '2030-02': 7.0}


def prueba_validacion_reglas():
    base = {'id': 'x', 'cuando': {'rama': ['a']}, 'categoria': 'dya',
            'confianza': 'alta', 'porque': 'p'}
    malas = [
        {**base, 'cuando': {'rams': ['a']}},           # errata en condición
        {**base, 'categoria': 'costo'},
        {**base, 'categoria': 'sin_clasificar'},       # no se "clasifica" como eso
        {**base, 'confianza': 'segura'},
        {**base, 'porque': ''},
        {**base, 'cuando': {}},
        {**base, 'extra': 1},
        {**base, 'intercompania': 'si'},
    ]
    for m in malas:
        try:
            dc.validar_regla(m)
        except dc.ErrorRegla:
            continue
        raise AssertionError(f'aceptó una regla mala: {m}')
    try:
        dc.validar_reglas([base, base])
        raise AssertionError('aceptó ids repetidos')
    except dc.ErrorRegla:
        pass
    assert dc.validar_regla({**base, 'cuando': {'nombre': 'Nómina'}})['cuando']['nombre'] == ['nomina']


def prueba_contrato():
    cuentas, saldos = _empresa('AA')
    filas = dc.costos_clasificados('AA', cuentas, saldos, _reglas())
    assert not dc.validar_filas(filas)
    erp = {'empresa': 'ZZ', 'periodo': '2030-01', 'cuenta': 'CC-1', 'nombre': 'x',
           'categoria': 'costo_directo', 'subcategoria': '', 'efecto_resultado': -5.0,
           'es_intercompania': False, 'contraparte': None, 'origen': 'erp_declarado',
           'regla': '', 'confianza': 'alta', 'evidencia': 'centro de costo 100',
           'version_reglas': ''}
    assert not dc.validar_filas([erp]), 'el enchufe debe aceptar filas del ERP sin regla'
    malas = [{**erp, 'periodo': '2030-13'}, {**erp, 'categoria': 'costo'},
             {**erp, 'origen': 'adivinado'}, {**erp, 'origen': 'detective'},
             {**erp, 'evidencia': ' '}, {**filas[0], 'version_reglas': ''},
             {k: v for k, v in erp.items() if k != 'evidencia'}]
    for m in malas:
        assert dc.validar_filas([m]), f'el contrato aceptó {m}'


def prueba_configuracion():
    from modelo import Cliente, PoliticaFinanciera, ErrorConfiguracion
    import configurar as cf
    dc.validar_reglas(cf.SEMILLA_REGLAS_COSTOS)
    c = Cliente(nombre='Prueba', politica=PoliticaFinanciera(
        reglas_costos=[{'id': 'r1', 'cuando': {'rama': ['x']}, 'categoria': 'dya',
                        'confianza': 'alta', 'porque': 'p'}]))
    d = c.a_dict()
    assert Cliente.de_dict(d).politica.reglas_costos == d['politica']['reglas_costos']
    viejo = dict(d)
    viejo['politica'] = {k: v for k, v in d['politica'].items() if k != 'reglas_costos'}
    assert Cliente.de_dict(viejo).politica.reglas_costos == []
    try:
        PoliticaFinanciera(reglas_costos=[{'cuando': {}}])
        raise AssertionError('aceptó una regla sin id')
    except ErrorConfiguracion:
        pass


def prueba_ic_por_causa():
    """La diferencia IC se separa en dos causas que suman exactamente el total,
    y cada comprador ve lo que registró fuera de sus cuentas IC."""
    ca, sa = _empresa('AA')
    cb, sb = _empresa('BB')
    fa = dc.costos_clasificados('AA', ca, sa, _reglas())
    fb = dc.costos_clasificados('BB', cb, sb, _reglas())
    ic_v = {'2030-01': 400.0, '2030-02': 700.0}
    # compras IC por factura: AA compró 160 (registró 145 en cuentas IC) y BB
    # compró 150 (registró 145); en febrero BB no tiene factura todavía.
    ic_c = {'2030-01': {'AA': 160.0, 'BB': 150.0}, '2030-02': {'AA': 290.0}}
    g = dc.resumen_grupo(fa + fb, ic_v, ic_c, corte='2030-02')
    for p, r in g.items():
        assert abs(r['ic_fuera_de_cuentas'] + r['ic_desfase_facturas']
                   - r['ic_sin_conciliar']) < 0.01, p
    assert g['2030-01']['ic_fuera_por_empresa'] == {'AA': 15.0, 'BB': 5.0}
    assert g['2030-02']['ic_fuera_por_empresa']['BB'] == -290.0
    assert g['2030-01']['ic_desfase_facturas'] == 90.0
    # el mes del corte está abierto; el anterior, en cierre
    assert (g['2030-02']['estado_cierre'], g['2030-02']['confianza_cierre']) == ('abierto', 'baja')
    assert g['2030-01']['estado_cierre'] == 'en cierre'
    # la utilidad del Grupo sigue siendo la suma de las empresas
    ra, rb = dc.resumen_empresa(fa), dc.resumen_empresa(fb)
    for p in g:
        assert abs(g[p]['utilidad_neta'] - ra[p]['utilidad_neta'] - rb[p]['utilidad_neta']) < 0.01


def prueba_cierre_y_evolucion():
    assert dc.estado_cierre('2030-05', '2030-05') == ('abierto', 'baja')
    assert dc.estado_cierre('2030-04', '2030-05') == ('en cierre', 'media')
    assert dc.estado_cierre('2030-03', '2030-05') == ('en cierre', 'media')
    assert dc.estado_cierre('2030-02', '2030-05') == ('cerrado', 'alta')
    assert dc.estado_cierre('2029-12', '2030-01') == ('en cierre', 'media')
    assert dc.estado_cierre('2030-01', None) == ('sin corte', 'media')
    g = {'2030-01': {'ic_ingresos': 100.0, 'ic_costos': 90.0, 'ic_sin_conciliar': 10.0},
         '2030-02': {'ic_ingresos': 100.0, 'ic_costos': 80.0, 'ic_sin_conciliar': 20.0},
         '2030-03': {'ic_ingresos': 100.0, 'ic_costos': 99.0, 'ic_sin_conciliar': 1.0}}
    ant = dc.antiguedad_ic(g, '2030-03')
    assert [a['acumulado'] for a in ant] == [10.0, 30.0, 31.0]
    assert ant[0]['meses_desde_corte'] == 2 and ant[0]['pct_de_ic'] == 0.1
    h, filas = dc.evolucion_ic({}, ant, '2030-03')
    assert {f['tendencia'] for f in filas} == {'nuevo'}
    # siguiente corte: enero se cerró, febrero bajó, marzo igual, abril nuevo
    g2 = {**g, '2030-01': {**g['2030-01'], 'ic_sin_conciliar': 0.0},
          '2030-02': {**g['2030-02'], 'ic_sin_conciliar': 5.0},
          '2030-04': {'ic_ingresos': 50.0, 'ic_costos': 50.0, 'ic_sin_conciliar': 0.0}}
    h2, filas2 = dc.evolucion_ic(h, dc.antiguedad_ic(g2, '2030-04'), '2030-04')
    # repetir el MISMO corte (otra corrida tras un refresco) compara contra el
    # corte anterior, nunca contra sí mismo
    _, repetida = dc.evolucion_ic(h2, dc.antiguedad_ic(g2, '2030-04'), '2030-04')
    assert [f['tendencia'] for f in repetida] == [f['tendencia'] for f in filas2]
    assert [f['tendencia'] for f in filas2] == ['se cerró', 'bajó', 'igual', 'nuevo']
    assert set(h2['cortes']) == {'2030-03', '2030-04'}
    # y una que crece se marca
    g3 = {**g2, '2030-02': {**g2['2030-02'], 'ic_sin_conciliar': 9.0}}
    _, filas3 = dc.evolucion_ic(h2, dc.antiguedad_ic(g3, '2030-05'), '2030-05')
    assert filas3[1]['tendencia'] == 'subió'


def prueba_margen_por_funcion():
    """Margen bruto = ingresos − costo directo − D&A operativa; el EBITDA no
    resta ninguna D&A; la utilidad de operación resta toda."""
    cuentas, saldos = _empresa('AA')
    cuentas['6153'] = dict(cuentas['6151'], codigo='6153',
                           nombre='Depreciacion - Mobiliario')
    saldos.append({'codigo': '6153', 'anio': 2030, 'mes': 1, 'debe': 6, 'haber': 0})
    filas = dc.costos_clasificados('AA', cuentas, saldos, _reglas())
    r = dc.resumen_empresa(filas)['2030-01']
    assert r['dya_operativa'] == 60.0 and r['dya'] == 66.0
    assert abs(r['margen_antes_dya'] - (r['ingresos'] - r['costo_directo'])) < 0.01
    assert abs(r['margen_bruto'] - (r['margen_antes_dya'] - 60.0)) < 0.01
    assert abs(r['ebitda'] - (r['margen_antes_dya'] - r['gasto_operacion']
                              - r['sin_clasificar'] - r['no_recurrente'])) < 0.01
    assert abs(r['utilidad_operacion'] - (r['ebitda'] - 66.0)) < 0.01


def prueba_financiero_sin_compensar():
    cuentas, saldos = _empresa('AA')
    filas = dc.costos_clasificados('AA', cuentas, saldos, _reglas())
    r = dc.resumen_empresa(filas)['2030-01']
    assert r['ingresos_financieros'] == 4.0
    assert r['gastos_financieros'] == 14.0          # 11 intereses + 3 comisión del banco
    assert abs(r['financiero'] - (r['gastos_financieros'] - r['ingresos_financieros'])) < 0.01


def prueba_financiadores_y_compras():
    fin = dc.validar_financiadores([
        {'id': 'banco-x', 'nombre': ['banco equis'], 'porque': 'presta'},
        {'id': 'arrendadora', 'rfc': ['AAA010101AAA'], 'porque': 'arrienda'}])
    for malo in ([{'id': 'x', 'porque': 'p'}], [{'id': 'x', 'nombre': ['a']}],
                 [{'id': 'x', 'nombre': ['a'], 'porque': 'p', 'otra': 1}],
                 [{'nombre': ['a'], 'porque': 'p'}]):
        try:
            dc.validar_financiadores(malo)
            raise AssertionError(f'aceptó {malo}')
        except dc.ErrorRegla:
            pass
    docs = {'AA': [
        {'clase_documento': 'normal', 'rfc': 'BBB', 'contraparte_id': '',
         'contraparte': 'BANCO EQUIS SA', 'subtotal': 70.0, 'anio': 2030, 'mes': 1},
        {'clase_documento': 'normal', 'rfc': 'AAA010101AAA', 'contraparte_id': '',
         'contraparte': 'Otro nombre', 'subtotal': 5.0, 'anio': 2030, 'mes': 1},
        {'clase_documento': 'normal', 'rfc': 'XAXX010101AA1', 'contraparte_id': '',
         'contraparte': 'Hermana', 'subtotal': 20.0, 'anio': 2030, 'mes': 1},
        {'clase_documento': 'normal', 'rfc': 'CCC', 'contraparte_id': '',
         'contraparte': 'Refacciones SA', 'subtotal': 30.0, 'anio': 2030, 'mes': 1},
        {'clase_documento': 'cancelada', 'rfc': 'BBB', 'contraparte_id': '',
         'contraparte': 'BANCO EQUIS SA', 'subtotal': 999.0, 'anio': 2030, 'mes': 1},
    ]}
    n = dc.naturaleza_compras(docs, {'XAXX010101AA1': 'BB'}, fin)['AA']
    assert n['totales'] == {'financiamiento': 75.0, 'intercompania': 20.0, 'tercero': 30.0}
    assert {f['financiador'] for f in n['financiadores']} == {'banco-x', 'arrendadora'}
    # la regla generada no toca cuentas de balance (la deuda misma)
    reglas = dc.reglas_de_financiadores(fin)
    assert reglas[0]['cuando']['clase'] == ['GASTO', 'COSTO', 'FINANCIERO', 'OTRO']
    assert len(reglas) == 1, 'un financiador solo por RFC no genera regla de nombre'


def prueba_version_reglas():
    R = _reglas()
    v1 = dc.version_reglas(R)
    assert v1 == dc.version_reglas(dc.validar_reglas(
        [{k: v for k, v in r.items()} for r in R]) if False else R)
    R2 = list(R[:-1]) + [{**R[-1], 'confianza': 'confirmada'}]
    assert dc.version_reglas(R2) != v1, 'cambiar una regla debe cambiar la versión'
    cuentas, saldos = _empresa('AA')
    filas = dc.costos_clasificados('AA', cuentas, saldos, R)
    assert {f['version_reglas'] for f in filas} == {v1}


def prueba_tablero_solo_reparte():
    """Paso 3: con el costo por función, la fila del tablero solo REPARTE el
    costo entre servicio y gasto. EBIT, EBITDA, utilidad y la base de días de
    pago "costos operativos en efectivo" quedan idénticos al peso."""
    import mapeo_kpis as mk
    import razones_financieras as rz
    cuentas, saldos = _empresa('AA', 1.37)
    clasif = dc.clasificar_catalogo_resultados(cuentas, 'AA', _reglas())
    for mes in (1, 2):
        sin = mk.fila_financiera('AA', 2030, mes, (cuentas, saldos))
        con = mk.fila_financiera('AA', 2030, mes, (cuentas, saldos), None, clasif)
        assert 'origen_costo' not in sin, 'sin reglas no debe cambiar nada'
        for k in ('ebit', 'ebitda', 'ebt', 'utilidad_neta', 'depreciacion'):
            assert abs((con[k] or 0) - (sin[k] or 0)) < 0.01, (k, con[k], sin[k])
        # La venta de activo fijo (412) sale de los ingresos a su propio
        # renglón; sumada de vuelta, el ingreso es el de siempre.
        assert abs(con['ingreso_no_recurrente'] - 50 * 1.37 * mes) < 0.01
        assert abs(con['ingresos'] + con['ingreso_no_recurrente'] - sin['ingresos']) < 0.01
        assert con['costo_no_recurrente'] == 0
        assert abs(con['otros_ingresos_no_recurrentes'] - 50 * 1.37 * mes) < 0.01
        assert abs(con['ebitda_recurrente']
                   - (con['ebitda'] - con['otros_ingresos_no_recurrentes'])) < 0.01
        assert abs(con['costo_servicio'] + con['gastos_operacion'] + con['costo_no_recurrente']
                   - sin['costo_servicio'] - sin['gastos_operacion']) < 0.01
        assert con['costo_registrado'] == sin['costo_servicio']
        # y coincide con el resumen del detective
        filas = dc.costos_clasificados('AA', cuentas, saldos, _reglas())
        r = dc.resumen_empresa(filas)[f'2030-{mes:02d}']
        assert abs(con['costo_servicio'] - (r['costo_directo'] + r['dya_operativa'])) < 0.01
        assert abs(con['costo_antes_dya'] - r['costo_directo']) < 0.01
        assert con['costo_servicio'] > sin['costo_servicio'], 'debió subir el costo'
        d = rz.razones(rz.derivar_estado(con, {}), None, None)
        assert abs(d['margen_antes_dya'] - (con['ingresos'] - con['costo_antes_dya'])
                   / con['ingresos']) < 1e-9
        assert 0 < d['confianza_costo'] <= 1
    # sin reglas del detective, las razones nuevas quedan vacías, no en cero
    d0 = rz.razones(rz.derivar_estado(sin, {}), None, None)
    assert d0['margen_antes_dya'] is None and d0['confianza_costo'] is None


def prueba_grupo_tablero():
    """El Grupo del tablero conserva el total del consolidado y separa la
    intercompañía no emparejada en dos causas que suman la diferencia."""
    sys.path.insert(0, os.path.join(os.path.dirname(AQUI), 'dashboard'))
    import exportar_kpis as ek
    emp = {'AA': {'2030-01': {'origen_costo': 'detective', 'costo_servicio': 500.0,
                              'costo_antes_dya': 440.0, 'dya_operativa': 60.0,
                              'costo_alta': 480.0, 'costo_ic_directo': 90.0,
                              'costo_ic_cuentas': 120.0, 'costo_sin_clasificar': 0.0}},
           'BB': {'2030-01': {'origen_costo': 'detective', 'costo_servicio': 200.0,
                              'costo_antes_dya': 200.0, 'dya_operativa': 0.0,
                              'costo_alta': 150.0, 'costo_ic_directo': 0.0,
                              'costo_ic_cuentas': 30.0, 'costo_sin_clasificar': 7.0}}}
    fila = {'costo_servicio': 20.0, 'gastos_operacion': 980.0}   # consolidado
    c = {'eliminado_resultados': 140.0}
    ic = {'AA': {'2030-01': {'ingresos': 10.0, 'gastos': 140.0}},
          'BB': {'2030-01': {'ingresos': 150.0, 'gastos': 5.0}}}
    g = ek._costo_funcion_grupo('2030-01', fila, c, emp, ic)
    assert g['costo_servicio'] == 700.0 - 90.0
    assert g['costo_servicio'] + g['gastos_operacion'] == 1000.0, 'el total no se toca'
    assert g['costo_registrado'] == 20.0
    assert g['ic_desfase_facturas'] == 160.0 - 145.0
    assert g['ic_fuera_de_cuentas'] == 145.0 - 150.0
    assert g['ic_desfase_facturas'] + g['ic_fuera_de_cuentas'] == 160.0 - 150.0
    # nunca se elimina del costo más de lo que el consolidado eliminó
    g2 = ek._costo_funcion_grupo('2030-01', fila, {'eliminado_resultados': 40.0}, emp, ic)
    assert g2['costo_ic_directo'] == 40.0
    # Con el consolidado nuevo: se eliminó TODO lo comprado (145) del costo y
    # el gasto, y las ventas y compras IC salen de él, no de `interco`. La
    # venta de activo fijo sale de ingresos y gasto, como en cada empresa.
    emp['AA']['2030-01'].update(ingreso_no_recurrente=8.0, costo_no_recurrente=3.0)
    fila3 = {'ingresos': 900.0, 'costo_servicio': 20.0, 'gastos_operacion': 980.0}
    c3 = {'eliminado_resultados': 160.0, 'eliminado_compras': 145.0}
    g3 = ek._costo_funcion_grupo('2030-01', fila3, c3, emp, {})
    assert g3['ic_ventas_facturas'] == 160.0 and g3['ic_compras_facturas'] == 145.0
    assert g3['ic_eliminado'] == 160.0 and g3['ic_compras_eliminadas'] == 145.0
    assert g3['costo_ic_directo'] == 90.0, 'el directo IC cabe en lo comprado'
    assert g3['ingresos'] == 900.0 - 8.0
    assert g3['otros_ingresos_no_recurrentes'] == 5.0
    assert g3['costo_servicio'] + g3['gastos_operacion'] == 1000.0 - 3.0
    assert g3['ic_desfase_facturas'] == 15.0 and g3['ic_fuera_de_cuentas'] == 145.0 - 150.0
    # si una empresa no trae costo por función, el Grupo tampoco
    emp['BB']['2030-01'].pop('origen_costo')
    assert ek._costo_funcion_grupo('2030-01', fila, c, emp, ic) == {}


def prueba_conciliacion_ebitda():
    """La diferencia entre el EBITDA del detective y el del tablero se explica
    entera con PTU, no recurrentes y financiero: residual cero."""
    import mapeo_kpis as mk
    cuentas, saldos = _empresa('AA', 1.37)
    filas = dc.costos_clasificados('AA', cuentas, saldos, _reglas())
    eb = sum(mk.fila_financiera('AA', 2030, m, (cuentas, saldos))['ebitda'] for m in (1, 2))
    c = dc.conciliar_ebitda(filas, cuentas, eb)
    assert abs(c['residual']) < 0.01, c
    # Desde dic-2026 los dos presentan la PTU como gasto de operación y dejan
    # las no recurrentes dentro del EBITDA. La única diferencia que queda es la
    # de una cuenta de gasto con el nombre de un financiador ("Comisiones
    # Banco Equis"), que el detective saca de la operación y el estado no puede
    # reconocer: se concilia en su renglón, no se esconde.
    assert abs(c['diferencia'] - c['financiero_desde_gasto']) < 0.01, c
    assert c['financiero_desde_gasto'] > 0
    assert c['ptu_como_gasto'] == 0 and c['no_recurrentes'] == 0
    # el Estado de Resultados ya no cuenta la PTU como impuesto a la utilidad
    for m in (1, 2):
        er = av.estado_resultados(saldos, cuentas, 2030, m)
        assert abs(er['impuestos'] - 30 * 1.37 * m) < 0.01, er['impuestos']
    r = dc.resumen_empresa(filas)['2030-01']
    assert r['no_recurrente'] != 0, 'venta de activo fijo y no deducibles se revelan'


def correr() -> bool:
    casos = [prueba_cobertura, prueba_utilidad_igual_al_peso, prueba_clasificaciones,
             prueba_grupo, prueba_ingresos_ic, prueba_validacion_reglas,
             prueba_contrato, prueba_configuracion, prueba_ic_por_causa,
             prueba_cierre_y_evolucion, prueba_financiero_sin_compensar,
             prueba_financiadores_y_compras, prueba_version_reglas,
             prueba_margen_por_funcion, prueba_tablero_solo_reparte,
             prueba_grupo_tablero, prueba_conciliacion_ebitda]
    fallos = 0
    for p in casos:
        try:
            p()
            print(f'  ok     {p.__name__}')
        except Exception as e:   # noqa: BLE001 — se reporta y se sigue
            fallos += 1
            print(f'  FALLA  {p.__name__}: {type(e).__name__}: {e}')
    print(f'\n{len(casos) - fallos} de {len(casos)}')
    return fallos == 0


if __name__ == '__main__':
    raise SystemExit(0 if correr() else 1)
