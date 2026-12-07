"""Pruebas de RENT15: periodos, avisos y glosario del tablero.

- D6: con el corte en un mes incompleto, el titular, «Contra meta» y «Empresa
  por empresa» dan el MISMO valor de cada indicador de saldo (el del último
  mes completo) y lo dicen; los de flujo siguen en el mes elegido.
- D7: Estados Financieros sabe qué meses del periodo están incompletos.
- Los avisos de exportar_finanzas viajan como código y tienen su clave en ES
  y EN; el verificador de idiomas lo exige (y el de los renglones del flujo).
- D9 y glosario: una sola entrada de 12 meses, y las entradas G1-G7.

El JavaScript se prueba con node, tomando las funciones de la plantilla tal
cual (como prueba_flujo_efectivo.prueba_titular_mes_completo).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
DASH = os.path.join(RAIZ, 'dashboard')
sys.path.insert(0, AQUI)
sys.path.insert(0, DASH)


def _plantilla():
    return open(os.path.join(DASH, 'plantilla.html'), encoding='utf-8').read().replace('\r\n', '\n')


def _funcion(s, nombre):
    """El texto de `function nombre(` hasta la siguiente definición de nivel
    superior (otra función, un comentario de bloque o una constante)."""
    i = s.index('\nfunction ' + nombre + '(') + 1
    m = re.compile(r'^(function |/\*|const |let |document\.)', re.M).search(s, i + 10)
    return s[i:m.start()]


def _node(js):
    node = shutil.which('node')
    assert node, 'hace falta node para probar el JavaScript del tablero'
    with tempfile.TemporaryDirectory() as tmp:
        ruta = os.path.join(tmp, 'a.js')
        with open(ruta, 'w', encoding='utf-8') as fh:
            fh.write(js)
        r = subprocess.run([node, ruta], capture_output=True, text=True, encoding='utf-8',
                           timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout.strip().splitlines()[-1])


# Grupo y dos empresas. 2030-11 está incompleto en G y en AA (no en BB).
# Deuda neta / EBITDA y ROIC son de saldo; margen EBITDA es de flujo.
ARNES = r"""
const KP = {empresa: 'G', periodo: '2030-11', base: 'mes'};
const fila = (p, dne, roic, me, inc) => ({periodo: p, ingresos: 10, ebitda: 4, utilidad_neta: 2,
  mes_incompleto: !!inc, r: {deuda_neta_ebitda: dne, roic: roic, margen_ebitda: me,
  spread_roic_wacc: roic - 0.1}});
const KPIS = {
  clave_grupo: 'G', empresas: ['AA', 'BB'], holgura_semaforo: 0.1,
  catalogo: {
    margen_ebitda: {nombre: 'Margen EBITDA', unidad: '%', mayor_mejor: true, destacado: true},
    roic: {nombre: 'ROIC', unidad: '%', mayor_mejor: true, destacado: true, saldo: true},
    spread_roic_wacc: {nombre: 'Spread', unidad: 'pp', mayor_mejor: true, destacado: true, saldo: true},
    deuda_neta_ebitda: {nombre: 'Deuda neta / EBITDA', unidad: 'x', mayor_mejor: false,
                        destacado: true, saldo: true},
  },
  series: {
    G:  [fila('2030-10', 2.25, 0.15, 0.30), fila('2030-11', 3.03, 0.40, 0.45, true)],
    AA: [fila('2030-10', 1.10, 0.12, 0.20), fila('2030-11', 9.99, 0.90, 0.25, true)],
    BB: [fila('2030-10', 0.50, 0.08, 0.10), fila('2030-11', 0.60, 0.09, 0.11)],
  },
};
const METAS = {deuda_neta_ebitda: 3, roic: 0.2, margen_ebitda: 0.25};
const metasDe = () => METAS;
const kpTTM = () => null;
const kpFmt = (k, v) => k + '=' + v;
const fzMoneda = v => 'M' + v;
const ajEsc = s => String(s);
const LANG = 'es';
const t = (k, v) => k + (v ? JSON.stringify(v) : '');
const NODOS = {};
const document = {getElementById: id => NODOS[id] || (NODOS[id] = {innerHTML: ''})};
__JS__
"""

FUNCIONES = ['kpCat', 'kpNombreInd', 'kpClaves', 'kpNombre', 'kpSerie', 'kpFila', 'kpForma',
             'kpTextoMeta', 'kpValor', 'kpEstado', 'kpMesCompleto', 'kpEsSaldo', 'kpFilaInd',
             'kpNotaMes', 'kpHeroPintar', 'kpSemPintar', 'kpComparativo', 'fzMesesIncompletos']


def _arnes(final):
    s = _plantilla()
    js = '\n'.join(_funcion(s, n) for n in FUNCIONES)
    return ARNES.replace('__JS__', js) + final


def prueba_contra_meta_igual_al_titular():
    """El mismo indicador da el mismo valor en el titular, «Contra meta» y
    «Empresa por empresa» con el corte en un mes incompleto."""
    out = _node(_arnes(r"""
kpHeroPintar(); kpSemPintar(); kpComparativo();
const inc = {hero: NODOS.kpHero.innerHTML, sem: NODOS.kpSem.innerHTML, comp: NODOS.kpComp.innerHTML};
KP.periodo = '2030-10';
kpHeroPintar(); kpSemPintar(); kpComparativo();
console.log(JSON.stringify({inc, comp: {hero: NODOS.kpHero.innerHTML, sem: NODOS.kpSem.innerHTML,
  comp: NODOS.kpComp.innerHTML}}));
"""))
    hero, sem, comp = out['inc']['hero'], out['inc']['sem'], out['inc']['comp']
    # deuda neta / EBITDA del Grupo: 2.25 (oct, completo) en los tres, nunca 3.03
    for nombre, html in (('titular', hero), ('contra meta', sem), ('empresa por empresa', comp)):
        assert 'deuda_neta_ebitda=2.25' in html, (nombre, html[:400])
        assert 'deuda_neta_ebitda=3.03' not in html, nombre
    assert 'roic=0.15' in sem and 'roic=0.4' not in sem
    # el de flujo sigue en el mes elegido
    assert 'margen_ebitda=0.45' in sem and 'margen_ebitda=0.3' not in sem
    # y se dice: en la meta de los de saldo, no en la del de flujo
    nota = 'kp.titular.mes{"m":"2030-10","p":"2030-11"}'
    assert sem.count(nota) == 2, sem
    bloques = sem.split('class="sem"')
    assert all(nota not in b for b in bloques if 'margen_ebitda=' in b)
    # empresa por empresa: AA también toma octubre; BB (completo) el corte
    assert 'deuda_neta_ebitda=1.1' in comp and 'deuda_neta_ebitda=9.99' not in comp
    assert 'deuda_neta_ebitda=0.6' in comp and 'deuda_neta_ebitda=0.5<' not in comp
    assert 'margen_ebitda=0.25' in comp, 'el flujo de AA sigue en noviembre'
    assert '<tfoot>' in comp and 'kp.comp.saldos' in comp
    pie = comp[comp.index('<tfoot>'):]
    assert '2030-10: AA, ' in pie and 'BB' not in pie, pie
    assert 'ROIC, Spread, Deuda neta / EBITDA' in pie and 'Margen EBITDA' not in pie, pie
    # con el corte completo nadie toma otro mes ni hay pie
    c = out['comp']
    assert 'kp.titular.mes' not in c['hero'] + c['sem'] + c['comp']
    assert '<tfoot>' not in c['comp'] and 'deuda_neta_ebitda=2.25' in c['sem']


def prueba_estados_meses_incompletos():
    """Estados Financieros: los meses del periodo que no cierran, por empresa
    y para el consolidado y la suma (si lo está cualquier empresa)."""
    out = _node(_arnes(r"""
console.log(JSON.stringify({
  consol: fzMesesIncompletos('__CONSOL__', ['2030-10', '2030-11']),
  suma: fzMesesIncompletos('__GRUPO__', ['2030-11']),
  aa: fzMesesIncompletos('AA', ['2030-10', '2030-11']),
  bb: fzMesesIncompletos('BB', ['2030-10', '2030-11']),
  nada: fzMesesIncompletos('ZZ', ['2030-11'])}));
"""))
    assert out == {'consol': ['2030-11'], 'suma': ['2030-11'], 'aa': ['2030-11'],
                   'bb': [], 'nada': []}, out
    s = _plantilla()
    pinta = _funcion(s, 'fzPintar')
    assert "fzMesesIncompletos(ini, meses)" in pinta and "t('fz.aviso.incompleto'" in pinta
    assert "FINANZAS.avisos" in pinta and "t('fz.av.' + a.k, a.v)" in pinta


def prueba_catalogo_saldo():
    import razones_financieras as rz
    saldo = {k for k, v in rz.CATALOGO_KPIS.items() if v['saldo']}
    assert saldo == set(rz.INDICADORES_DE_SALDO)
    assert {'deuda_neta_ebitda', 'spread_roic_wacc', 'roic', 'dso', 'razon_efectivo'} <= saldo
    assert not saldo & {'ventas', 'margen_ebitda', 'margen_neto', 'flujo_operacion',
                        'cobertura_intereses', 'tasa_efectiva', 'crecimiento_ventas'}


def prueba_avisos_finanzas_con_clave():
    import exportar_finanzas as ef
    lista = []
    ef._aviso(lista, 'flujo_no_cuadra', n=2, lista='AA 2030-01, BB 2030-02')
    assert lista == [{'k': 'flujo_no_cuadra', 'v': {'n': 2, 'lista': 'AA 2030-01, BB 2030-02'}}]
    assert '2 mes(es)' in ef.aviso_texto(lista[0])
    try:
        ef._aviso(lista, 'no_existe')
        raise AssertionError('un código sin texto debe fallar')
    except AssertionError as e:
        assert 'no_existe' in str(e)
    s = _plantilla()
    es, en = s.index('\n  es:{'), s.index('\n  en:{')
    for k in ef.AVISOS_TEXTO:
        assert s.count(f"'fz.av.{k}':") == 2, k
        assert es < s.index(f"'fz.av.{k}':") < en


def _verificar(s):
    with tempfile.TemporaryDirectory() as tmp:
        ruta = os.path.join(tmp, 'p.html')
        open(ruta, 'w', encoding='utf-8').write(s)
        r = subprocess.run([sys.executable, os.path.join(DASH, 'verificar_idiomas.py'), ruta],
                           capture_output=True, text=True, encoding='utf-8', timeout=120)
    return r.returncode, r.stdout


def prueba_verificador_familias_dinamicas():
    """verificar_idiomas declara fz.fl.r. (leída de FZ_FLUJO) y fz.av. (leída
    de AVISOS_TEXTO): una clave que falte en un idioma se reporta."""
    s = _plantilla()
    cod, txt = _verificar(s)
    assert cod == 0, txt[-800:]
    # Sin la clave en NINGÚN idioma: solo la declaración de la familia lo ve
    # (si falta en uno solo, ya lo ve la comparación entre idiomas).
    for clave in ("fz.fl.r.tesoreria", "fz.av.tc_respaldo"):
        s2, n = re.subn(r"'" + re.escape(clave) + r"':'(?:[^'\\]|\\.)*',?", '', s)
        assert n == 2 and f"'{clave}':" not in s2, n
        cod, txt = _verificar(s2)
        assert cod != 0 and clave in txt, (clave, txt[-600:])
    # un renglón nuevo en FZ_FLUJO sin su clave también se reporta
    s2 = s.replace("['activo_fijo', 'tesoreria']", "['activo_fijo', 'tesoreria', 'renglon_nuevo']", 1)
    assert s2 != s
    cod, txt = _verificar(s2)
    assert cod != 0 and 'fz.fl.r.renglon_nuevo' in txt, txt[-600:]


def prueba_glosario_y_vocabulario():
    s = _plantilla()
    g = s[s.index('const GLOSARIO = ['):s.index('\n];', s.index('const GLOSARIO = ['))]
    # D9: una sola entrada de 12 meses
    assert g.count("t:'Últimos 12 meses (TTM)'") == 1 and 'Doce meses móviles' not in g
    assert g.count("t:'Last 12 months (TTM)'") == 1 and 'Rolling twelve months' not in g
    # G1-G7, en los dos idiomas
    for es_t, en_t in (('Estado de Flujo de Efectivo', 'Cash flow statement'),
                       ('EBITDA recurrente', 'Recurring EBITDA'),
                       ('Otros ingresos no recurrentes', 'Other non-recurring income'),
                       ('Diferencia intercompañía por conciliar', 'Intercompany difference to reconcile'),
                       ('Mes incompleto', 'Incomplete month')):
        assert g.count(f"es:{{t:'{es_t}'") == 1 and g.count(f"en:{{t:'{en_t}'") == 1, es_t
    elim = g[g.index("es:{t:'Eliminación'"):]
    elim = elim[:elim.index('}},')]
    assert 'el mismo importe de los dos lados' not in elim and 'Diferencia intercompañía' in elim
    ebitda = g[g.index("es:{t:'EBITDA', d:"):]
    assert 'EBITDA recurrente' in ebitda[:ebitda.index('}},')]
    # rt.help ya no dice «que empareja»
    assert 'y que empareja' not in s and 'and that matches' not in s
    # vocabulario: los botones y etiquetas de periodo dicen lo mismo en todas partes
    for viejo in ("'fz.rango':'Rango'", "'an.ventana':'Periodo'", "12 m móviles",
                  "'fz.t.ytd':'Acumulado',", ">YTD<", "Mismo mes del año anterior", "'fz.cmp.mes'"):
        assert viejo not in s, viejo
    assert s.count('data-i18n="fz.t.ytd"') == 2
    # la ayuda de periodos, en las tres barras de finanzas
    assert s.count('data-per-ayuda') == 4          # tres botones y el manejador
    assert "t('per.cmp.5')" in s and 'id="permodal"' in s


def correr():
    casos = [prueba_contra_meta_igual_al_titular, prueba_estados_meses_incompletos,
             prueba_catalogo_saldo, prueba_avisos_finanzas_con_clave,
             prueba_verificador_familias_dinamicas, prueba_glosario_y_vocabulario]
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
