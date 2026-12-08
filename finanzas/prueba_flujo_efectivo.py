"""
Pruebas del estado de flujo de efectivo — SOLO DATOS SINTÉTICOS.

    python finanzas/prueba_flujo_efectivo.py

Lo que tiene que cumplirse:
  · cada cuenta de balance cae en un solo renglón, con la precedencia escrita;
  · con pólizas que cuadran, las secciones suman el Δ efectivo y no sobra nada;
    una póliza a la que le falta un lado deja residuo;
  · la operación de un mes es la caja que de verdad entró por operar;
  · la revaluación de la deuda en dólares pasa de financiamiento a operación,
    sin pasar de lo registrado ni ir en sentido contrario;
  · el tipo de cambio de cierre ignora facturas capturadas tarde;
  · el Grupo suma a sus empresas y los préstamos entre ellas se anulan;
  · el flujo libre (de la empresa y al accionista) sale del estado, y es la
    única definición que usan las razones.
"""
import json
import os
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
for p in (AQUI, os.path.join(AQUI, 'erp'), os.path.join(AQUI, 'configuracion')):
    sys.path.insert(0, p)
import flujo_efectivo as fe                                         # noqa: E402
from erp.clasificador_cuentas import clasificar_catalogo           # noqa: E402


def _c(codigo, nombre, padre='', acum=False):
    return {'codigo': codigo, 'nombre': nombre, 'cuenta_padre': padre, 'es_acumulativa': acum}


CATALOGO = [
    _c('1', 'Activos', acum=True), _c('11', 'Activo Circulante', '1', True),
    _c('111', 'Caja y Bancos', '11', True), _c('1111', 'Banco Uno MXP', '111'),
    _c('1112', 'Compensación ISR Ret por Bancos', '111'),
    _c('112', 'Cuentas por Cobrar', '11', True), _c('1121', 'Clientes Nacionales', '112'),
    _c('113', 'Deudores Diversos', '11', True), _c('1131', 'Beta Dos Transportes', '113'),
    _c('1132', 'Casa de Bolsa Ejemplo', '113'), _c('1133', 'Gastos por Comprobar', '113'),
    _c('1135', 'Banco Ejemplo', '113'), _c('1136', 'Credilinea Banco en Garantia', '113'),
    _c('1134', 'Cosa Rara', '11'),
    _c('114', 'Impuestos por Recuperar', '11', True), _c('1141', 'IVA Acreditable 16%', '114'),
    _c('115', 'Obras en Proceso', '11', True), _c('1151', 'Nave Norte', '115', True),
    _c('11511', 'Cimentacion', '1151'),
    _c('116', 'Impuestos por Compensar', '11', True), _c('1161', 'Pago de lo Indebido', '116'),
    _c('19', 'Activo Diferido', '1', True), _c('191', 'Programas de Computo', '19'),
    _c('192', 'Amortizacion de Programas de Computo', '19'),
    _c('12', 'Activo Fijo', '1', True), _c('121', 'Equipo de Transporte', '12'),
    _c('122', 'Depreciacion Acumulada', '12'),
    _c('2', 'Pasivos', acum=True), _c('21', 'Pasivo Corto Plazo', '2', True),
    _c('211', 'Proveedores Nacionales', '21'),
    _c('212', 'Acreedores Diversos', '21', True), _c('2121', 'Beta Dos Transportes', '212'),
    _c('213', 'ISR Retenido por Bancos', '21'), _c('2122', 'Banco Ejemplo', '212'),
    _c('214', 'Banco Uno Cheques en Transito', '21'), _c('215', 'Sobregiro Bancos', '21'),
    _c('25', 'Otros Pasivos a Largo Plazo', '2', True), _c('251', 'Credilinea Banco USD', '25'),
    _c('252', 'Credilinea Banco MXP', '25'),
    _c('3', 'Capital Contable', acum=True), _c('31', 'Capital Social', '3'),
    _c('4', 'Ingresos', acum=True), _c('41', 'Servicios', '4'),
    _c('6', 'Gastos', acum=True), _c('61', 'Gastos de Operacion', '6'),
    _c('62', 'Depreciacion Equipo de Transporte', '6'),
    _c('63', 'Recargos e Intereses SAT', '6'),
    _c('7', 'Financieros', acum=True), _c('71', 'Perdida por Tipo de Cambio', '7'),
    _c('73', 'Intereses Pagados', '7'), _c('74', 'Intereses Cobrados', '7'),
    _c('75', 'Intereses Moratorios', '7'),
]


def _cuentas():
    cs, _ = clasificar_catalogo([dict(c) for c in CATALOGO], 'AA')
    return {c['codigo']: c for c in cs}


def _movs(polizas, empresa='AA'):
    """[(periodo, {cuenta: debe−haber})] → saldos mensuales con saldo final."""
    acum, saldos = {}, []
    for p, asientos in polizas:
        a, m = map(int, p.split('-'))
        for c, v in asientos.items():
            ini = acum.get(c, 0.0)
            acum[c] = ini + v
            saldos.append({'codigo': c, 'anio': a, 'mes': m, 'empresa': empresa,
                           'debe': max(v, 0.0), 'haber': max(-v, 0.0),
                           'saldo_inicial': ini, 'saldo_final': ini + v})
    return saldos


ENERO = {  # cada renglón cuadra
    '1121': 100.0, '41': -100.0,                     # venta a crédito
    '1111': 60.0 + 200.0 - 30.0 - 50.0,              # cobro 60, préstamo 200, gasto 30, equipo 50
    '61': 30.0, '62': 10.0, '122': -10.0,            # gasto en efectivo y depreciación
    '251': -200.0, '121': 50.0,
}
ENERO['1121'] -= 60.0


def prueba_clasificar():
    cu = _cuentas()
    reglas = fe.validar_reglas([{'id': 'r1', 'cuentas': ['1134'], 'renglon': 'tesoreria',
                                 'porque': 'p'}])
    esperado = {'1111': 'efectivo', '1112': 'impuestos', '1121': 'clientes',
                '1131': 'prestamos_grupo', '1132': 'tesoreria', '1133': 'otros_operativos',
                '1134': 'sin_clasificar', '1141': 'impuestos', '121': 'activo_fijo',
                '122': 'dep_acumulada', '211': 'proveedores', '2121': 'prestamos_grupo',
                '213': 'impuestos', '214': 'sin_clasificar', '215': 'sin_clasificar',
                '11511': 'activo_fijo', '1161': 'impuestos', '191': 'activo_fijo',
                '192': 'dep_acumulada',
                '251': 'deuda', '252': 'deuda', '31': 'capital',
                '41': None, '61': None, '111': None}
    for c, r in esperado.items():
        got = fe.clasificar(c, cu, 'AA', {'1131', '2121'})
        assert got == r, (c, got, r)
    assert fe.clasificar('1134', cu, 'AA', set(), reglas) == 'tesoreria'
    # la regla del cliente gana incluso a la de efectivo, y respeta la empresa
    r2 = fe.validar_reglas([{'id': 'r2', 'nombre': ['casa de bolsa'], 'renglon': 'efectivo',
                             'empresas': ['BB'], 'porque': 'p'}])
    assert fe.clasificar('1132', cu, 'AA', set(), r2) == 'tesoreria'
    assert fe.clasificar('1132', cu, 'BB', set(), r2) == 'efectivo'
    assert fe.es_usd('Credito Revolvente Banco USD') and not fe.es_usd('Credilinea MXP')
    for mala in ({'renglon': 'deuda', 'cuentas': ['1'], 'porque': 'p'},
                 {'id': 'x', 'renglon': 'nada', 'cuentas': ['1'], 'porque': 'p'},
                 {'id': 'x', 'renglon': 'deuda', 'porque': 'p'},
                 {'id': 'x', 'renglon': 'deuda', 'cuentas': ['1']}):
        try:
            fe.validar_reglas([mala])
            raise AssertionError(f'aceptó {mala}')
        except fe.ErrorReglaFlujo:
            pass


def prueba_cuadra_y_operacion_es_caja():
    cu = _cuentas()
    est = fe.estado_empresa('AA', cu, _movs([('2030-01', ENERO)]), {'1131', '2121'})
    f = est['2030-01']
    assert f['residuo'] == 0
    assert f['delta_efectivo'] == 180.0
    assert f['utilidad_neta'] == 60.0 and f['dya'] == 10.0
    assert f['clientes'] == -40.0
    assert f['operacion'] == 30.0, 'cobró 60 y pagó 30 en efectivo'
    assert f['inversion'] == -50.0 and f['activo_fijo'] == -50.0
    assert f['financiamiento'] == 200.0 and f['deuda'] == 200.0
    assert f['operacion'] + f['inversion'] + f['financiamiento'] == f['delta_efectivo']
    assert f['efectivo_final'] == 180.0
    # una póliza a la que le falta un lado deja residuo
    roto = dict(ENERO, **{'1111': ENERO['1111'] + 7.0})
    f2 = fe.estado_empresa('AA', cu, _movs([('2030-01', roto)]))['2030-01']
    assert f2['residuo'] == 7.0
    # lo que nadie reconoce se suma en su renglón y se nombra
    con_rara = dict(ENERO, **{'1134': 5.0, '1111': ENERO['1111'] - 5.0})
    f3 = fe.estado_empresa('AA', cu, _movs([('2030-01', con_rara)]))['2030-01']
    assert f3['sin_clasificar'] == -5.0 and f3['cuentas_sin_clasificar'] == ['1134']
    assert f3['residuo'] == 0
    # la depreciación acumulada que se mueve de más (una baja) va al activo fijo
    baja = dict(ENERO, **{'122': -10.0 + 4.0, '121': 50.0 - 4.0})
    f4 = fe.estado_empresa('AA', cu, _movs([('2030-01', baja)]))['2030-01']
    assert f4['dya'] == 10.0 and f4['activo_fijo'] == -50.0 and f4['residuo'] == 0


def prueba_cambiaria_deuda():
    cu = _cuentas()
    tc = {'2030-01': 20.0, '2030-02': 22.0, '2030-03': 24.2, '2030-04': 26.62,
          '2030-05': 23.958}
    reval = {'71': 20.0, '251': -20.0}                    # 10 % sobre 200
    polizas = [('2030-01', ENERO), ('2030-02', reval),
               ('2030-03', {'61': 1.0, '1111': -1.0}),    # TC sube, sin revaluación
               ('2030-04', {'71': 5.0, '251': -5.0}),     # registró menos que lo estimado
               ('2030-05', {'71': 3.0, '251': -3.0})]     # TC baja y registra pérdida
    est = fe.estado_empresa('AA', cu, _movs(polizas), set(), (), tc)
    f = est['2030-02']
    assert f['cambiaria_deuda'] == 20.0 and f['deuda'] == 0.0
    assert f['operacion'] == 0.0 and f['delta_efectivo'] == 0.0 and f['residuo'] == 0
    assert est['2030-03']['cambiaria_deuda'] == 0.0, 'sin revaluación en libros no hay partida'
    assert est['2030-04']['cambiaria_deuda'] == 5.0, 'nunca más de lo registrado'
    assert est['2030-05']['cambiaria_deuda'] == 0.0, 'nunca en sentido contrario'
    assert all(x['residuo'] == 0 for x in est.values())
    # sin tipo de cambio no se estima nada
    sin = fe.estado_empresa('AA', cu, _movs(polizas), set(), (), None)
    assert sin['2030-02']['cambiaria_deuda'] == 0.0 and sin['2030-02']['deuda'] == 20.0
    # deuda en pesos no se revalúa
    mxp = [('2030-01', {'1111': 100.0, '252': -100.0}), ('2030-02', {'71': 10.0, '252': -10.0})]
    assert fe.estado_empresa('AA', cu, _movs(mxp), set(), (), tc)['2030-02']['cambiaria_deuda'] == 0


def prueba_rubros_por_clase():
    """Deuda con costo solo en pasivo y efectivo solo en activo: un mismo nombre
    en los dos lados (la cuenta de banco que abre un acreedor y los créditos que
    deposita ahí) cae en el
    rubro que le toca a cada uno."""
    import mapeo_kpis as mk
    cu = _cuentas()
    assert mk.rubro_de_cuenta('1136', cu) != 'deuda_con_costo', 'un activo no es deuda'
    assert mk.rubro_de_cuenta('252', cu) == 'deuda_con_costo'
    viejos = list(mk._TERMINOS)
    try:
        mk.aplicar_vocabulario_cliente({'deuda_con_costo': ['banco ejemplo'],
                                        'efectivo': ['banco ejemplo']})
        assert mk.rubro_de_cuenta('1135', cu) == 'efectivo', 'la cuenta de banco (activo)'
        assert mk.rubro_de_cuenta('2122', cu) == 'deuda_con_costo', 'los créditos (pasivo)'
    finally:
        mk._TERMINOS = viejos


def prueba_intereses_en_financiamiento():
    cu = _cuentas()
    mes = {'73': 10.0, '74': -4.0, '75': 1.0, '63': 2.0, '1111': -9.0}
    f = fe.estado_empresa('AA', cu, _movs([('2030-01', mes)]))['2030-01']
    assert f['utilidad_neta'] == -9.0
    assert f['mas_intereses'] == 6.0 and f['intereses'] == -6.0
    assert f['operacion'] == -3.0, 'el moratorio y el gasto (no financiero) se quedan'
    assert f['financiamiento'] == -6.0 and f['delta_efectivo'] == -9.0 and f['residuo'] == 0
    # entre empresas: lo que una paga y la otra cobra se anula en el Grupo
    a = fe.estado_empresa('AA', cu, _movs([('2030-01', {'73': 5.0, '1111': -5.0})]))
    b = fe.estado_empresa('BB', cu, _movs([('2030-01', {'74': -5.0, '1111': 5.0})], 'BB'))
    g = fe.estado_grupo({'AA': a, 'BB': b})['2030-01']
    assert a['2030-01']['operacion'] == 0.0 and b['2030-01']['operacion'] == 0.0
    assert g['intereses'] == 0.0 and g['mas_intereses'] == 0.0 and g['residuo'] == 0


def prueba_tipo_de_cambio():
    d = lambda f, r, reg=None, mon='USD': {'fecha': f, 'tipo_cambio': r, 'moneda': mon,   # noqa: E731
                                           'fecha_registro': reg or f}
    docs = [d('2030-01-30', 17.25), d('2030-01-30', 17.25), d('2030-01-30', 17.30),
            d('2030-01-31', 19.72, reg='2030-03-02'),          # capturada tarde
            d('2030-01-31', 99.0, mon='MXP'), d('2030-02-20', 16.0), d('2030-02-27', 17.17),
            d('2030-02-27', 1.0)]
    assert fe.tipos_cambio_facturas(docs) == {'2030-01': 17.25, '2030-02': 17.17}
    # el FIX de Banxico, si está, manda; si no, el de las facturas, y se dice
    viejo = fe.DATOS_ERP
    with tempfile.TemporaryDirectory() as tmp:
        try:
            fe.DATOS_ERP = tmp
            with open(os.path.join(tmp, 'tipos_cambio_banxico.json'), 'w',
                      encoding='utf-8') as fh:
                json.dump({'USD': {'2030-01': 17.9}}, fh)
            info = {}
            assert fe.cargar_tipos_cambio(['AA'], lambda i, t: docs, info) == {'2030-01': 17.9}
            assert info['fuente_tc'] == fe.FUENTE_BANXICO
            os.remove(os.path.join(tmp, 'tipos_cambio_banxico.json'))
            info = {}
            assert fe.cargar_tipos_cambio(['AA'], lambda i, t: docs, info)['2030-02'] == 17.17
            assert info['fuente_tc'] == fe.FUENTE_FACTURAS
        finally:
            fe.DATOS_ERP = viejo
    # el FIX: el último día hábil con dato de cada mes, sin días «N/E»
    import tipo_cambio_banxico as bx
    resp = {'bmx': {'series': [{'idSerie': 'SF43718', 'datos': [
        {'fecha': '30/01/2030', 'dato': '17.2500'}, {'fecha': '31/01/2030', 'dato': '17.3100'},
        {'fecha': '28/02/2030', 'dato': 'N/E'}, {'fecha': '27/02/2030', 'dato': '17,170.0'},
        {'fecha': '03/03/2030', 'dato': '18.0'}]}]}}
    assert bx.cierres_de_mes(resp) == {'2030-01': 17.31, '2030-02': 17170.0, '2030-03': 18.0}
    vistos = {}

    def pedir(url, token):
        vistos['url'], vistos['token'] = url, token
        return resp
    with tempfile.TemporaryDirectory() as tmp:
        sal = os.path.join(tmp, 'x', 'tc.json')
        out = bx.actualizar('secreto', '2030-01-01', '2030-03-31', pedir, sal)
        assert 'SF43718/datos/2030-01-01/2030-03-31' in vistos['url']
        assert vistos['token'] == 'secreto'
        guardado = open(sal, encoding='utf-8').read()
        assert 'secreto' not in guardado, 'el token no se guarda'
        assert json.loads(guardado)['USD'] == out['USD']
        try:
            bx.actualizar('t', '2030-01-01', '2030-01-02',
                          lambda u, t: {'bmx': {'series': [{'datos': []}]}}, sal)
            raise AssertionError('aceptó una respuesta sin datos')
        except ValueError:
            pass


def prueba_grupo():
    cu = _cuentas()
    a = fe.estado_empresa('AA', cu, _movs([('2030-01', {'1131': 100.0, '1111': -100.0,
                                                         '1134': 1.0, '1133': -1.0})]),
                          {'1131', '2121'})
    b = fe.estado_empresa('BB', cu, _movs([('2030-01', {'1111': 100.0, '2121': -100.0})], 'BB'),
                          {'1131', '2121'})
    g = fe.estado_grupo({'AA': a, 'BB': b})['2030-01']
    assert a['2030-01']['prestamos_grupo'] == -100.0 and b['2030-01']['prestamos_grupo'] == 100.0
    assert g['prestamos_grupo'] == 0.0 and g['delta_efectivo'] == 0.0 and g['residuo'] == 0
    assert g['financiamiento'] == 0.0
    assert g['cuentas_sin_clasificar'] == ['1134'], 'el Grupo nombra lo que sus empresas no clasifican'


def prueba_paso_9_y_indicador():
    import verificar_datos as vd
    import razones_financieras as rz
    f = {'operacion': 30.0, 'inversion': -50.0, 'financiamiento': 200.0,
         'delta_efectivo': 180.0, 'residuo': 0.0, 'utilidad_neta': 60.0,
         'cuentas_sin_clasificar': ['1134']}
    fin = {'flujo': {'AA': {'2030-01': dict(f)}, '__CONSOL__': {'2030-01': dict(f)}},
           'resultados': {'AA': {'2030-01': {'neta': 60.0}}},
           'consolidado': {'2030-01': {'resultados': {'neta': 60.0}}}}
    kp = {'clave_grupo': 'G', 'series': {'AA': [{'periodo': '2030-01',
                                                 'flujo_operacion_estado': 30.0}],
                                         'G': [{'periodo': '2030-01',
                                                'flujo_operacion_estado': 30.0}]}}

    def fallos(fin_, kp_):
        vd._fallos.clear()
        vd.revisar_flujo(fin_, kp_)
        return list(vd._fallos)
    try:
        assert fallos(fin, kp) == []
        import copy
        for camino, valor, que in ((('flujo', 'AA', '2030-01', 'residuo'), 3.0, 'cuadra'),
                                   (('flujo', 'AA', '2030-01', 'inversion'), -49.0, 'inversión'),
                                   (('resultados', 'AA', '2030-01', 'neta'), 70.0, 'utilidad'),
                                   (('consolidado', '2030-01', 'resultados', 'neta'), 7.0,
                                    'utilidad')):
            x = copy.deepcopy(fin)
            d = x
            for k in camino[:-1]:
                d = d[k]
            d[camino[-1]] = valor
            fl = fallos(x, kp)
            assert len(fl) == 1 and que in fl[0], (camino, fl)
        k2 = copy.deepcopy(kp)
        k2['series']['G'][0]['flujo_operacion_estado'] = 31.0
        assert len(fallos(fin, k2)) == 1
        del k2['series']['AA'][0]['flujo_operacion_estado']
        assert len(fallos(fin, k2)) == 2, 'sin el dato también es falla'
        assert len(fallos({'flujo': {}}, kp)) == 1, 'sin estado de flujo es falla'
    finally:
        vd._fallos.clear()
    # el exportador pone en cada fila la operación de su mes (el Grupo, la del
    # consolidado); la apertura y los meses sin estado quedan sin ella
    sys.path.insert(0, os.path.join(os.path.dirname(AQUI), 'dashboard'))
    import exportar_kpis as ek
    crudas = {'AA': [{'periodo': '2030-01'}, {'periodo': '2030-02'},
                     {'periodo': '2029-12', 'es_apertura': True}],
              ek.CLAVE_GRUPO: [{'periodo': '2030-01'}]}
    flujo = {'AA': {'2030-01': {'operacion': 30.0}, '2029-12': {'operacion': 9.0}},
             '__CONSOL__': {'2030-01': {'operacion': 77.0}}}
    ek.poner_flujo_operacion(crudas, flujo)
    assert crudas['AA'][0]['flujo_operacion_estado'] == 30.0
    assert 'flujo_operacion_estado' not in crudas['AA'][1]
    assert 'flujo_operacion_estado' not in crudas['AA'][2]
    assert crudas[ek.CLAVE_GRUPO][0]['flujo_operacion_estado'] == 77.0
    assert 'flujo_operacion_estado' in ek.CAMPOS_DERIVADOS, 'si no se exporta, no se ve'
    assert 'flujo_operacion_estado' in ek.FLUJOS_PERIODO
    # el indicador toma la operación del estado, y sin ella queda vacío
    fila = {'ingresos': 100.0, 'ebitda': 50.0, 'impuestos': 5.0, 'flujo_operacion_estado': 33.0}
    assert rz.razones(rz.derivar_estado(dict(fila), {}), None, None)['flujo_operacion'] == 33.0
    fila.pop('flujo_operacion_estado')
    assert rz.razones(rz.derivar_estado(dict(fila), {}), None, None)['flujo_operacion'] is None


def prueba_flujo_libre():
    cu = _cuentas()
    f = fe.estado_empresa('AA', cu, _movs([('2030-01', ENERO)]), {'1131', '2121'})['2030-01']
    # operación 30, activo fijo −50, deuda +200
    assert f['fcf_empresa'] == -20.0, 'FCF = operación + inversión en activo fijo, exacto'
    assert f['fcf_accionista'] == 180.0, 'FCF al accionista = FCF + intereses + deuda + préstamos'
    assert f['residuo'] == 0, 'los renglones de cierre no entran en la suma que cuadra con caja'
    # una compra de activo baja el FCF peso por peso
    compra = dict(ENERO, **{'121': ENERO['121'] + 25.0, '1111': ENERO['1111'] - 25.0})
    g = fe.estado_empresa('AA', cu, _movs([('2030-01', compra)]))['2030-01']
    assert g['fcf_empresa'] == f['fcf_empresa'] - 25.0 and g['residuo'] == 0
    # mover caja a tesorería (casa de bolsa) no cambia el FCF, aunque baje la inversión
    teso = dict(ENERO, **{'1132': 40.0, '1111': ENERO['1111'] - 40.0})
    h = fe.estado_empresa('AA', cu, _movs([('2030-01', teso)]), {'1131', '2121'})['2030-01']
    assert h['tesoreria'] == -40.0 and h['inversion'] == f['inversion'] - 40.0
    assert h['fcf_empresa'] == f['fcf_empresa'] and h['fcf_accionista'] == f['fcf_accionista']
    # los intereses pagados bajan el FCF al accionista, no el de la empresa
    con_int = dict(ENERO, **{'73': 6.0, '1111': ENERO['1111'] - 6.0})
    k = fe.estado_empresa('AA', cu, _movs([('2030-01', con_int)]))['2030-01']
    assert k['fcf_empresa'] == f['fcf_empresa'] and k['fcf_accionista'] == f['fcf_accionista'] - 6.0
    # Grupo: el préstamo de AA a BB está en el FCF al accionista de cada una y
    # se anula en el Grupo; el capital no entra
    a = fe.estado_empresa('AA', cu, _movs([('2030-01', {'1131': 100.0, '1111': -100.0})]),
                          {'1131', '2121'})
    b = fe.estado_empresa('BB', cu, _movs([('2030-01', {'1111': 100.0, '2121': -100.0,
                                                         '31': -10.0, '61': 10.0})], 'BB'),
                          {'1131', '2121'})
    gr = fe.estado_grupo({'AA': a, 'BB': b})['2030-01']
    assert a['2030-01']['fcf_accionista'] == -100.0 and b['2030-01']['fcf_accionista'] == 90.0
    assert b['2030-01']['capital'] == 10.0, 'la aportación entra a caja, pero no al flujo libre'
    assert gr['fcf_empresa'] == -10.0 and gr['fcf_accionista'] == -10.0
    assert gr['prestamos_grupo'] == 0.0


def prueba_fcf_en_razones():
    import razones_financieras as rz
    import entradas_manuales as em
    sys.path.insert(0, os.path.join(os.path.dirname(AQUI), 'dashboard'))
    import exportar_kpis as ek
    # el exportador lleva a cada fila el flujo libre, la inversión y la D&A del estado
    crudas = {'AA': [{'periodo': '2030-01'}, {'periodo': '2030-02'}]}
    flujo = {'AA': {'2030-01': {'operacion': 30.0, 'fcf_empresa': -20.0, 'fcf_accionista': 180.0,
                                'activo_fijo': -50.0, 'dya': 10.0}}}
    ek.poner_flujo_operacion(crudas, flujo)
    assert {k: crudas['AA'][0][k] for k in ek.DEL_ESTADO_FLUJO} == {
        'flujo_operacion_estado': 30.0, 'fcf_estado': -20.0, 'fcf_accionista_estado': 180.0,
        'inversion_af_estado': -50.0, 'dya_estado': 10.0}
    assert not set(ek.DEL_ESTADO_FLUJO) & set(crudas['AA'][1]), 'un mes sin estado no lleva nada'
    for c in ek.DEL_ESTADO_FLUJO:
        assert c in ek.CAMPOS_DERIVADOS and c in ek.FLUJOS_PERIODO, c
    # una sola definición: el FCF es el del estado; sin estado, hueco (no cero)
    base = {'ingresos': 200.0, 'ebitda': 50.0, 'impuestos': 5.0, 'ebit': 40.0,
            'depreciacion': 10.0}
    fila = dict(base, flujo_operacion_estado=40.0, fcf_estado=-20.0, inversion_af_estado=-30.0,
                dya_estado=10.0)
    d = rz.derivar_estado(dict(fila), {'tasa_impositiva': 30})
    r = rz.razones(d, None, None)
    assert d['fcf'] == -20.0 and r['margen_fcf'] == -0.1
    assert r['conversion_flujo'] == 0.8 and r['inversion_dya'] == 3.0
    sin = rz.derivar_estado(dict(base, capex=5.0, delta_capital_trabajo=1.0), {'tasa_impositiva': 30})
    assert sin['fcf'] is None, 'sin estado no hay FCF, ni por la fórmula vieja con capex'
    assert rz.razones(sin, None, None)['margen_fcf'] is None
    assert 'capex' not in em.CAMPOS and 'delta_capital_trabajo' not in em.CAMPOS
    assert not any(g[0] == 'flujo' for g in em.GRUPOS)
    # con EBITDA ≤ 0 o sin D&A los cocientes no se leen
    r0 = rz.razones(rz.derivar_estado(dict(fila, ebitda=-5.0, dya_estado=0.0), {}), None, None)
    assert r0['conversion_flujo'] is None and r0['inversion_dya'] is None
    # doce meses: el margen FCF existe desde el mes 12, y no antes
    filas = [rz.derivar_estado(dict(fila, periodo=f'2030-{m:02d}'), {}) for m in range(1, 13)]
    assert rz.calcular_ttm(filas, 10) is None
    ttm = rz.calcular_ttm(filas, 11)
    r12 = rz.razones(filas[11], filas[10], ttm)
    assert abs(r12['margen_fcf_ttm'] - (-0.1)) < 1e-12
    assert abs(r12['conversion_flujo_ttm'] - 0.8) < 1e-12 and abs(r12['inversion_dya_ttm'] - 3.0) < 1e-12
    # una empresa con un mes sin estado no tiene FCF de doce meses (hueco, no cero)
    filas[5] = rz.derivar_estado(dict(base, periodo='2030-06'), {})
    assert rz.razones(filas[11], filas[10], rz.calcular_ttm(filas, 11))['margen_fcf_ttm'] is None
    for k in ('conversion_flujo', 'inversion_dya', 'margen_fcf'):
        assert k in rz.CATALOGO_KPIS and rz.CATALOGO_KPIS[k]['ttm'] == k + '_ttm'
    # el verificador exige que el FCF de los indicadores sea el del estado
    import verificar_datos as vd
    est = {'operacion': 30.0, 'inversion': -50.0, 'financiamiento': 200.0, 'delta_efectivo': 180.0,
           'residuo': 0.0, 'utilidad_neta': 60.0, 'fcf_empresa': -20.0}
    fin = {'flujo': {'AA': {'2030-01': est}}, 'resultados': {'AA': {'2030-01': {'neta': 60.0}}}}
    kp = {'clave_grupo': 'G', 'series': {'AA': [{'periodo': '2030-01',
                                                 'flujo_operacion_estado': 30.0, 'fcf': -20.0}]}}
    try:
        vd._fallos.clear(); vd.revisar_flujo(fin, kp)
        assert vd._fallos == [], vd._fallos
        kp['series']['AA'][0]['fcf'] = -19.0
        vd._fallos.clear(); vd.revisar_flujo(fin, kp)
        assert len(vd._fallos) == 1 and 'flujo libre' in vd._fallos[0], vd._fallos
    finally:
        vd._fallos.clear()


ARNES_TITULAR = r"""
const KP = {empresa: 'G', periodo: '2030-11', base: 'mes'};
const KPIS = {series: {G: [
  {periodo: '2030-09', ingresos: 9, ebitda: 3, utilidad_neta: 1, r: {deuda_neta_ebitda: 1.5, spread_roic_wacc: 0.01}},
  {periodo: '2030-10', ingresos: 10, ebitda: 4, utilidad_neta: 2, r: {deuda_neta_ebitda: 2.25, spread_roic_wacc: 0.02}},
  {periodo: '2030-11', ingresos: 11, ebitda: 5, utilidad_neta: 3, mes_incompleto: true,
   r: {deuda_neta_ebitda: 3.03, spread_roic_wacc: 0.09}}]}};
const kpSerie = c => KPIS.series[c] || [];
const kpFila = (c, p) => kpSerie(c).find(f => f.periodo === p) || null;
const kpTTM = () => null;
const kpCat = k => ({deuda_neta_ebitda: {saldo: true}, spread_roic_wacc: {saldo: true}})[k] || {};
const kpValor = (f, k) => (f.r || {})[k];
const kpFmt = (k, v) => k + '=' + v;
const fzMoneda = v => 'M' + v;
const ajEsc = s => String(s);
const t = (k, v) => k + (v ? JSON.stringify(v) : '');
const NODOS = {};
const document = {getElementById: id => NODOS[id] || (NODOS[id] = {innerHTML: ''})};
__JS__
kpHeroPintar();
const incompleto = NODOS.kpHero.innerHTML;
KP.periodo = '2030-10';
kpHeroPintar();
console.log(JSON.stringify({incompleto, completo: NODOS.kpHero.innerHTML}));
"""


def prueba_titular_mes_completo():
    """La tarjeta de Dirección: con el mes más reciente incompleto, los
    titulares de balance salen del último mes completo y lo dicen; los de
    flujo siguen siendo los del mes elegido."""
    import shutil
    import subprocess
    node = shutil.which('node')
    assert node, 'hace falta node para probar el JavaScript de la tarjeta'
    s = open(os.path.join(os.path.dirname(AQUI), 'dashboard', 'plantilla.html'),
             encoding='utf-8').read()
    js = s[s.index('function kpMesCompleto('):s.index('function kpSemPintar(')]
    with tempfile.TemporaryDirectory() as tmp:
        ruta = os.path.join(tmp, 'a.js')
        with open(ruta, 'w', encoding='utf-8') as fh:
            fh.write(ARNES_TITULAR.replace('__JS__', js))
        r = subprocess.run([node, ruta], capture_output=True, text=True, encoding='utf-8',
                           timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    inc, comp = out['incompleto'], out['completo']
    assert 'deuda_neta_ebitda=2.25' in inc and 'spread_roic_wacc=0.02' in inc, inc
    assert 'deuda_neta_ebitda=3.03' not in inc
    assert inc.count('kp.titular.mes{"m":"2030-10","p":"2030-11"}') == 2, 'el mes se dice'
    assert 'M11' in inc and 'M5' in inc, 'ingresos y EBITDA siguen siendo del mes elegido'
    assert 'deuda_neta_ebitda=2.25' in comp and 'kp.titular.mes' not in comp


def correr():
    casos = [prueba_clasificar, prueba_cuadra_y_operacion_es_caja, prueba_cambiaria_deuda,
             prueba_tipo_de_cambio, prueba_grupo, prueba_paso_9_y_indicador,
             prueba_intereses_en_financiamiento, prueba_titular_mes_completo,
             prueba_flujo_libre, prueba_fcf_en_razones, prueba_rubros_por_clase]
    fallos = 0
    for p in casos:
        try:
            p()
            print(f'  ok     {p.__name__}')
        except Exception as e:   # noqa: BLE001
            fallos += 1
            print(f'  FALLA  {p.__name__}: {type(e).__name__}: {e}')
    print(f'\n{len(casos) - fallos} de {len(casos)}')
    return fallos == 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(0 if correr() else 1)
