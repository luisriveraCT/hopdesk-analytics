"""
Pruebas de la extracción completa y verificada (RENT6 P0) — SOLO DATOS SINTÉTICOS, sin red.

Lo que se prueba, con un SAP falso:
  1. La primera corrida baja todo y guarda, con cada mes, los números de sus
     pólizas.
  2. Una corrida sin cambios en SAP reusa todo menos los meses recientes, que
     se bajan siempre.
  3. UN CAMBIO SEMBRADO EN UN MES VIEJO SE DETECTA: el mes se vuelve a bajar,
     el informe dice qué cuentas cambiaron y cuánto, y los saldos de los meses
     siguientes arrastran el cambio.
  4. Una caché de antes (sin números de póliza) se vuelve a bajar entera.
  5. Si lo que se baja de un mes no trae las pólizas que el índice dice, se
     reintenta una vez y, si sigue faltando, se detiene (nunca datos parciales).
  6. Un cambio en un año anterior al periodo extraído cambia la apertura.
  7. Las pólizas de cierre y reapertura están en el índice y no causan una
     recarga falsa (sus importes siguen sin sumarse).
  8. La completitud contra el saldo de hoy de SAP: detecta la convención de
     signo y señala la cuenta que no coincide.
  9. La bitácora de actualizaciones anota QUÉ cuentas cambiaron.
 10. Facturado contra ingresos: la banda de la empresa marca el mes atrasado
     y no confunde un desfase de un mes con un dato que falta.
 11. El índice INCREMENTAL: la corrida normal solo pide las pólizas nuevas;
     el índice completo se baja la primera vez, cada semana y cuando el
     conteo sin filtro no cuadra (por ejemplo, si algo se borró); y el estado
     del índice no avanza si la corrida se cae a la mitad.

    python finanzas/prueba_extraccion_completa.py
"""
import copy
import json
import os
import shutil
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
for _p in (AQUI, os.path.join(AQUI, 'erp'), os.path.join(AQUI, 'configuracion')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
sys.modules.setdefault('boto3', None)
sys.stdout.reconfigure(encoding='utf-8')

import datetime as dt                                            # noqa: E402
import sap_b1                                                    # noqa: E402
import bitacora_actualizaciones as ba                            # noqa: E402

HOY = (2021, 6)


def _p(jdt, fecha, lineas, origen='ttJournalEntry'):
    return {'JdtNum': jdt, 'ReferenceDate': fecha, 'OriginalJournal': origen,
            'JournalEntryLines': [{'AccountCode': c, 'Debit': d, 'Credit': h}
                                  for c, d, h in lineas]}


BASE = [
    _p(1, '2019-11-10', [('1100', 500, 0), ('3100', 0, 500)]),          # antes del periodo
    _p(2, '2020-12-31', [('6100', 0, 50), ('3100', 50, 0)], 'ttClosingBalance'),
    _p(3, '2021-01-01', [('6100', 50, 0), ('3100', 0, 50)], 'ttOpeningBalance'),
    _p(4, '2021-01-15', [('6100', 100, 0), ('1100', 0, 100)]),
    _p(5, '2021-02-15', [('6100', 80, 0), ('1100', 0, 80)]),
    _p(6, '2021-03-15', [('6100', 70, 0), ('1100', 0, 70)]),
    _p(7, '2021-04-15', [('4100', 0, 300), ('1100', 300, 0)]),
    _p(8, '2021-05-15', [('6100', 60, 0), ('1100', 0, 60)]),
    _p(9, '2021-06-02', [('6100', 10, 0), ('1100', 0, 10)]),
]


class SAP:
    def __init__(self, polizas, saldo_actual=None, signo=1):
        self.iniciales = 'AA'
        self.polizas = polizas
        self.bajadas = []                 # qué meses se bajaron con sus líneas
        self.truncar = {}                 # {'AAAA-MM': veces que se trunca}
        self.saldo_actual = saldo_actual
        self.signo = signo
        self.indices_completos = 0       # cuántas veces se pidió el índice completo
        self.incrementales = 0
        self.perder = {}                  # {JdtNum: veces que el índice no lo trae}
        self.maximo_extra = 0             # SAP dice tener un número más alto
        self.repetir = False              # el índice trae un número dos veces

    def contar(self, endpoint, filtro=None):
        raise AssertionError('el conteo de pólizas no da el total en este servidor')

    def get_por_llave(self, endpoint, llave, select, desde=None, pagina=500):
        if desde is None:
            self.indices_completos += 1
        else:
            self.incrementales += 1
        out = []
        for p in sorted(self.polizas, key=lambda x: x['JdtNum']):
            n = p['JdtNum']
            if desde is not None and n <= desde:
                continue
            if self.perder.get(n):
                self.perder[n] -= 1
                continue
            out.append({'JdtNum': n, 'ReferenceDate': p['ReferenceDate']})
        if self.repetir and out:
            out.append(dict(out[-1]))
        return out

    def maximo(self, endpoint, llave):
        return max(p['JdtNum'] for p in self.polizas) + self.maximo_extra

    def get_todo(self, endpoint, select=None, filtro=None, orderby=None, **k):
        if endpoint == 'ChartOfAccounts':
            if self.saldo_actual is None:
                raise RuntimeError('-3000 sin permiso')
            # como el servidor real: CurrentBalance no existe (HTTP 400)
            if 'Balance' not in (select or []) or 'CurrentBalance' in (select or []):
                raise PermissionError("ChartOfAccounts: HTTP 400 — Property "
                                      "'CurrentBalance' of 'ChartOfAccount' is invalid")
            return [{'Code': c, 'Balance': self.signo * v}
                    for c, v in self.saldo_actual.items()]
        assert filtro is not None, 'el índice ya no se baja sin filtro'
        assert not filtro.startswith('JdtNum gt '), 'el incremental va por llave'
        fechas = [x.split("'")[1] for x in filtro.split(' and ')]
        if ' lt ' in filtro:
            sel = [p for p in self.polizas if p['ReferenceDate'] < fechas[0]]
            self.bajadas.append('apertura')
        else:
            sel = [p for p in self.polizas if fechas[0] <= p['ReferenceDate'] <= fechas[1]]
            mes = fechas[0][:7]
            self.bajadas.append(mes)
            if self.truncar.get(mes):
                self.truncar[mes] -= 1
                sel = sel[:-1]
        return copy.deepcopy(sel)


FECHA = dt.date(2021, 6, 10)


def _correr(sap, cache, fecha=FECHA):
    inf = {}
    saldos = sap_b1.extraer_saldos_por_mes(sap, desde_anio=2021, cache_dir=cache,
                                           informe=inf, hoy=HOY, hoy_fecha=fecha)
    return saldos, inf


def _saldo(saldos, cta, a, m):
    return next(s for s in saldos if s['codigo'] == cta and s['anio'] == a and s['mes'] == m)


# ---------------------------------------------------------------------------
def prueba_corridas_y_mes_viejo():
    cache = tempfile.mkdtemp()
    try:
        sap = SAP(copy.deepcopy(BASE))
        saldos, inf = _correr(sap, cache)
        assert sorted(sap.bajadas) == ['2021-01', '2021-02', '2021-03', '2021-04', '2021-05',
                                       '2021-06', 'apertura'], sap.bajadas
        assert all(m == 'nuevo' for _, m in inf['bajados'])
        assert os.path.exists(os.path.join(cache, 'idx_AA_202103.json'))
        # el cierre y la reapertura no se suman: 6100 de enero = 100, no 150
        assert _saldo(saldos, '6100', 2021, 1)['debe'] == 100
        assert _saldo(saldos, '1100', 2021, 6)['saldo_final'] == 500 - 100 - 80 - 70 + 300 - 60 - 10

        # 2. Sin cambios: solo los dos meses recientes.
        sap.bajadas.clear()
        saldos, inf = _correr(sap, cache)
        assert sorted(sap.bajadas) == ['2021-05', '2021-06'], sap.bajadas
        assert inf['reusados'] == 4 and not inf['cambios']

        # 3. Un cambio sembrado en un mes VIEJO (marzo) se detecta.
        sap.polizas.append(_p(10, '2021-03-28', [('6100', 1_000, 0), ('2100', 0, 1_000)]))
        sap.bajadas.clear()
        saldos, inf = _correr(sap, cache)
        assert sorted(sap.bajadas) == ['2021-03', '2021-05', '2021-06'], sap.bajadas
        cambio = next(c for c in inf['cambios'] if c['periodo'] == '2021-03')
        assert cambio['motivo'] == 'cambió en SAP' and cambio['polizas_nuevas'] == 1
        assert ['6100', 1000.0, 0.0] in cambio['cuentas'] and ['2100', 0.0, 1000.0] in cambio['cuentas']
        assert _saldo(saldos, '6100', 2021, 3)['debe'] == 1070
        assert _saldo(saldos, '2100', 2021, 3)['saldo_final'] == -1000
        # el saldo de junio de la 6100 arrastra el cambio de marzo
        assert _saldo(saldos, '6100', 2021, 6)['saldo_final'] == 100 + 80 + 1070 + 60 + 10, \
            'el cambio no se arrastró a los meses siguientes'

        # 4. Una caché de antes, sin números de póliza, se vuelve a bajar.
        os.remove(os.path.join(cache, 'idx_AA_202102.json'))
        sap.bajadas.clear()
        _, inf = _correr(sap, cache)
        assert '2021-02' in sap.bajadas
        assert ['2021-02', 'sin índice en caché'] in inf['bajados']
    finally:
        shutil.rmtree(cache)


def prueba_truncamiento():
    cache = tempfile.mkdtemp()
    try:
        sap = SAP(copy.deepcopy(BASE))
        sap.truncar['2021-02'] = 1                     # una vez: el reintento lo arregla
        saldos, _ = _correr(sap, cache)
        assert sap.bajadas.count('2021-02') == 2
        assert _saldo(saldos, '6100', 2021, 2)['debe'] == 80
        shutil.rmtree(cache)
        cache = tempfile.mkdtemp()
        sap = SAP(copy.deepcopy(BASE))
        sap.truncar['2021-02'] = 5                     # siempre trunca: se detiene
        try:
            _correr(sap, cache)
            raise AssertionError('debió detenerse con datos parciales')
        except RuntimeError as e:
            assert 'se truncó' in str(e) and '2021-02' in str(e)
    finally:
        shutil.rmtree(cache, ignore_errors=True)


def prueba_apertura_cambia():
    cache = tempfile.mkdtemp()
    try:
        sap = SAP(copy.deepcopy(BASE))
        _correr(sap, cache)
        sap.polizas.append(_p(11, '2019-05-05', [('1200', 40, 0), ('3100', 0, 40)]))
        sap.bajadas.clear()
        saldos, inf = _correr(sap, cache)
        assert 'apertura' in sap.bajadas
        c = next(c for c in inf['cambios'] if c['periodo'] == 'apertura<2021')
        assert ['1200', 40.0, 0.0] in c['cuentas']
        assert _saldo(saldos, '1200', 2020, 12)['saldo_final'] == 40
    finally:
        shutil.rmtree(cache)


def prueba_completitud_saldo_sap():
    cuentas = [{'codigo': '1100', 'clase': 'ACTIVO'}, {'codigo': '2100', 'clase': 'PASIVO'},
               {'codigo': '6100', 'clase': 'GASTO'}]
    saldos = [{'codigo': '1100', 'anio': 2021, 'mes': 6, 'saldo_final': 480.0},
              {'codigo': '1100', 'anio': 2021, 'mes': 5, 'saldo_final': 1.0},
              {'codigo': '2100', 'anio': 2021, 'mes': 6, 'saldo_final': -1000.0}]
    for signo in (1, -1):
        r = sap_b1.comparar_con_saldo_actual(
            SAP([], {'1100': 480.0, '2100': -1000.0, '6100': 999.0}, signo), cuentas, saldos)
        assert r['disponible'] and r['signo_sap'] == signo and not r['difieren'], r
        assert r['cuentas_revisadas'] == 2, 'las de resultados no se comparan'
    r = sap_b1.comparar_con_saldo_actual(SAP([], {'1100': 480.0, '2100': -1250.0}), cuentas, saldos)
    assert r['difieren'] == [['2100', -1000.0, -1250.0]], r
    r = sap_b1.comparar_con_saldo_actual(SAP([], None), cuentas, saldos)
    assert not r['disponible'] and '-3000' in r['error']


def prueba_bitacora_dice_cuentas():
    tmp = tempfile.mkdtemp()
    viejos = ba.DATOS, ba.ESTADO, ba.LOG
    try:
        ba.DATOS, ba.ESTADO, ba.LOG = tmp, os.path.join(tmp, 'e.json'), os.path.join(tmp, 'l.jsonl')
        saldos = [{'codigo': '6100', 'anio': 2021, 'mes': 3, 'debe': 70.0, 'haber': 0.0},
                  {'codigo': '1100', 'anio': 2021, 'mes': 3, 'debe': 0.0, 'haber': 70.0}]
        ruta = os.path.join(tmp, 'saldos_AA.json')
        json.dump(saldos, open(ruta, 'w'))
        assert ba.comparar(['AA'])[0]['tipo'] == 'CARGA_INICIAL'
        saldos += [{'codigo': '2100', 'anio': 2021, 'mes': 3, 'debe': 0.0, 'haber': 1000.0}]
        saldos[0]['debe'] = 1070.0
        json.dump(saldos, open(ruta, 'w'))
        ev = ba.comparar(['AA'])
        assert len(ev) == 1 and ev[0]['periodo'] == '2021-03', ev
        assert ev[0]['n_cuentas_cambiadas'] == 2
        assert ev[0]['cuentas'][0][0] in ('6100', '2100') and ['6100', 1000.0, 0.0] in ev[0]['cuentas']
        assert ev[0]['post_cierre'] is True, 'un mes de hace años es corrección post-cierre'
        linea = open(ba.LOG, encoding='utf-8').read().splitlines()[-1]
        assert '6100' in linea, 'el log no guardó las cuentas'
        # Una huella de antes (sin detalle) no truena: dice que no sabe qué cuentas.
        assert ba.cuentas_que_cambiaron({'hash': 'x'}, {'detalle': {}}) is None
    finally:
        ba.DATOS, ba.ESTADO, ba.LOG = viejos
        shutil.rmtree(tmp)


def prueba_facturado_contra_ingresos():
    import verificar_datos as vd
    serie = {f'2026-{m:02d}': (100.0, 96.0) for m in range(1, 9)}
    serie['2026-09'] = (100.0, 45.0)                         # la contabilidad se quedó atrás
    serie['2026-03'], serie['2026-04'] = (100.0, 110.0), (100.0, 82.0)   # desfase de un mes
    fallas, desfases = vd.separar_desfases(serie, vd.fuera_de_banda(serie))
    assert [p for p, *_ in fallas] == ['2026-09'], fallas
    assert sorted(p for p, *_ in desfases) == ['2026-03', '2026-04'], desfases
    # Una compensación A MEDIAS no esconde al mes atrasado: lo habitual 96 %
    # ± 12; septiembre 66 % y octubre 110 % juntos dan 88 %, dentro de la banda
    # pero no de media banda → los dos son falla, no desfase.
    serie = {f'2026-{m:02d}': (100.0, 93.0 if m % 2 else 99.0) for m in range(1, 9)}
    serie['2026-09'], serie['2026-10'] = (100.0, 66.0), (100.0, 110.0)
    fallas, desfases = vd.separar_desfases(serie, vd.fuera_de_banda(serie))
    assert sorted(p for p, *_ in fallas) == ['2026-09', '2026-10'] and not desfases, (fallas, desfases)
    assert vd.fuera_de_banda({'2026-01': (100.0, 96.0)}) == [], 'con poca historia no se juzga'


def prueba_indice_siempre_completo():
    cache = tempfile.mkdtemp()
    try:
        sap = SAP(copy.deepcopy(BASE))
        _, inf = _correr(sap, cache)
        assert inf['indice'] == 'completo (primera vez)' and sap.indices_completos == 1
        # Cada corrida baja el índice COMPLETO; un cambio en un mes viejo entra
        # como póliza nueva y se detecta.
        sap.polizas.append(_p(10, '2021-02-20', [('6100', 5, 0), ('1100', 0, 5)]))
        sap.bajadas.clear()
        _, inf = _correr(sap, cache, FECHA + dt.timedelta(days=1))
        assert inf['indice'] == 'completo' and sap.indices_completos == 2, inf['indice']
        assert sap.incrementales == 0, 'ya no hay incremental'
        assert '2021-02' in sap.bajadas and ['2021-02', 'cambió en SAP'] in inf['bajados']
        # No llega al número máximo de SAP: se cortó, no se sigue.
        sap.maximo_extra = 1
        try:
            _correr(sap, cache, FECHA + dt.timedelta(days=2))
            raise AssertionError('debió detenerse: no llegó al máximo')
        except RuntimeError as e:
            assert 'se cortó' in str(e), e
        sap.maximo_extra = 0
        # Una página que una vez no trae un número ya visto se vuelve a pedir.
        sap.perder = {5: 1}
        _, inf = _correr(sap, cache, FECHA + dt.timedelta(days=3))
        assert inf['indice'] == 'completo' and sap.perder == {5: 0}
        # Un número ya visto que NO vuelve (o algo se borró en SAP): se detiene.
        sap.perder = {6: 5}
        try:
            _correr(sap, cache, FECHA + dt.timedelta(days=4))
            raise AssertionError('debió detenerse: falta una póliza ya vista')
        except RuntimeError as e:
            assert 'ya no aparecen' in str(e) and '6' in str(e), e
        sap.perder = {}
        # Números repetidos: tampoco se sigue.
        sap.repetir = True
        try:
            _correr(sap, cache, FECHA + dt.timedelta(days=4))
            raise AssertionError('debió detenerse: números repetidos')
        except RuntimeError as e:
            assert 'repetidos' in str(e), e
        sap.repetir = False
        # Los huecos de numeración que ya existían no son falla (SAP comparte la
        # numeración con otros documentos): solo un número que desaparece.
        sap.polizas.append(_p(30, '2021-05-20', [('6100', 1, 0), ('1100', 0, 1)]))
        _, inf = _correr(sap, cache, FECHA + dt.timedelta(days=5))
        assert inf['indice'] == 'completo', 'el hueco 11..29 no es falla'
        _, inf = _correr(sap, cache, FECHA + dt.timedelta(days=6))
        assert inf['indice'] == 'completo', 'ni cuando ya estaba en la corrida anterior'
        # Si la corrida se cae a la mitad, el estado del índice NO avanza: la
        # siguiente no se salta lo que no se alcanzó a bajar.
        ruta = os.path.join(cache, 'indice_AA.json')
        antes = open(ruta, encoding='utf-8').read()
        sap.polizas.append(_p(31, '2021-01-20', [('6100', 7, 0), ('1100', 0, 7)]))
        sap.truncar['2021-01'] = 5
        try:
            _correr(sap, cache, FECHA + dt.timedelta(days=10))
            raise AssertionError('debió detenerse')
        except RuntimeError:
            pass
        assert open(ruta, encoding='utf-8').read() == antes, 'el estado avanzó tras una falla'
        sap.truncar.clear()
        sap.bajadas.clear()
        _, inf = _correr(sap, cache, FECHA + dt.timedelta(days=10))
        assert '2021-01' in sap.bajadas, 'se saltó el mes que no alcanzó a bajar'
    finally:
        shutil.rmtree(cache)


def prueba_paginacion_por_llave():
    """Los métodos reales de la sesión, contra una capa HTTP falsa."""
    class Resp:
        def __init__(self, v, code=200):
            self.status_code, self._v, self.text = code, v, ''

        def json(self):
            return {'value': self._v}
    nums = list(range(1, 1301))
    pedidas = []

    def get(url, params=None, headers=None):
        pedidas.append(dict(params or {}))
        if url.endswith('/$count'):             # lo que da el servidor real: basura
            r = Resp([])
            r.text = '387'
            return r
        p = params or {}
        if p.get('$orderby') == 'JdtNum desc':
            return Resp([{'JdtNum': max(nums)}])
        if 'JdtNum gt' in p.get('$filter', ''):
            ult = int(p['$filter'].split()[-1])
            resto = [n for n in nums if n > ult]
            corte = 137 if ult < 0 else p['$top']          # la primera llega corta
            return Resp([{'JdtNum': n, 'ReferenceDate': '2021-01-01'} for n in resto[:corte]])
        return Resp([{'JdtNum': n} for n in nums[p.get('$skip', 0):p.get('$skip', 0) + 500]])
    ses = object.__new__(sap_b1.SesionSAP)
    ses.config = {'url': 'http://sap'}
    ses._get = get
    filas = ses.get_por_llave('JournalEntries', 'JdtNum', ['JdtNum', 'ReferenceDate'])
    assert [f['JdtNum'] for f in filas] == nums, 'una página corta no debe detenerla'
    assert all(p.get('$top') == 500 and p.get('$orderby') == 'JdtNum' for p in pedidas)
    assert ses.maximo('JournalEntries', 'JdtNum') == 1300
    assert [f['JdtNum'] for f in ses.get_por_llave(
        'JournalEntries', 'JdtNum', ['JdtNum'], desde=1290)] == list(range(1291, 1301))
    # get_todo sin filtro: el conteo solo donde está probado. En pólizas (y en
    # lo que no se ha medido) no se usa; en facturas sí, y su basura detiene.
    assert len(ses.get_todo('JournalEntries', select=['JdtNum'])) == 1300
    assert len(ses.get_todo('BusinessPartners', select=['JdtNum'])) == 1300
    try:
        ses.get_todo('Invoices', select=['JdtNum'])
        raise AssertionError('en facturas el conteo sí se comprueba')
    except RuntimeError as e:
        assert 'descarga incompleta' in str(e)
    # números que no avanzan: no se puede seguir por llave
    ses._get = lambda url, params=None, headers=None: Resp([{'JdtNum': 5}])
    try:
        ses.get_por_llave('JournalEntries', 'JdtNum', ['JdtNum'], desde=10)
        raise AssertionError('debió detenerse')
    except RuntimeError as e:
        assert 'no son mayores' in str(e)
    ses._get = lambda url, params=None, headers=None: Resp([], 401)
    for f in (lambda: ses.get_por_llave('JournalEntries', 'JdtNum', ['JdtNum']),
              lambda: ses.maximo('JournalEntries', 'JdtNum')):
        try:
            f()
            raise AssertionError('debió fallar el HTTP')
        except PermissionError:
            pass


def correr() -> bool:
    casos = [prueba_corridas_y_mes_viejo, prueba_truncamiento, prueba_apertura_cambia,
             prueba_completitud_saldo_sap, prueba_bitacora_dice_cuentas,
             prueba_facturado_contra_ingresos, prueba_indice_siempre_completo,
             prueba_paginacion_por_llave]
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
