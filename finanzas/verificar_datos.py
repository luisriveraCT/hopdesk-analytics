# -*- coding: utf-8 -*-
"""
===============================================================================
 VERIFICACIÓN DE LOS DATOS — recorre todo lo extraído y lo contrasta
===============================================================================
    python finanzas/verificar_datos.py

QUÉ COMPRUEBA, Y POR QUÉ NO ES UNA BATERÍA DE PRUEBAS
------------------------------------------------------
No comprueba que el código esté bien escrito. Comprueba que **los datos de esta
corrida** cumplan lo que tienen que cumplir siempre: que el balance cuadre, que
los rubros sumen el activo, que consolidar no cree utilidad, que ningún plazo
salga negativo, que las dos pestañas digan lo mismo.

Son más de veinte mil comprobaciones porque cada empresa y cada periodo es un
caso distinto —cinco empresas por ochenta y un periodos—, y el dato cambia en
cada actualización. Por eso corre en el pipeline y no una sola vez: lo que
atrapa no es un error de programación, es un dato malo.

No comprueba un valor esperado. Nadie se sabe de memoria el ROIC de un mes.
Comprueba RELACIONES, que es lo que se puede afirmar sin conocer la respuesta,
y es lo que atrapa el error que nadie anticipó.

Salió de `test_financiero.py`, que mezclaba esto con 856 pruebas unitarias
sobre entradas inventadas a mano. Aquéllas comprobaban que las funciones
estuvieran bien escritas: se comprobó, y se retiraron. Éstas se quedan porque
su sujeto no es el código, es la información.

SI FALTAN LOS ARCHIVOS, NO FALLA: AVISA
---------------------------------------
Se puede correr antes de haber extraído nada. En ese caso dice qué falta y
termina bien, en vez de parecer un error del cálculo.
===============================================================================
"""
import os
import sys
import json

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.join(AQUI, 'erp'))
sys.path.insert(0, os.path.join(AQUI, 'configuracion'))

import analisis_vertical_horizontal as av
import razones_financieras as rf
import mapeo_kpis as mk
import consolidacion as co
import normas_contables as nc

# ---------------------------------------------------------------------------
_pasadas, _fallos = 0, []
_seccion_actual = ''
# Las fallas que son EXCEPCIONES CONOCIDAS (ver excepciones_datos): no cuentan
# como falla, pero se listan aparte y van a la lista para Contabilidad.
_conocidas = []
# Lo que va a la lista para Contabilidad: conocidas y nuevas, con su detalle.
_para_contabilidad = []
REGISTRO = None


def seccion(nombre):
    global _seccion_actual
    _seccion_actual = nombre
    print(f'\n--- {nombre} ---')


def check(nombre, condicion, detalle=''):
    global _pasadas
    if condicion:
        _pasadas += 1
    else:
        _fallos.append(f'[{_seccion_actual}] {nombre}' + (f' — {detalle}' if detalle else ''))
        print(f'  FALLA  {nombre}   {detalle}')


def conocida(nombre, detalle=''):
    _conocidas.append(f'[{_seccion_actual}] {nombre}' + (f' — {detalle}' if detalle else ''))
    print(f'  CONOCIDA  {nombre}   {detalle}')


def _registro():
    """El registro de excepciones del cliente. Si no se puede leer, se
    trabaja sin él —todo lo que falle cuenta como falla— y se DICE."""
    global REGISTRO
    if REGISTRO is None:
        import excepciones_datos as xd
        try:
            import repositorio as repo
            alm = repo.almacen_por_defecto()
            REGISTRO = xd.Registro(xd.cargar(alm, repo.cliente_actual(alm)))
        except xd.ErrorExcepcion:
            raise
        except Exception as e:                                  # noqa: BLE001
            print(f'  aviso: no se pudo leer el registro de excepciones '
                  f'({type(e).__name__}); toda falla cuenta como falla.')
            REGISTRO = xd.Registro([])
    return REGISTRO


def casi(a, b, tol=0.51):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol


def pruebas_sobre_datos_reales():
    """Propiedades que deben cumplirse en TODOS los datos extraídos."""
    import repositorio as repo
    cliente = repo.cliente_actual(repo.almacen_por_defecto())
    inis = [e.iniciales for e in cliente.empresas_conectadas()]

    seccion('Integridad contable en cada empresa y periodo')
    ultimos = []
    for ini in inis:
        cuentas, saldos = mk.cargar_empresa(ini)
        pers = sorted({(s['anio'], s['mes']) for s in saldos})
        if pers:
            ultimos.append(pers[-1])
        acum_por_anio = {}
        for (a, m) in pers:
            bal = av.balance_general(saldos, cuentas, a, m)
            er = av.estado_resultados(saldos, cuentas, a, m)
            etq = f'{ini} {a}-{m:02d}'

            # 1) La identidad contable.
            check(f'{etq}: Activo = Pasivo + Capital',
                  abs(bal['descuadre']) <= 1.0, f"descuadre {bal['descuadre']:,.2f}")

            # 2) Articulación: el ER acumulado del año reproduce el resultado
            #    del ejercicio del Balance. Dos caminos independientes.
            acum_por_anio[a] = acum_por_anio.get(a, 0.0) + er['utilidad_neta']
            # La apertura no tiene meses que sumar: solo se prueba su identidad.
            if not bal.get('es_cierre_anual') and not er.get('es_apertura'):
                check(f'{etq}: ER acumulado articula con el Balance',
                      abs(acum_por_anio[a] - bal['resultado_ejercicio']) <= 1.0,
                      f"difiere {acum_por_anio[a] - bal['resultado_ejercicio']:,.2f}")

            # 3) La escalera del Estado de Resultados es consistente.
            check(f'{etq}: utilidad bruta = ingresos - costo',
                  casi(er['utilidad_bruta'], er['ingresos'] - er['costo']))
            check(f'{etq}: utilidad de operación = bruta - gastos',
                  casi(er['utilidad_operacion'],
                       er['utilidad_bruta'] - er['gastos_operacion']))
            check(f'{etq}: utilidad neta = antes de impuestos - impuestos',
                  casi(er['utilidad_neta'],
                       er['resultado_antes_impuestos'] - er['impuestos']))

    seccion('Rubros del balance contra el estado')
    for ini in inis:
        datos = mk.cargar_empresa(ini)
        cuentas, saldos = datos
        pers = sorted({(s['anio'], s['mes']) for s in saldos})
        for (a, m) in pers[::6]:          # uno de cada seis, para no eternizarse
            f = mk.fila_financiera(ini, a, m, datos)
            etq = f'{ini} {a}-{m:02d}'
            rub = [f.get(k) for k in ('efectivo', 'cuentas_x_cobrar',
                                      'inventarios')]
            suma = sum(x for x in rub if x is not None)
            check(f'{etq}: los rubros de activo no exceden el activo',
                  f['activos_totales'] is None or suma <= abs(f['activos_totales']) + 1,
                  f"rubros {suma:,.0f} > activo {f['activos_totales']:,.0f}")
            # La apertura solo trae balance: sus flujos van vacíos a propósito.
            if f.get('es_apertura'):
                check(f'{etq}: la apertura no trae flujos',
                      all(f[k] is None for k in ('ingresos', 'ebitda', 'ebit', 'utilidad_neta')))
                continue
            check(f'{etq}: EBITDA = EBIT + depreciación',
                  casi(f['ebitda'], f['ebit'] + f['depreciacion']))
            # Volvió a ser un invariante válido al aplicar IFRS/NIF: antes
            # fallaba en NTS diciembre 2022 porque una reversión de
            # "Amortización - Primas Seguros" por varios millones entraba al D&A.
            # Bajo la norma, el consumo de un pago anticipado no es
            # amortización de un activo de capital, así que ya no entra.
            check(f'{etq}: EBITDA >= EBIT (D&A no es negativa)',
                  f['ebitda'] >= f['ebit'] - 0.51,
                  f"D&A {f['depreciacion']:,.2f}")
            if f['tasa_efectiva'] is not None:
                check(f'{etq}: la tasa confiable está en banda',
                      (not f['tasa_confiable']) or 0 <= f['tasa_efectiva'] <= 0.60)

    seccion('Agregación por periodo')
    for ini in inis[:3]:
        datos = mk.cargar_empresa(ini)
        cuentas, saldos = datos
        for a in (2024, 2025):
            meses = [(a, m) for m in range(1, 13)
                     if any(s['anio'] == a and s['mes'] == m for s in saldos)]
            if len(meses) < 12:
                continue
            suma_ing = sum(av.estado_resultados(saldos, cuentas, x, y)['ingresos']
                           for x, y in meses)
            q1 = sum(av.estado_resultados(saldos, cuentas, a, m)['ingresos']
                     for m in (1, 2, 3))
            q2 = sum(av.estado_resultados(saldos, cuentas, a, m)['ingresos']
                     for m in (4, 5, 6))
            q3 = sum(av.estado_resultados(saldos, cuentas, a, m)['ingresos']
                     for m in (7, 8, 9))
            q4 = sum(av.estado_resultados(saldos, cuentas, a, m)['ingresos']
                     for m in (10, 11, 12))
            check(f'{ini} {a}: los cuatro trimestres suman el año',
                  casi(q1 + q2 + q3 + q4, suma_ing, 2.0))
            # Un Balance NO se suma: el del año es el del último mes.
            bal_dic = av.balance_general(saldos, cuentas, a, 12)
            suma_bal = sum(av.balance_general(saldos, cuentas, a, m)['activo']
                           for x, m in meses)
            check(f'{ini} {a}: el activo del año NO es la suma de los meses',
                  not casi(bal_dic['activo'], suma_bal, 1000)
                  or abs(bal_dic['activo']) < 1000)

    seccion('Consolidación')
    import cuadre_intercompania as ci
    import repositorio as repo
    _cli = repo.cliente_actual(repo.almacen_por_defecto())
    cuadre_mes = ci.por_mes(ci.cuadre(ci.cargar(_cli, inis), '0000-00', '9999-99'))
    for (a, m) in [(2024, 6), (2024, 12), (2025, 6), (2025, 12), (2026, 1), (2026, 6),
                   (2026, 9), (2026, 11)]:
        c = co.consolidar(a, m, inis)
        etq = f'consolidado {a}-{m:02d}'
        check(f'{etq}: cuadra', abs(c['descuadre']) <= 1.0,
              f"descuadre {c['descuadre']:,.2f}")
        # El renglón «diferencia intercompañía» es lo que el cuadre por pareja
        # explica factura por factura: si no coinciden, uno de los dos cuenta
        # facturas que el otro no ve.
        esperado = (cuadre_mes.get(f'{a}-{m:02d}') or {}).get('diferencia', 0.0)
        check(f'{etq}: la diferencia intercompañía es la del cuadre por pareja',
              casi(c['diferencia_ic'], esperado, 1.0),
              f"consolidado {c['diferencia_ic']:,.2f} vs cuadre {esperado:,.2f}")
        check(f'{etq}: lo comprado al grupo sale completo del costo y el gasto',
              casi(c['eliminado_compras'], c['eliminado_costo'] + c['eliminado_gasto']
                   + c['eliminado_fuera_de_cuentas'], 1.0))

        sumas_ing = sumas_neta = 0.0
        for ini in inis:
            datos = mk.cargar_empresa(ini)
            er = av.estado_resultados(datos[1], datos[0], a, m)
            sumas_ing += er['ingresos']
            sumas_neta += er['utilidad_neta']
        # La prueba que de verdad importa: consolidar NO crea ni destruye
        # utilidad. Si la cambia, la eliminación está mal hecha.
        check(f'{etq}: la utilidad no cambia al consolidar',
              casi(c['resultados']['utilidad_neta'], sumas_neta, 2.0),
              f"suma {sumas_neta:,.0f} vs consolidado "
              f"{c['resultados']['utilidad_neta']:,.0f}")
        check(f'{etq}: los ingresos consolidados no superan la suma',
              c['resultados']['ingresos'] <= sumas_ing + 1)
        check(f'{etq}: el activo consolidado no supera la suma',
              c['balance']['activo'] <= sum(
                  av.balance_general(*reversed(mk.cargar_empresa(i)), a, m)['activo']
                  for i in inis) + 1)

        e = co.eliminaciones(a, m)
        check(f'{etq}: se elimina lo mismo de activo y de pasivo',
              casi(e['activo'], e['pasivo'], 1.0),
              f"activo {e['activo']:,.2f} vs pasivo {e['pasivo']:,.2f}")

    # El último periodo que TODAS las empresas ya tienen. Estaba escrito a mano
    # (septiembre de 2026), así que la reciprocidad se seguía comprobando en
    # ese mes aunque los datos avanzaran.
    seccion('Reciprocidad intercompañía')
    if not ultimos:
        return
    anio_r, mes_r = min(ultimos)
    print(f'  periodo comprobado: {anio_r}-{mes_r:02d}')
    r = co.analizar(anio_r, mes_r, verbose=False)
    for f in r['confirmadas']:
        check(f"{f['a']}↔{f['b']} tiene signos opuestos",
              f['saldo_a'] * f['saldo_b'] <= 0)
    for f in r['a_revisar']:
        check(f"{f['a']}↔{f['b']} a revisar trae motivo", bool(f.get('motivo')))
    revisar_saldos_ic(r, f'{anio_r}-{mes_r:02d}')


def revisar_saldos_ic(r, periodo):
    """Lo que A tiene por cobrar a B contra lo que B tiene por pagar a A, sobre
    el resultado de consolidacion.analizar() de un mes.

    Antes solo se exigía a las confirmadas —que concilian por definición—, y
    las que «espejan pero no concilian» pasaban con tal de traer motivo: dos
    préstamos entre empresas llevaban todo 2025 y 2026 sin cuadrar y la
    verificación no lo decía."""
    for f in r['confirmadas'] + r['a_revisar']:
        par = f"{f['a']}↔{f['b']}"
        tol = max(max(abs(f['saldo_a']), abs(f['saldo_b'])) * co.TOLERANCIA_PCT,
                  co.TOLERANCIA_PISO)
        dif = f['diferencia']
        ok = abs(dif) <= tol
        if not ok:
            estado, exc = _registro().diferencia('saldos_intercompania', {'pareja': par}, dif)
            fila = {'comprobacion': 'saldos_intercompania', 'entidad': par,
                    'referencia': periodo,
                    'detalle': (f"{f['a']} {f['saldo_a']:,.2f} · {f['b']} {f['saldo_b']:,.2f}"
                                f" · diferencia {dif:,.2f}"),
                    'motivo': (exc or {}).get('motivo', ''), 'alta': (exc or {}).get('alta', '')}
            if estado == 'conocida':
                conocida(f'{par}: los saldos entre las dos no concilian',
                         f"{exc['motivo']} · desde {exc['alta']}")
                _para_contabilidad.append(dict(fila, estado='conocida'))
                ok = True
            else:
                _para_contabilidad.append(dict(
                    fila, estado='CAMBIÓ' if estado == 'cambio' else 'NUEVA'))
        check(f'{par}: lo que una tiene por cobrar es lo que la otra tiene por pagar',
              ok, f"{f['a']} {f['saldo_a']:,.0f} · {f['b']} {f['saldo_b']:,.0f} · "
                  f"diferencia {dif:,.0f} (tolerancia {tol:,.0f})")


# ===========================================================================
def pruebas_sobre_kpis():
    """Propiedades del archivo de indicadores que alimenta a los dos tableros.

    No comprueban valores —nadie sabe de memoria cuál es el ROIC de un mes—
    sino relaciones que tienen que cumplirse SIEMPRE. Cada empresa y cada mes
    es un caso distinto, así que la batería crece con los datos.
    """
    ruta = os.path.join(os.path.dirname(AQUI), 'dashboard', 'kpis.json')
    with open(ruta, encoding='utf-8') as f:
        crudo = f.read()

    seccion('Indicadores — el archivo es JSON válido y estricto')
    # NaN e Infinity NO son JSON. Python los escribe sin protestar y cualquier
    # lector estricto —empezando por el navegador— revienta al cargarlos. Un
    # tablero que no abre por un NaN en el mes 47 no dice dónde está el NaN.
    check('no hay NaN en el archivo', 'NaN' not in crudo)
    check('no hay Infinity en el archivo', 'Infinity' not in crudo)
    try:
        json.loads(crudo, parse_constant=lambda c: (_ for _ in ()).throw(
            ValueError(f'constante no válida: {c}')))
        check('carga con un analizador estricto', True)
    except ValueError as e:
        check('carga con un analizador estricto', False, str(e))
    d = json.loads(crudo)

    # El export de Estados Financieros, para contrastar las dos pestañas.
    with open(os.path.join(os.path.dirname(AQUI), 'dashboard', 'finanzas.json'),
              encoding='utf-8') as fh:
        FIN = json.load(fh)

    seccion('Indicadores — estructura')
    for campo in ('cliente', 'norma', 'clave_grupo', 'empresas', 'periodos',
                  'metas', 'supuestos', 'catalogo', 'series', 'avisos'):
        check(f'el archivo declara {campo}', campo in d)
    check('la norma declarada existe en el registro', d['norma'] in nc.NORMAS)
    check('el catálogo publicado coincide con el del código',
          set(d['catalogo']) == set(rf.CATALOGO_KPIS))
    check('las familias viajan con el catálogo',
          {f['id'] for f in d['familias']} == {k for k, _ in rf.FAMILIAS})
    check('la holgura del semáforo viaja en los datos',
          isinstance(d.get('holgura_semaforo'), (int, float)))
    # El tablero arma sus tablas con esto: sin 'familia' quedaría un indicador
    # calculado, publicado y sin aparecer en ninguna pantalla.
    for clave, cat in d['catalogo'].items():
        check(f'{clave} viaja con familia', bool(cat.get('familia')))
        check(f'{clave} viaja con nombre legible', bool(cat.get('nombre')))
    # Las metas son por entidad: {empresa o grupo: {indicador: meta}}. Cada
    # serie publicada trae su entrada (aunque vacía), y ninguna meta habla de
    # un indicador que no existe o de una entidad sin serie.
    for ent, ms in d['metas'].items():
        check(f'las metas de {ent} son de una entidad con serie', ent in d['series'])
        for clave in ms:
            check(f'la meta {ent}/{clave} corresponde a un indicador real',
                  clave in rf.CATALOGO_KPIS)
    for ent in d['series']:
        check(f'la serie {ent} trae su entrada de metas', ent in d['metas'])

    # PERIODICIDAD: dos caminos al mismo número. El margen de un AÑO completo,
    # calculado juntando sus doce meses (series_periodicas), tiene que ser el
    # margen de doce meses móviles a DICIEMBRE de ese año, calculado mes a mes
    # (calcular_ttm). Si difieren, uno de los dos agrega mal —y el típico error
    # es promediar los márgenes mensuales en vez de dividir las sumas.
    seccion('Indicadores — el año por periodos contra el acumulado a diciembre')
    for ent, serie in d['series'].items():
        ttm_dic = {f['periodo']: f.get('r', {}) for f in serie}
        for f in (d.get('periodicas', {}).get(ent, {}).get('1') or []):
            if not f.get('completo'):
                continue
            dic = ttm_dic.get(f"{f['anio']}-12", {})
            # Solo los que son flujo entre flujo: ahí las dos rutas tienen que
            # dar EXACTAMENTE lo mismo. Los que llevan saldos (días, ROE) no se
            # comparan: el año usa el saldo al cierre y los doce meses el
            # promedio de la ventana, a propósito.
            # Ventas y flujo también: el año es la suma de sus meses, y el
            # cambio de capital de trabajo del año va de diciembre a diciembre
            # por los dos caminos.
            for kpi in ('margen_bruto', 'margen_ebitda', 'margen_ebit', 'margen_neto',
                        'cobertura_intereses', 'tasa_efectiva', 'ventas',
                        'crecimiento_ventas', 'flujo_operacion', 'margen_flujo_operacion',
                        'margen_fcf', 'conversion_flujo', 'inversion_dya'):
                a, b = f['r'].get(kpi), dic.get(kpi + '_ttm')
                if a is not None and b is not None:
                    check(f'{ent} {f["anio"]}: {kpi} del año = acumulado a diciembre',
                          # Los montos se comparan al centavo; las razones, a la
                          # millonésima.
                          abs(a - b) <= (0.01 if kpi in ('ventas', 'flujo_operacion') else 1e-6),
                          f'{a} contra {b}')

    G = d['clave_grupo']

    # CONSOLIDAR NO CREA NI DESTRUYE UTILIDAD: la depreciación y la utilidad
    # neta del Grupo son la suma de sus empresas. Esta prueba faltaba, y el
    # Grupo restó su depreciación dos veces durante un tiempo —una cifra
    # importante en doce meses— sin que nada lo marcara.
    # El EBITDA del Grupo es la suma MENOS la diferencia intercompañía: lo
    # vendido menos lo comprado entre empresas va en su propio renglón, debajo
    # de la operación (consolidacion.consolidar), y no dentro del EBITDA.
    seccion('Grupo — el EBITDA y la utilidad son la suma de las empresas')
    por_emp = {e: {f['periodo']: f for f in s} for e, s in d['series'].items() if e != G}
    for f in d['series'].get(G, []):
        p = f['periodo']
        if f.get('es_apertura') or f.get('ebitda') is None:
            continue
        for campo in ('ebitda', 'depreciacion', 'utilidad_neta'):
            vals = [(por_emp[e].get(p) or {}).get(campo) for e in por_emp if p in por_emp[e]]
            if None in vals or f.get(campo) is None:
                continue
            esperado = sum(vals) - ((f.get('diferencia_ic') or 0.0) if campo == 'ebitda' else 0.0)
            check(f'Grupo {p}: {campo} = suma de las empresas'
                  + (' − diferencia intercompañía' if campo == 'ebitda' else ''),
                  abs(f[campo] - esperado) <= 1.0, f'{f[campo]:,.2f} contra {esperado:,.2f}')

    for empresa, serie in d['series'].items():
        if not serie:
            continue
        pers = [f['periodo'] for f in serie]
        check(f'{empresa}: los periodos vienen ordenados', pers == sorted(pers))
        check(f'{empresa}: no hay periodos repetidos', len(pers) == len(set(pers)))

        for i, f in enumerate(serie):
            p, r = f['periodo'], f['r']
            eti = f'{empresa} {p}'

            # --- LAS DOS PESTAÑAS NO SE PUEDEN CONTRADECIR.
            # Estados Financieros lee el Estado de Resultados directo;
            # Indicadores construye encima. Si no coinciden, una de las dos
            # miente y nadie tiene cómo saber cuál. Esta prueba faltaba, y por
            # eso un EBIT con la depreciación restada dos veces sobrevivió.
            if empresa != G:
                fin_r = ((FIN.get('resultados') or {}).get(empresa) or {}).get(p)
                if fin_r and f.get('ebit') is not None:
                    check(f'{eti}: el EBIT es la utilidad de operación del estado',
                          casi(f['ebit'], fin_r['operacion'], tol=1.0))
                if fin_r and f.get('utilidad_neta') is not None:
                    check(f'{eti}: la utilidad neta coincide con el estado',
                          casi(f['utilidad_neta'], fin_r['neta'], tol=1.0))
                # La venta de activo fijo o de un inmueble sale de los
                # ingresos de rentabilidad y va a su propio renglón; el estado
                # contable la deja en ingresos. Sumada, tiene que dar lo mismo.
                if fin_r and f.get('ingresos') is not None:
                    check(f'{eti}: los ingresos (más los no recurrentes) coinciden '
                          f'con el estado',
                          casi(f['ingresos'] + (f.get('ingreso_no_recurrente') or 0.0),
                               fin_r['ingresos'], tol=1.0))

            # --- identidades contables. Si alguna se rompe, el número de
            # arriba y el de abajo de la misma pantalla se contradicen.
            if None not in (f.get('ebit'), f.get('depreciacion'), f.get('ebitda')):
                check(f'{eti}: EBITDA = EBIT + D&A',
                      casi(f['ebitda'], f['ebit'] + f['depreciacion']))
            if None not in (f.get('ebt'), f.get('impuestos'), f.get('utilidad_neta')):
                check(f'{eti}: utilidad neta = antes de impuestos − impuestos',
                      casi(f['utilidad_neta'], f['ebt'] - f['impuestos']))
            if None not in (f.get('deuda_con_costo'), f.get('efectivo'),
                            f.get('deuda_neta')):
                check(f'{eti}: deuda neta = deuda − efectivo',
                      casi(f['deuda_neta'], f['deuda_con_costo'] - f['efectivo']))
            if None not in (f.get('patrimonio'), f.get('deuda_neta'),
                            f.get('capital_invertido')):
                check(f'{eti}: capital invertido = patrimonio + deuda neta',
                      casi(f['capital_invertido'], f['patrimonio'] + f['deuda_neta']))

            # --- los rubros no pueden exceder al total del que salen
            if f.get('activo_circulante') is not None and f.get('activos_totales'):
                check(f'{eti}: el activo circulante cabe en el activo total',
                      f['activo_circulante'] <= f['activos_totales'] + 1)

            # --- días: nunca negativos. Un número negativo de días no se lee
            # mal de una sola forma; parece error de captura, o cobro
            # anticipado, o cualquier cosa menos lo que es.
            for k in ('dso', 'dio', 'dpo'):
                if r.get(k) is not None:
                    exc = (_registro().dias_negativos(empresa, p, k)
                           if r[k] < 0 else None)
                    if exc:
                        conocida(f'{eti}: {k} es negativo',
                                 f"{k}={r[k]} (al dar de alta: "
                                 f"{(exc.get('observado') or {}).get('valor')}) · "
                                 f"{exc['motivo']} · desde {exc['alta']}")
                        _para_contabilidad.append({
                            'estado': 'conocida', 'comprobacion': 'dias_no_negativos',
                            'entidad': empresa, 'referencia': f'{p} {k}',
                            'detalle': f'{k}={r[k]}', 'motivo': exc['motivo'],
                            'alta': exc['alta']})
                    else:
                        check(f'{eti}: {k} no es negativo', r[k] >= 0,
                              f'{k}={r[k]}')
                        if r[k] < 0:
                            _para_contabilidad.append({
                                'estado': 'NUEVA', 'comprobacion': 'dias_no_negativos',
                                'entidad': empresa, 'referencia': f'{p} {k}',
                                'detalle': f'{k}={r[k]}', 'motivo': '', 'alta': ''})
                    check(f'{eti}: {k} es un plazo plausible', r[k] < 3650,
                          f'{k}={r[k]} son más de diez años')

            # --- supresión explícita: si se declaró que no hay base, no puede
            # haber salido un número por otro camino.
            if f.get('sin_base_dias') == 'sin_ventas_a_terceros':
                check(f'{eti}: sin ventas a terceros no hay días de cobranza',
                      r.get('dso') is None)
                check(f'{eti}: ni ciclo de efectivo', r.get('ccc') is None)
            if f.get('base_cobranza') is None:
                check(f'{eti}: sin base de cobranza no hay DSO', r.get('dso') is None)
            if f.get('base_pago') is None:
                check(f'{eti}: sin base de pago no hay DPO', r.get('dpo') is None)

            # --- doce meses: NO se calculan con menos de doce. Un acumulado de
            # siete meses se lee igual que uno de doce en la pantalla.
            if i < 11:
                for k in ('margen_ebitda_ttm', 'roe_ttm', 'roic_ttm',
                          'margen_neto_ttm'):
                    check(f'{eti}: sin doce meses no hay {k}', r.get(k) is None)

            # --- márgenes: consistentes con sus componentes
            # La tolerancia es RELATIVA al importe. El margen se publica con
            # seis decimales, así que multiplicado por ingresos de veintiséis
            # millones ya arrastra trece pesos de puro redondeo: una tolerancia
            # absoluta de un peso haría fallar a una razón perfectamente bien
            # calculada, y una prueba que falla siempre se acaba ignorando.
            if r.get('margen_ebitda') is not None and f.get('ingresos'):
                check(f'{eti}: el margen EBITDA reproduce EBITDA/ingresos',
                      casi(r['margen_ebitda'] * f['ingresos'], f['ebitda'],
                           tol=abs(f['ingresos']) * 1e-5 + 0.51))
            if r.get('margen_neto') is not None and f.get('ingresos'):
                check(f'{eti}: el margen neto reproduce utilidad/ingresos',
                      casi(r['margen_neto'] * f['ingresos'], f['utilidad_neta'],
                           tol=abs(f['ingresos']) * 1e-5 + 0.51))

            # --- costo de capital. Con deuda más barata que el capital propio
            # después de impuestos, el WACC nunca puede superar al Ke: si lo
            # hace, los pesos están mal.
            if None not in (f.get('wacc'), f.get('ke')):
                check(f'{eti}: el WACC es positivo', f['wacc'] > 0)
                # NO se comprueba que el WACC no supere al Ke. Parece una ley y
                # no lo es: solo se cumple cuando el capital propio cuesta más
                # que la deuda neta de impuestos, que es lo NORMAL pero no lo
                # forzoso. Con una tasa libre de riesgo baja y una prima de
                # mercado chica, Ke puede quedar por debajo de Kd(1−t) y
                # entonces el WACC supera al Ke legítimamente.
                #
                # Pasó al capturar una tasa libre de riesgo de 0.2% para
                # probar: 43 periodos "fallaron" con la aritmética
                # perfectamente correcta. Una prueba que se cae con datos
                # válidos entrena a la gente a ignorar las pruebas.
                #
                # Lo que sí es invariante es la fórmula, y eso es lo que se
                # comprueba: el WACC tiene que estar ENTRE el Ke y el Kd neto,
                # porque es un promedio ponderado de los dos.
                sup = f.get('_supuestos') or {}
                t_us = f.get('tasa_usada_nopat')
                if sup.get('kd') is not None and t_us is not None:
                    kd_neto = sup['kd'] * (1 - t_us)
                    lo, hi = sorted((f['ke'], kd_neto))
                    check(f'{eti}: el WACC cae entre el Ke y el Kd neto',
                          lo - 1e-6 <= f['wacc'] <= hi + 1e-6,
                          f"wacc={f['wacc']:.4f} ke={f['ke']:.4f} "
                          f"kd_neto={kd_neto:.4f}")

            # --- spread: es exactamente la resta, no otra cosa
            if None not in (r.get('roic'), f.get('wacc')) and \
                    r.get('spread_roic_wacc') is not None:
                check(f'{eti}: el spread es ROIC − WACC',
                      casi(r['spread_roic_wacc'], r['roic'] - f['wacc'], tol=1e-4))

            # --- la tasa efectiva publicada SIEMPRE está dentro de la banda
            # de confiabilidad. El caso que obligó a cerrarlo: una tasa negativa
            # absurda pintada de verde porque la meta es "menor es mejor".
            if r.get('tasa_efectiva') is not None:
                check(f'{eti}: la tasa efectiva publicada es confiable',
                      f.get('tasa_confiable') is True,
                      f"tasa={r['tasa_efectiva']}")
                lo, hi = av.BANDA_TASA_EFECTIVA
                check(f'{eti}: la tasa efectiva cae en la banda',
                      lo <= r['tasa_efectiva'] <= hi)

            # --- la cobertura de intereses nunca sale de dividir entre un
            # costo financiero negativo (que es un INGRESO financiero neto).
            if r.get('cobertura_intereses') is not None:
                check(f'{eti}: la cobertura supone un costo financiero real',
                      (f.get('gastos_financieros') or 0) > 0)

            # --- el NOPAT declara con qué tasa se calculó. Sin esto, dos
            # empresas con el mismo ROIC podrían estar calculadas distinto.
            if f.get('nopat') is not None:
                check(f'{eti}: el NOPAT dice de dónde salió su tasa',
                      f.get('origen_tasa_nopat') in
                      ('efectiva_del_erp', 'supuesto_configurado'))
                check(f'{eti}: el NOPAT reproduce EBIT × (1 − tasa)',
                      casi(f['nopat'],
                           f['ebit'] * (1 - f['tasa_usada_nopat']),
                           tol=abs(f['ebit']) * 1e-5 + 0.51))

            # --- semáforo: NO viene precocido en el archivo, y esta prueba lo
            # vigila. El tablero lo calcula en pantalla porque con base de doce
            # meses hay que comparar el acumulado, no el mes; un semáforo
            # guardado sería un segundo dato diciendo lo mismo de otra forma.
            check(f'{eti}: el archivo no trae semáforo precocido', 'sem' not in f)
            metas_ent = d['metas'].get(empresa, {})
            for k in metas_ent:
                valor = r[k] if k in r else f.get(k)
                est = rf.semaforo(k, valor, metas_ent)
                check(f'{eti}: el semáforo de {k} es un estado válido o nada',
                      est in (None, 'Verde', 'Amarillo', 'Rojo'))

            # --- DuPont: el producto de los cinco factores es el ROE
            du = f.get('dupont') or {}
            if du.get('roe_reconstruido') is not None:
                prod = 1.0
                for x in ('carga_fiscal', 'carga_intereses', 'margen_ebit',
                          'rotacion_activos', 'apalancamiento'):
                    prod *= du[x]
                # Tolerancia RELATIVA: los cinco factores se publican con seis
                # decimales y se multiplican entre sí, así que el error de
                # redondeo se amplifica con la magnitud de cada uno. En un mes
                # la carga de intereses pasaba de cien y el margen operativo
                # era del orden de una milésima: seis decimales le dejan al
                # margen cuatro cifras significativas, y multiplicadas por más
                # de cien el producto se mueve en la cuarta. Es precisión de
                # publicación, no un error de cálculo — la prueba comprueba el
                # cálculo.
                check(f'{eti}: el DuPont multiplica a lo que dice',
                      casi(prod, du['roe_reconstruido'],
                           tol=abs(du['roe_reconstruido']) * 1e-3 + 1e-6))

    seccion('Indicadores — el consolidado contra la suma de las empresas')
    if G in d['series']:
        cons = {f['periodo']: f for f in d['series'][G]}
        for p, fc in cons.items():
            suma = 0.0
            hay = False
            for e in d['empresas']:
                f = next((x for x in d['series'][e] if x['periodo'] == p), None)
                if f and f.get('ingresos') is not None:
                    suma += f['ingresos']
                    hay = True
            if not hay or fc.get('ingresos') is None:
                continue
            # Consolidar solo QUITA operaciones internas: jamás puede subir el
            # ingreso del grupo por encima de la suma de sus empresas.
            check(f'consolidado {p}: el ingreso no excede la suma',
                  fc['ingresos'] <= suma + 1)
        # Y el consolidado no puede declararse "sin ventas a terceros": por
        # construcción, lo único que le queda son ventas a terceros.
        #
        # Lo que sí puede pasar es un mes SIN CERRAR: sin sus gastos registrados,
        # la base de días de pago (costos y gastos en efectivo) sale en cero o
        # negativa y se suprime como 'sin_compras_a_terceros'. Eso no es
        # intercompañía y ya lo avisa la marca de mes incompleto; se acepta
        # SOLO en un mes marcado así. En un mes cerrado sigue siendo falla.
        for p, fc in cons.items():
            motivo = fc.get('sin_base_dias')
            check(f'consolidado {p}: no se suprime por intercompañía',
                  motivo is None
                  or (motivo == 'sin_compras_a_terceros' and fc.get('mes_incompleto')),
                  f'motivo={motivo}, mes_incompleto={fc.get("mes_incompleto")}')


# ===========================================================================
def pruebas_sobre_facturas():
    """Que los tres importes de cada factura en moneda extranjera se expliquen.

    El ERP guarda el total en moneda local (DocTotal) y en la del documento
    (DocTotalFc), y el tipo de cambio que los une. Si local ≠ documento × tipo
    de cambio, uno de los tres está mal capturado — así apareció una venta de
    2014 con un tipo de cambio absurdo que convertía unos pocos miles de dólares
    en cientos de millones de pesos, que el Total MXN sumaba como cualquier otra
    factura.

    Los tres datos vienen del ERP por separado (DocTotal, DocTotalFc, DocRate);
    ninguno se calcula aquí a partir de los otros. Si se calculara, la
    relación se cumpliría por construcción, y una comprobación que no puede
    fallar no es una.
    """
    import repositorio as repo
    import extraer_facturacion as ef
    cliente = repo.cliente_actual(repo.almacen_por_defecto())
    seccion('Facturas — moneda local, moneda del documento y tipo de cambio')
    for ini in [e.iniciales for e in cliente.empresas_conectadas()]:
        for tipo in ('venta', 'compra'):
            docs = [d for d in ef.cargar(ini, tipo)
                    if d['clase_documento'] == 'normal' and 'total_moneda' in d]
            if not docs:
                continue
            ext = [d for d in docs if (d.get('tipo_cambio') or 1) != 1]
            malos = [d for d in ext
                     if abs(d['total'] - d['total_moneda'] * d['tipo_cambio'])
                     > max(1.0, abs(d['total']) * 0.001)]
            # Cada factura que no cumple se busca en el registro: igual que
            # cuando se dio de alta → conocida; con otros números → cambió y
            # vuelve a ser falla; sin registro → falla nueva.
            nuevos, cambiados = [], []
            for d in malos:
                estado, exc = _registro().tipo_de_cambio(ini, tipo, d)
                fila = {'comprobacion': 'tipo_de_cambio', 'entidad': ini,
                        'referencia': f"{tipo} folio {d['folio']} {d['fecha']}",
                        'detalle': (f"local {d['total']:,.2f} · documento "
                                    f"{d['total_moneda']:,.2f} {d.get('moneda', '')} · "
                                    f"tasa {d['tipo_cambio']}"),
                        'motivo': (exc or {}).get('motivo', ''),
                        'alta': (exc or {}).get('alta', '')}
                if estado == 'conocida':
                    conocida(f"{ini} {tipo} folio {d['folio']} {d['fecha']}: "
                             f"local ≠ documento × tipo de cambio",
                             f"{exc['motivo']} · desde {exc['alta']}")
                    _para_contabilidad.append(dict(fila, estado='conocida'))
                else:
                    (cambiados if estado == 'cambio' else nuevos).append(d)
                    _para_contabilidad.append(dict(
                        fila, estado='CAMBIÓ' if estado == 'cambio' else 'NUEVA'))
            check(f'{ini} {tipo}: local = documento × tipo de cambio '
                  f'({len(ext):,} en moneda extranjera)', not nuevos and not cambiados,
                  ', '.join([f"folio {d['folio']} {d['fecha']}" for d in nuevos[:5]]
                            + [f"folio {d['folio']} {d['fecha']} (excepción con "
                               f"otros números: cambió)" for d in cambiados[:5]]))
            locales = [d for d in docs if (d.get('tipo_cambio') or 1) == 1
                       and not casi(d['total'], d['total_moneda'], 0.01)]
            check(f'{ini} {tipo}: en moneda local los dos importes coinciden',
                  not locales,
                  ', '.join(f"folio {d['folio']}" for d in locales[:5]))


def fuera_de_banda(serie, tolerancia_minima=0.03, factor=4.0, piso=0.05):
    """Meses cuya razón contable/facturado se sale de la banda de la propia
    empresa. `serie` = {periodo: (facturado, contable)}.

    La banda no es fija: cada empresa tiene su diferencia de siempre entre lo
    que factura y lo que reconoce como ingreso (notas, provisiones, ingresos
    sin factura), y alarmar por ella sería ruido. Se toma la MEDIANA de la
    razón y su desviación absoluta mediana —las dos resisten a los meses
    raros—, y se marca lo que se aleje más de max(3 puntos, 4 × desviación).
    Los meses con facturación menor al 5 % de la mediana no se juzgan: ahí la
    razón no significa nada.
    Devuelve [(periodo, razón, mediana, tolerancia)]."""
    import statistics
    fact = [f for f, _ in serie.values() if f and f > 0]
    if len(fact) < 4:
        return []
    med_fact = statistics.median(fact)
    razones = {p: c / f for p, (f, c) in serie.items() if f and f >= piso * med_fact}
    if len(razones) < 4:
        return []
    med = statistics.median(razones.values())
    mad = statistics.median(abs(r - med) for r in razones.values())
    tol = max(tolerancia_minima, factor * mad)
    return [(p, r, med, tol) for p, r in sorted(razones.items()) if abs(r - med) > tol]


def separar_desfases(serie, fuera):
    """(fallas, desfases): dos meses SEGUIDOS que se desvían en sentido
    contrario y que juntos quedan cerca de lo habitual (dentro de MEDIA banda)
    son una factura de un mes reconocida en el siguiente, no un dato que
    falta. Se informan aparte. Con media banda y no la banda entera, un mes
    que de verdad se quedó atrás no se esconde detrás de un vecino que lo
    compensa a medias (pasó con octubre de 2026: un mes muy bajo y el
    siguiente apenas arriba de lo habitual)."""
    por_p = {p: (r, med, tol) for p, r, med, tol in fuera}
    orden = sorted(serie)
    desfase = set()
    for i in range(len(orden) - 1):
        p, q = orden[i], orden[i + 1]
        if p in por_p and q in por_p:
            # No hace falta pedir que se desvíen en sentido contrario: si los
            # dos se salen de la banda hacia el mismo lado, juntos también.
            _, med, tol = por_p[p]
            f = serie[p][0] + serie[q][0]
            c = serie[p][1] + serie[q][1]
            if f and abs(c / f - med) <= tol / 2:
                desfase |= {p, q}
    return ([x for x in fuera if x[0] not in desfase],
            [x for x in fuera if x[0] in desfase])


def intereses_cobrados_por_mes(cuentas, saldos):
    """{periodo: intereses cobrados (haber − debe)} de las cuentas financieras
    cuyo nombre dice intereses que la empresa cobra.

    Se facturan pero se registran como producto financiero, no como ingreso:
    lo facturado se compara contra ingresos MÁS estos intereses. Sin ellos una
    empresa reconocía solo una parte de lo que factura y cada mes sin intereses salía como
    falla (dic-2024, mar-2025)."""
    from erp.clasificador_cuentas import es_interes_cobrado
    cods = {c['codigo'] for c in cuentas.values()
            if not c.get('es_acumulativa') and c.get('clase') == 'FINANCIERO'
            and es_interes_cobrado(c.get('nombre', ''))}
    out = {}
    for s in saldos:
        if s['codigo'] in cods and not s.get('es_apertura'):
            p = f'{s["anio"]:04d}-{s["mes"]:02d}'
            out[p] = out.get(p, 0.0) + s['haber'] - s['debe']
    return out


def pruebas_de_completitud():
    """Lo que ningún cuadre interno puede ver: que falten pólizas.

    1. El saldo de hoy de cada cuenta de activo y pasivo según SAP contra el
       nuestro (lo deja la extracción en extraccion_<EMP>.json).
    2. Lo facturado contra los ingresos contables (más los intereses cobrados,
       que se facturan pero se registran como producto financiero), mes por
       mes, con la banda
       de la propia empresa: un mes cuya contabilidad se quedó atrás (pólizas
       que no se bajaron) se sale de ella. Así se habría visto la caché vieja
       de septiembre y octubre de 2026.
    """
    import repositorio as repo
    import datetime as dt
    cliente = repo.cliente_actual(repo.almacen_por_defecto())
    inis = [e.iniciales for e in cliente.empresas_conectadas()]
    datos = os.path.join(AQUI, 'datos_erp')

    seccion('Completitud — saldo de hoy según SAP contra el nuestro')
    for ini in inis:
        ruta = os.path.join(datos, f'extraccion_{ini}.json')
        if not os.path.exists(ruta):
            print(f'  aviso: {ini} sin informe de la extracción (corre la extracción)')
            continue
        with open(ruta, encoding='utf-8') as fh:
            inf = json.load(fh)
        if not inf.get('disponible'):
            print(f'  aviso: {ini}: el saldo de SAP no estuvo disponible ({inf.get("error", "")})')
            continue
        dif = inf.get('difieren') or []
        futuras = inf.get('polizas_futuras') or 0
        check(f'{ini}: {inf.get("cuentas_revisadas", 0)} cuentas de activo y pasivo '
              f'coinciden con el saldo de SAP', not dif,
              f'{len(dif)} no coinciden, p. ej. ' + ', '.join(
                  f'{c} (nuestro {n:,.2f} · SAP {v:,.2f})' for c, n, v in dif[:3])
              + (f' · hay {futuras} póliza(s) con fecha futura' if futuras else ''))

    seccion('Completitud — facturado contra ingresos contables')
    hoy = dt.date.today()
    actual = f'{hoy.year:04d}-{hoy.month:02d}'
    desde = f'{hoy.year - 2:04d}-{hoy.month:02d}'
    import extraer_facturacion as ef
    for ini in inis:
        cuentas, saldos = mk.cargar_empresa(ini)
        intereses = intereses_cobrados_por_mes(cuentas, saldos)
        facturado = {}
        for d in ef.cargar(ini, 'venta'):
            if d.get('clase_documento') == 'normal' and d.get('anio'):
                p = f'{d["anio"]:04d}-{d["mes"]:02d}'
                facturado[p] = facturado.get(p, 0.0) + (d.get('subtotal') or 0.0)
        serie = {}
        for p in sorted(facturado):
            if not (desde <= p < actual):        # el mes en curso todavía se llena
                continue
            a, m = map(int, p.split('-'))
            serie[p] = (facturado[p], av.estado_resultados(saldos, cuentas, a, m)['ingresos']
                        + intereses.get(p, 0.0))
        fuera, desfases = separar_desfases(serie, fuera_de_banda(serie))
        if desfases:
            print(f'  {ini}: desfase de un mes entre factura e ingreso (no es falla): '
                  + ', '.join(f'{p} {r:.0%}' for p, r, _, _ in desfases))
        for p, r, med, tol in fuera:
            _para_contabilidad.append({
                'estado': 'NUEVA', 'comprobacion': 'facturado_contra_ingresos',
                'entidad': ini, 'referencia': p,
                'detalle': f'contable/facturado {r:.1%}; lo habitual {med:.1%} ± {tol:.1%}',
                'motivo': '', 'alta': ''})
        check(f'{ini}: lo contable sigue a lo facturado ({len(serie)} meses)', not fuera,
              ', '.join(f'{p} {r:.0%} (habitual {med:.0%})' for p, r, med, _ in fuera[:6]))


def pruebas_intercompania():
    """Lo que A le facturó a B contra lo que B le compró a A, por pareja y mes.

    Ver cuadre_intercompania: tolerancia max(1 %, 50 mil), el desfase de un mes
    se informa aparte, y cada mes que no cuadra se explica factura por factura.
    La consolidación solo es correcta si las dos partes cuadran: lo que una
    registró y la otra no queda dentro del grupo como si fuera con terceros.
    """
    import repositorio as repo
    import datetime as dt
    import cuadre_intercompania as ci
    cliente = repo.cliente_actual(repo.almacen_por_defecto())
    inis = [e.iniciales for e in cliente.empresas_conectadas()]
    hoy = dt.date.today()
    actual = f'{hoy.year:04d}-{hoy.month:02d}'
    desde = f'{hoy.year - 2:04d}-{hoy.month:02d}'
    seccion('Intercompañía — lo que una facturó a otra contra lo que la otra le compró')
    res = ci.cuadre(ci.cargar(cliente, inis), desde, actual)
    revisar_cuadre_ic(res)


def revisar_cuadre_ic(res):
    """Las comprobaciones sobre un cuadre ya calculado (separado para poder
    probarlo con un cuadre sintético)."""
    import cuadre_intercompania as ci
    for d in res['desfases']:
        print(f"  {d['vendedor']}→{d['comprador']}: desfase de un mes en {d['periodo']} "
              f"({d['diferencia']:+,.0f}; no es falla)")
    for par, meses in res['parejas'].items():
        nuevas = []
        for p, m in meses.items():
            if m['estado'] != 'falla':
                continue
            estado, exc = _registro().diferencia('cuadre_intercompania',
                                                 {'pareja': par, 'periodo': p},
                                                 m['diferencia'])
            fila = {'comprobacion': 'cuadre_intercompania', 'entidad': par,
                    'referencia': p,
                    'detalle': (f"vendido {m['venta']:,.2f} · comprado {m['compra']:,.2f} · "
                                f"diferencia {m['diferencia']:,.2f} · "
                                + ' · '.join(ci.resumir(m['partidas']))),
                    'motivo': (exc or {}).get('motivo', ''),
                    'alta': (exc or {}).get('alta', '')}
            if estado == 'conocida':
                conocida(f'{par} {p}: lo facturado no cuadra con lo comprado',
                         f"{exc['motivo']} · desde {exc['alta']}")
                _para_contabilidad.append(dict(fila, estado='conocida'))
            else:
                nuevas.append((p, m))
                _para_contabilidad.append(dict(
                    fila, estado='CAMBIÓ' if estado == 'cambio' else 'NUEVA'))
        check(f'{par}: lo facturado cuadra con lo comprado ({len(meses)} meses)',
              not nuevas,
              ' · '.join(f"{p} {m['diferencia']:+,.0f} ({'; '.join(ci.resumir(m['partidas']))})"
                         for p, m in nuevas[:4]) + (' …' if len(nuevas) > 4 else ''))
    # Las facturas que no encontraron su par van a la lista aunque su mes
    # cuadre: si pesan, ya hicieron fallar el mes; si no, sigue siendo un folio
    # que un lado tiene y el otro no.
    for x in res['sin_par']:
        venta = x['lado'] == 'venta'
        _para_contabilidad.append({
            'estado': 'SIN PAR', 'comprobacion': 'factura_ic_sin_par',
            'entidad': f"{x['vendedor']}→{x['comprador']}", 'referencia': x['periodo'],
            'detalle': (f"{'venta sin compra' if venta else 'compra sin venta'}: "
                        f"folio {x['folio']} · ref {x['ref'] or '—'} · {x['fecha']} · "
                        f"{x['importe']:,.2f}"),
            'motivo': '', 'alta': ''})
    if res['sin_par']:
        print(f"  {len(res['sin_par'])} factura(s) IC sin su par en la ventana "
              f"(van a la lista para Contabilidad)")


def pruebas_flujo():
    """El estado de flujo de efectivo (finanzas/flujo_efectivo) contra sí
    mismo y contra los otros estados, mes por mes y en cada entidad:
      · cuadra AL PESO con el Δ de caja y bancos (sin residuo);
      · operación + inversión + financiamiento = Δ efectivo;
      · su utilidad es la del Estado de Resultados;
      · el «flujo de operación» de los indicadores es su sección de operación;
      · el flujo libre de los indicadores es el del estado (una sola definición).
    Las cuentas que ninguna regla reconoce se nombran, sin contar como falla:
    su movimiento ya está en «sin clasificar», visible."""
    base = os.path.dirname(AQUI)
    with open(os.path.join(base, 'dashboard', 'finanzas.json'), encoding='utf-8') as fh:
        fin = json.load(fh)
    with open(os.path.join(base, 'dashboard', 'kpis.json'), encoding='utf-8') as fh:
        kp = json.load(fh)
    revisar_flujo(fin, kp)


def revisar_flujo(fin, kp):
    seccion('Estado de flujo de efectivo — cuadra con la caja y con los otros estados')
    flujo = fin.get('flujo') or {}
    check('hay estado de flujo', bool(flujo))
    G = kp.get('clave_grupo')
    sin = set()
    for ent, est in flujo.items():
        er = (fin.get('consolidado') or {}) if ent == '__CONSOL__' else \
            ((fin.get('resultados') or {}).get(ent) or {})
        serie = {f['periodo']: f for f in (kp.get('series') or {}).get(
            G if ent == '__CONSOL__' else ent, [])}
        malos, secc, util, ind, libre = [], [], [], [], []
        for p, f in est.items():
            if abs(f['residuo']) > 0.5:
                malos.append(f"{p} {f['residuo']:,.2f}")
            if abs(f['operacion'] + f['inversion'] + f['financiamiento']
                   - f['delta_efectivo']) > 0.5:
                secc.append(p)
            r = er.get(p)
            neta = (r.get('resultados') or {}).get('neta') if ent == '__CONSOL__' and r \
                else (r or {}).get('neta')
            if neta is not None and abs(neta - f['utilidad_neta']) > 1.0:
                util.append(f"{p} {f['utilidad_neta']:,.0f} vs {neta:,.0f}")
            k = serie.get(p)
            if k and not k.get('es_apertura') and (
                    k.get('flujo_operacion_estado') is None
                    or abs(k['flujo_operacion_estado'] - f['operacion']) > 0.5):
                ind.append(p)
            if k and not k.get('es_apertura') and 'fcf_empresa' in f and (
                    k.get('fcf') is None or abs(k['fcf'] - f['fcf_empresa']) > 0.5):
                libre.append(p)
            sin |= {f'{ent}:{c}' for c in f.get('cuentas_sin_clasificar', [])}
        n = len(est)
        check(f'{ent}: el flujo cuadra al peso con el cambio en caja ({n} meses)', not malos,
              ', '.join(malos[:5]))
        check(f'{ent}: operación + inversión + financiamiento = Δ efectivo', not secc,
              ', '.join(secc[:5]))
        check(f'{ent}: la utilidad del flujo es la del Estado de Resultados', not util,
              ', '.join(util[:5]))
        check(f'{ent}: el flujo de operación de los indicadores es el del estado', not ind,
              ', '.join(ind[:5]))
        check(f'{ent}: el flujo libre de los indicadores es el del estado', not libre,
              ', '.join(libre[:5]))
    if sin:
        print(f'  {len(sin)} cuenta(s) sin clasificar en el flujo (van a su renglón, '
              f'visibles): {", ".join(sorted(sin)[:12])}')


# ===========================================================================
if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    faltan = []
    try:
        pruebas_sobre_datos_reales()
    except FileNotFoundError as e:
        faltan.append(e.filename)
    try:
        pruebas_sobre_facturas()
    except FileNotFoundError as e:
        faltan.append(e.filename)
    try:
        pruebas_de_completitud()
    except FileNotFoundError as e:
        faltan.append(e.filename)
    try:
        pruebas_intercompania()
    except FileNotFoundError as e:
        faltan.append(e.filename)
    try:
        pruebas_sobre_kpis()
    except FileNotFoundError as e:
        faltan.append(f'{e.filename} (se genera con: python dashboard/exportar_kpis.py)')
    try:
        pruebas_flujo()
    except FileNotFoundError as e:
        faltan.append(e.filename)

    print('\n' + '=' * 72)
    for f in faltan:
        print(f' No se pudo comprobar, falta: {f}')
    if _conocidas:
        print(f' {len(_conocidas)} EXCEPCION(ES) CONOCIDA(S) — no cuentan como falla; '
              f'siguen en la lista para Contabilidad:')
        for c in _conocidas:
            print(f'   · {c}')
    sin_uso = REGISTRO.sin_usar() if REGISTRO else []
    if sin_uso:
        print(f' {len(sin_uso)} excepción(es) del registro YA NO FALLAN (¿se corrigieron?); '
              f'quítalas del registro:')
        for e in sin_uso:
            print(f"   · {e['id']}")
    if _para_contabilidad:
        import csv
        rep_dir = os.path.join(os.path.dirname(AQUI), 'reportes')
        os.makedirs(rep_dir, exist_ok=True)
        ruta_lista = os.path.join(rep_dir, 'datos_para_contabilidad.csv')
        with open(ruta_lista, 'w', newline='', encoding='utf-8-sig') as fh:
            w = csv.DictWriter(fh, fieldnames=['estado', 'comprobacion', 'entidad',
                                               'referencia', 'detalle', 'motivo', 'alta'])
            w.writeheader()
            w.writerows(_para_contabilidad)
        print(f' Lista para Contabilidad: {ruta_lista} ({len(_para_contabilidad)} renglones)')
    total = _pasadas + len(_fallos)
    if _fallos:
        print(f' {len(_fallos)} DE {total} COMPROBACIONES FALLARON')
        for f in _fallos[:40]:
            print(f'   · {f}')
        if len(_fallos) > 40:
            print(f'   … y {len(_fallos) - 40} más')
        raise SystemExit(1)
    print(f' {total} COMPROBACIONES SOBRE LOS DATOS, TODAS PASARON')
    print('=' * 72)
