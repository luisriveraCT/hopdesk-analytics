"""
Pruebas del cuadre intercompañía y de los intereses cobrados — SOLO DATOS
SINTÉTICOS.

    python finanzas/prueba_cuadre_intercompania.py

Lo que tiene que cumplirse:
  · solo cuentan facturas normales, no canceladas, entre dos empresas del grupo;
  · cada compra encuentra su venta por la referencia, el folio o el número
    final; si no, por importe y fecha cercana; cada factura se usa una vez;
  · las partidas de un mes suman exactamente su diferencia;
  · fuera de tolerancia es falla aunque esté explicada; dos meses seguidos
    que se compensan son desfase, también en el borde de la ventana;
  · una falla registrada como conocida no cuenta; con otra diferencia, sí;
  · las facturas sin par van a la lista para Contabilidad;
  · los intereses cobrados se reconocen por nombre y se suman por mes.
"""
import os
import random
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
for p in (AQUI, os.path.join(AQUI, 'erp'), os.path.join(AQUI, 'configuracion')):
    sys.path.insert(0, p)
import cuadre_intercompania as ci                       # noqa: E402

MAPA = {'AAA010101AA1': 'AA', 'BBB020202BB2': 'BB', 'CC:P900': 'BB'}


def fac(ini, tipo, folio, fecha, subtotal, rfc=None, ref='', clase='normal',
        cancelada=False, cc='', registro=None):
    a, m = int(fecha[:4]), int(fecha[5:7])
    return {'empresa': ini, 'tipo': tipo, 'folio': folio, 'fecha': fecha, 'anio': a,
            'mes': m, 'rfc': rfc or '', 'contraparte_id': cc, 'referencia': ref,
            'subtotal': subtotal, 'clase_documento': clase, 'cancelada': cancelada,
            'fecha_registro': registro or fecha}


def F(lado, folio, fecha, sub, ref=''):
    """Factura ya normalizada de la pareja AA→BB."""
    return {'lado': lado, 'vendedor': 'AA', 'comprador': 'BB',
            'periodo': fecha[:7], 'fecha': fecha, 'folio': folio, 'ref': ref,
            'subtotal': sub, 'registro': fecha}


def prueba_tolerancia_y_llaves():
    assert ci.tolerancia(1_000, 0) == 50_000
    assert ci.tolerancia(10_000_000, 9_000_000) == 100_000
    assert ci.tolerancia(-10_000_000, 0) == 100_000
    assert ci.llave_ref('fee 1009-0951') == 'FEE10090951'
    assert ci.llave_ref(None) == ''
    assert ci.numero_final('A 0350') == '350'
    assert ci.numero_final('T-12 B 7') == '7'
    assert ci.numero_final('000') == '0'
    assert ci.numero_final('sin numero') == ''


def prueba_facturas_ic():
    docs = {
        ('AA', 'venta'): [
            fac('AA', 'venta', 1, '2030-01-10', 100, rfc='bbb020202bb2 '),
            fac('AA', 'venta', 2, '2030-01-11', 999, rfc='XXX'),             # tercero
            fac('AA', 'venta', 3, '2030-01-12', 50, rfc='BBB020202BB2', cancelada=True),
            fac('AA', 'venta', 4, '2030-01-12', 50, rfc='BBB020202BB2',
                clase='documento_de_cancelacion'),
            fac('AA', 'venta', 5, '2030-01-12', 70, rfc='AAA010101AA1'),     # a sí misma
        ],
        ('CC', 'compra'): [fac('CC', 'compra', 9, '2030-02-01', 30, cc='p900')],
        ('BB', 'compra'): [fac('BB', 'compra', 7, '2030-01-15', 100, rfc='AAA010101AA1',
                               ref='1')],
    }
    fs = ci.facturas_ic(docs, MAPA)
    lados = sorted((f['lado'], f['vendedor'], f['comprador'], f['folio']) for f in fs)
    assert lados == [('compra', 'AA', 'BB', 7), ('compra', 'BB', 'CC', 9),
                     ('venta', 'AA', 'BB', 1)], lados
    v = next(f for f in fs if f['lado'] == 'venta')
    assert v['periodo'] == '2030-01' and v['subtotal'] == 100


def prueba_emparejar():
    vs = [F('venta', 10, '2030-01-31', 500, 'FEE10'),
          F('venta', 11, '2030-01-31', 300, 'FEE11'),
          F('venta', 12, '2030-02-10', 200, '12'),
          F('venta', 13, '2030-03-05', 900, ''),
          F('venta', 14, '2030-03-05', 900, ''),
          F('venta', 15, '2030-05-01', 77, '')]
    cs = [F('compra', 1, '2030-01-15', 500, 'fee-10'),     # por referencia
          F('compra', 2, '2030-02-01', 300, '11'),          # por folio
          F('compra', 3, '2030-02-11', 200, 'A 0012'),      # por número final
          F('compra', 4, '2030-03-20', 900, ''),            # por importe
          F('compra', 5, '2030-07-01', 77, ''),             # importe, pero lejos
          F('compra', 6, '2030-01-15', 40, 'NADA')]
    par, sv, sc = ci.emparejar(vs, cs)
    como = {(v['folio'], c['folio']): k for v, c, k in par}
    assert como[(10, 1)] == 'folio' and como[(11, 2)] == 'folio'
    assert como[(12, 3)] == 'folio'
    assert sum(1 for v, c, k in par if c['folio'] == 4 and k == 'importe') == 1
    assert {v['folio'] for v in sv} == {13, 14, 15} - {
        v['folio'] for v, c, _ in par if c['folio'] == 4}
    assert {c['folio'] for c in sc} == {5, 6}
    # con dos candidatas por folio gana la del mismo importe, y nadie se usa dos veces
    vs2 = [F('venta', 20, '2030-01-01', 100, 'X1'), F('venta', 21, '2030-01-02', 250, 'X1')]
    cs2 = [F('compra', 1, '2030-01-05', 250, 'X1'), F('compra', 2, '2030-01-05', 100, 'X1'),
           F('compra', 3, '2030-01-05', 100, 'X1')]
    par, sv, sc = ci.emparejar(vs2, cs2)
    assert {(v['folio'], c['folio']) for v, c, _ in par} == {(21, 1), (20, 2)}
    assert [c['folio'] for c in sc] == [3] and sv == []
    # a la misma distancia de días, por importe gana la más cercana
    vs3 = [F('venta', 30, '2030-01-01', 10, ''), F('venta', 31, '2030-01-20', 10, '')]
    par, _, _ = ci.emparejar(vs3, [F('compra', 1, '2030-01-18', 10, '')])
    assert par[0][0]['folio'] == 31


def prueba_partidas_suman_la_diferencia():
    rnd = random.Random(7)
    vs, cs = [], []
    for i in range(300):
        m = rnd.randint(1, 12)
        f = f'2030-{m:02d}-{rnd.randint(1, 28):02d}'
        imp = float(rnd.choice([100, 250, 828000, rnd.randint(1, 10 ** 6)]))
        vs.append(F('venta', 1000 + i, f, imp, f'R{i}'))
        r = rnd.random()
        if r < 0.6:
            cs.append(F('compra', i, f, imp, f'R{i}'))
        elif r < 0.75:
            m2 = rnd.randint(1, 12)
            cs.append(F('compra', i, f'2030-{m2:02d}-15', imp, f'R{i}'))
        elif r < 0.85:
            cs.append(F('compra', i, f, imp + rnd.randint(1, 999), f'R{i}'))
        elif r < 0.9:
            cs.append(F('compra', i, f, imp, ''))
    for i in range(20):
        cs.append(F('compra', 5000 + i, f'2030-{rnd.randint(1, 12):02d}-03',
                    float(rnd.randint(1, 10 ** 5)), f'Z{i}'))
    par, sv, sc = ci.emparejar(vs, cs)
    assert len(par) + len(sc) == len(cs) and len(par) + len(sv) == len(vs)
    exp = ci.partidas(par, sv, sc)
    for m in range(1, 13):
        p = f'2030-{m:02d}'
        dif = (sum(v['subtotal'] for v in vs if v['periodo'] == p)
               - sum(c['subtotal'] for c in cs if c['periodo'] == p))
        assert abs(sum(x['importe'] for x in exp.get(p, [])) - dif) < 0.01, p
    tipos = {x['tipo'] for xs in exp.values() for x in xs}
    assert tipos == {'otra_fecha', 'venta_sin_compra', 'compra_sin_venta', 'otro_importe'}


def _caso():
    return [
        # 2030-01: cuadra al peso
        F('venta', 1, '2030-01-10', 1_000_000, 'A1'), F('compra', 1, '2030-01-12', 1_000_000, 'A1'),
        # 2030-02: diferencia dentro de tolerancia (1 % de 10 M = 100 mil)
        F('venta', 2, '2030-02-10', 10_000_000, 'A2'), F('compra', 2, '2030-02-10', 9_950_000, 'A2'),
        # 2030-03/04: factura del último día registrada el primero: desfase
        F('venta', 3, '2030-03-31', 2_000_000, 'A3'), F('compra', 3, '2030-04-01', 2_000_000, 'A3'),
        # 2030-06: fechada en noviembre del lado del vendedor (falla aunque explicada)
        F('venta', 6, '2030-11-30', 800_000, 'A6'), F('compra', 6, '2030-06-30', 800_000, 'A6'),
        # 2030-08: venta sin compra
        F('venta', 8, '2030-08-15', 300_000, 'A8'),
    ]


def prueba_cuadre():
    res = ci.cuadre(_caso(), '2030-01', '2030-12')
    m = res['parejas']['AA→BB']
    assert m['2030-01']['estado'] == 'ok' and 'partidas' not in m['2030-01']
    assert m['2030-02']['estado'] == 'ok' and m['2030-02']['diferencia'] == 50_000
    assert m['2030-03']['estado'] == m['2030-04']['estado'] == 'desfase'
    assert m['2030-06']['estado'] == 'falla' and m['2030-06']['diferencia'] == -800_000
    assert [x['tipo'] for x in m['2030-06']['partidas']] == ['otra_fecha']
    assert m['2030-06']['partidas'][0]['otro_mes'] == '2030-11'
    assert m['2030-11']['estado'] == 'falla'
    assert m['2030-08']['estado'] == 'falla'
    assert [x['tipo'] for x in m['2030-08']['partidas']] == ['venta_sin_compra']
    assert sorted(x['periodo'] for x in res['fallas']) == ['2030-06', '2030-08', '2030-11']
    assert sorted(x['periodo'] for x in res['desfases']) == ['2030-03', '2030-04']
    assert [(x['lado'], x['folio']) for x in res['sin_par']] == [('venta', 8)]
    # la ventana manda: el mes en curso (hasta) no se juzga, y lo de antes no sale
    res = ci.cuadre(_caso(), '2030-04', '2030-11')
    m = res['parejas']['AA→BB']
    assert '2030-11' not in m and '2030-03' not in m
    # …pero el desfase se reconoce aunque su par haya quedado fuera de la ventana
    assert m['2030-04']['estado'] == 'desfase'
    # fuera de la ventana no hay sin par
    assert ci.cuadre(_caso(), '2030-09', '2030-12')['sin_par'] == []


def prueba_desfase_que_no_compensa():
    # dos meses seguidos fuera, pero juntos siguen lejos: no es desfase
    fs = [F('venta', 1, '2030-03-31', 2_000_000, 'A'), F('compra', 1, '2030-04-01', 2_000_000, 'A'),
          F('venta', 2, '2030-04-10', 900_000, 'B')]
    m = ci.cuadre(fs, '2030-01', '2030-12')['parejas']['AA→BB']
    assert m['2030-03']['estado'] == m['2030-04']['estado'] == 'falla'
    # meses no seguidos que se compensan tampoco
    fs = [F('venta', 1, '2030-03-31', 2_000_000, 'A'), F('compra', 1, '2030-05-01', 2_000_000, 'A')]
    m = ci.cuadre(fs, '2030-01', '2030-12')['parejas']['AA→BB']
    assert m['2030-03']['estado'] == m['2030-05']['estado'] == 'falla'
    # juntos dentro de media tolerancia sí; a 60 % de la tolerancia, no
    for resto, esperado in ((24_000, 'desfase'), (30_000, 'falla')):
        fs = [F('venta', 1, '2030-03-31', 1_000_000, 'A'),
              F('compra', 1, '2030-04-01', 1_000_000 - resto, 'A')]
        m = ci.cuadre(fs, '2030-01', '2030-12')['parejas']['AA→BB']
        assert m['2030-04']['estado'] == esperado, (resto, m['2030-04'])


def prueba_resumir_y_por_mes():
    res = ci.cuadre(_caso(), '2030-01', '2030-12')
    txt = ci.resumir(res['parejas']['AA→BB']['2030-11']['partidas'])
    assert txt == ['1 fechada(s) en otro mes en el otro lado (2030-06): +800,000 · A6'], txt
    xs = [{'tipo': 'otra_fecha', 'importe': -1.0, 'ref': f'R{i}', 'folio': i,
           'otro_mes': f'2030-0{i}'} for i in range(1, 5)]
    t = ci.resumir(xs + [{'tipo': 'compra_sin_venta', 'importe': -5.0, 'ref': '',
                          'folio': 9, 'otro_mes': None}])
    assert t[0].startswith('4 fechada(s) en otro mes en el otro lado (2030-01…2030-04): -4')
    assert t[0].endswith('…') and t[1] == '1 compra(s) sin venta: -5 · 9'
    pm = ci.por_mes(res)
    assert pm['2030-01'] == {'diferencia': 0.0, 'sin_conciliar': []}
    assert pm['2030-08']['sin_conciliar'] == [
        {'a': 'AA', 'b': 'BB', 'diferencia': 300_000.0, 'estado': 'falla'}]
    assert pm['2030-03']['sin_conciliar'][0]['estado'] == 'desfase'


def prueba_revisar_en_el_paso_9():
    import verificar_datos as vd
    import excepciones_datos as xd
    res = ci.cuadre(_caso(), '2030-01', '2030-12')

    def correr(excepciones):
        vd._fallos.clear(); vd._conocidas.clear(); vd._para_contabilidad.clear()
        vd.REGISTRO = xd.Registro(xd.validar(excepciones))
        vd.revisar_cuadre_ic(res)
        return list(vd._fallos), list(vd._conocidas), list(vd._para_contabilidad)
    try:
        fallos, conocidas, lista = correr([])
        assert len(fallos) == 1 and 'AA→BB' in fallos[0] and '2030-06' in fallos[0]
        estados = sorted((x['comprobacion'], x['referencia'], x['estado']) for x in lista)
        assert estados == [('cuadre_intercompania', '2030-06', 'NUEVA'),
                           ('cuadre_intercompania', '2030-08', 'NUEVA'),
                           ('cuadre_intercompania', '2030-11', 'NUEVA'),
                           ('factura_ic_sin_par', '2030-08', 'SIN PAR')], estados
        base = {'comprobacion': 'cuadre_intercompania', 'pareja': 'AA→BB',
                'alta': '2030-12-01', 'motivo': 'fechada en otro mes'}
        exc = [dict(base, id=f'ic-{p}', periodo=p, observado={'diferencia': d})
               for p, d in (('2030-06', -800_000.0), ('2030-08', 300_000.0),
                            ('2030-11', 800_000.0))]
        fallos, conocidas, lista = correr(exc)
        assert fallos == [] and len(conocidas) == 3
        exc[1]['observado']['diferencia'] = 299_000.0          # cambió
        fallos, conocidas, lista = correr(exc)
        assert len(fallos) == 1 and len(conocidas) == 2
        assert ('2030-08', 'CAMBIÓ') in {(x['referencia'], x['estado']) for x in lista}
    finally:
        vd._fallos.clear(); vd._conocidas.clear(); vd._para_contabilidad.clear()
        vd.REGISTRO = None


def prueba_saldos_en_el_paso_9():
    import verificar_datos as vd
    import excepciones_datos as xd

    def fila(a, b, sa, sb):
        return {'a': a, 'b': b, 'saldo_a': sa, 'saldo_b': sb, 'diferencia': sa + sb}
    # dentro de 0.5 % aunque la diferencia (30 mil) pase del piso de mil
    r = {'confirmadas': [fila('AA', 'BB', 10_000_000.0, -9_970_000.0)],
         'a_revisar': [fila('AA', 'CC', -2_967_487.24, 3_619_816.83),       # 18 %
                       fila('BB', 'CC', 900.0, 0.0),                        # bajo el piso
                       fila('BB', 'DD', 100_000_000.0, -100_600_000.0)]}    # 0.6 %

    def correr(excepciones):
        vd._fallos.clear(); vd._conocidas.clear(); vd._para_contabilidad.clear()
        vd.REGISTRO = xd.Registro(xd.validar(excepciones))
        vd.revisar_saldos_ic(r, '2030-11')
        return list(vd._fallos), list(vd._conocidas), list(vd._para_contabilidad)
    try:
        fallos, conocidas, lista = correr([])
        assert len(fallos) == 2, fallos
        assert any('AA↔CC' in f for f in fallos) and any('BB↔DD' in f for f in fallos)
        assert {(x['entidad'], x['referencia'], x['estado']) for x in lista} == {
            ('AA↔CC', '2030-11', 'NUEVA'), ('BB↔DD', '2030-11', 'NUEVA')}
        exc = [{'id': 's1', 'comprobacion': 'saldos_intercompania', 'pareja': 'AA↔CC',
                'observado': {'diferencia': 652_329.59}, 'alta': '2030-12-01',
                'motivo': 'préstamo'}]
        fallos, conocidas, lista = correr(exc)
        assert len(fallos) == 1 and 'BB↔DD' in fallos[0] and len(conocidas) == 1
        exc[0]['observado']['diferencia'] = 600_000.0
        fallos, conocidas, lista = correr(exc)
        assert len(fallos) == 2 and ('AA↔CC', 'CAMBIÓ') in {
            (x['entidad'], x['estado']) for x in lista}
    finally:
        vd._fallos.clear(); vd._conocidas.clear(); vd._para_contabilidad.clear()
        vd.REGISTRO = None


def prueba_consolidar_sin_minimo():
    """consolidacion.consolidar con dos empresas inventadas: sale TODO lo
    vendido de los ingresos y TODO lo comprado del costo y el gasto (lo de las
    cuentas IC de su clase, lo de cuentas sin marcar del gasto), y lo vendido
    menos lo comprado queda en su renglón, debajo de la operación."""
    import json as _json
    import tempfile
    import types
    import consolidacion as co
    import mapeo_kpis as mk
    import repositorio as repo
    import analisis_vertical_horizontal as av
    import pruebas_detective_costos as pd
    reglas = [{'id': f'ic-{c}', 'cuando': {'cuentas': [c]}, 'categoria': cat,
               'intercompania': True, 'confianza': 'confirmada', 'porque': 'p'}
              for c, cat in (('511', 'costo_directo'), ('6161', 'costo_directo'),
                             ('6162', 'gasto_operacion'))]
    E = types.SimpleNamespace
    empresas = [E(iniciales='AA', nombre='Alfa Uno Servicios', activa=True, conexion_id='x'),
                E(iniciales='BB', nombre='Beta Dos Transportes', activa=True, conexion_id='y')]
    cliente = E(empresas=empresas, empresas_conectadas=lambda: empresas,
                mapa_interco=lambda: {'RFCAA': 'AA', 'RFCBB': 'BB'}, normas=None,
                politica=E(reglas_costos=reglas, contrapartes_financiamiento=[]))
    viejos = (co.DATOS_ERP, mk.DATOS_ERP, repo.cliente_actual)
    with tempfile.TemporaryDirectory() as tmp:
        for ini, f in (('AA', 1.0), ('BB', 2.0)):
            with open(os.path.join(tmp, f'cuentas_{ini}.json'), 'w', encoding='utf-8') as fh:
                _json.dump([dict(c) for c in pd.CATALOGO], fh)
            saldos = pd._empresa(ini, f)[1]
            for x in saldos:          # la apertura sintética no trae saldos
                x.setdefault('saldo_inicial', 0.0)
                x.setdefault('saldo_final', x['debe'] - x['haber'])
            with open(os.path.join(tmp, f'saldos_{ini}.json'), 'w', encoding='utf-8') as fh:
                _json.dump(saldos, fh)
        facturas = {
            ('AA', 'venta'): [fac('AA', 'venta', 1, '2030-01-10', 100.0, rfc='RFCBB'),
                              fac('AA', 'venta', 2, '2030-01-11', 999.0, rfc='OTRO'),
                              fac('AA', 'venta', 4, '2030-01-11', 77.0, rfc='RFCAA'),
                              fac('AA', 'venta', 5, '2029-12-20', 60.0, rfc='RFCBB'),
                              fac('AA', 'venta', 3, '2030-01-11', 50.0, rfc='RFCBB',
                                  cancelada=True, clase='cancelada')],
            ('BB', 'compra'): [fac('BB', 'compra', 7, '2030-01-12', 400.0, rfc='RFCAA'),
                               fac('BB', 'compra', 8, '2029-12-21', 60.0, rfc='RFCAA')],
            ('AA', 'compra'): [], ('BB', 'venta'): []}
        for (ini, tipo), docs in facturas.items():
            with open(os.path.join(tmp, f'facturas_{ini}_{tipo}.json'), 'w',
                      encoding='utf-8') as fh:
                _json.dump(docs, fh)
        try:
            co.DATOS_ERP = mk.DATOS_ERP = tmp
            repo.cliente_actual = lambda *a, **k: cliente
            co._CACHE.clear()
            c = co.consolidar(2030, 1, ['AA', 'BB'])
            ap = co.consolidar(2029, 12, ['AA', 'BB'])
        finally:
            co.DATOS_ERP, mk.DATOS_ERP, repo.cliente_actual = viejos
            co._CACHE.clear()
    r, pe = c['resultados'], c['por_empresa']
    s = lambda k: sum(x['resultados'][k] for x in pe.values())     # noqa: E731
    # costo IC en cuentas, factor 1 + 2 = 3 en enero: 511 (COSTO) 20, 6161 90 y
    # 6162 15 (GASTO); lo comprado según facturas: 400
    ic_costo, ic_gasto = 20 * 3.0, (90 + 15) * 3.0
    fuera = 400.0 - ic_costo - ic_gasto
    assert c['eliminado_resultados'] == 100.0,         'solo lo vendido a OTRA empresa del grupo, sin canceladas ni a sí misma'
    assert c['eliminado_compras'] == 400.0
    assert (c['eliminado_costo'], c['eliminado_gasto']) == (ic_costo, ic_gasto)
    assert c['eliminado_fuera_de_cuentas'] == fuera
    assert c['diferencia_ic'] == -300.0 == r['diferencia_ic']
    assert abs(r['ingresos'] - (s('ingresos') - 100.0)) < 0.01
    assert abs(r['costo'] - (s('costo') - ic_costo)) < 0.01
    assert abs(r['gastos_operacion'] - (s('gastos_operacion') - ic_gasto - fuera)) < 0.01
    assert abs(r['utilidad_operacion'] - (s('utilidad_operacion') - 100.0 + 400.0)) < 0.01
    assert abs(r['utilidad_neta'] - s('utilidad_neta')) < 0.01, 'consolidar movió la utilidad'
    assert abs(r['resultado_antes_impuestos'] - s('resultado_antes_impuestos')) < 0.01
    # en la apertura no hay estado de resultados que consolidar
    # (aunque ese mes sí haya facturas entre las dos)
    assert ap['es_apertura'] and ap['diferencia_ic'] == 0 and ap['eliminado_compras'] == 0
    assert ap['eliminado_resultados'] == 0 and ap['eliminado_fuera_de_cuentas'] == 0
    assert av is not None


def prueba_intereses_cobrados():
    from erp.clasificador_cuentas import es_interes_cobrado
    import verificar_datos as vd
    for n in ('Intereses Cobrados', 'INTERESES A FAVOR', 'Intereses ganados',
              'Interest income', 'Interés cobrado'):
        assert es_interes_cobrado(n), n
    for n in ('Intereses Pagados', 'Intereses de Mutuo', 'Ingresos cobrados',
              'Intereses Moratorios', 'Comisiones Bancarias', '', 'Interest expense'):
        assert not es_interes_cobrado(n), n
    cuentas = {
        '1': {'codigo': '1', 'nombre': 'Intereses Cobrados', 'clase': 'FINANCIERO'},
        '2': {'codigo': '2', 'nombre': 'Intereses Pagados', 'clase': 'FINANCIERO'},
        '3': {'codigo': '3', 'nombre': 'Intereses cobrados', 'clase': 'FINANCIERO',
              'es_acumulativa': True},
        '4': {'codigo': '4', 'nombre': 'Intereses cobrados', 'clase': 'INGRESO'},
    }
    saldos = [{'codigo': c, 'anio': 2030, 'mes': m, 'debe': d, 'haber': h}
              for c, m, d, h in (('1', 1, 0, 100), ('1', 1, 10, 0), ('1', 2, 0, 5),
                                 ('2', 1, 50, 0), ('3', 1, 0, 999), ('4', 1, 0, 999))]
    saldos.append({'codigo': '1', 'anio': 2029, 'mes': 12, 'debe': 0, 'haber': 7777,
                   'es_apertura': True})
    assert vd.intereses_cobrados_por_mes(cuentas, saldos) == {'2030-01': 90, '2030-02': 5}


def correr():
    casos = [prueba_tolerancia_y_llaves, prueba_facturas_ic, prueba_emparejar,
             prueba_partidas_suman_la_diferencia, prueba_cuadre,
             prueba_desfase_que_no_compensa, prueba_resumir_y_por_mes,
             prueba_revisar_en_el_paso_9, prueba_saldos_en_el_paso_9,
             prueba_consolidar_sin_minimo, prueba_intereses_cobrados]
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
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(0 if correr() else 1)
