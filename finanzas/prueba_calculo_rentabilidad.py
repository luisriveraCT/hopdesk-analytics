"""
Pruebas del Cálculo de rentabilidad — SOLO DATOS SINTÉTICOS.

Usa el catálogo inventado de pruebas_detective_costos (empresas AA y BB, montos
redondos). Lo que se prueba es lo que la tabla promete:

  1. Cada cuenta de resultados con movimiento cae en UN solo renglón.
  2. Los renglones dicen lo mismo que el resto del tablero (mapeo_kpis) y la
     utilidad neta es la del Estado de Resultados, al peso, mes por mes.
  3. El Grupo = empresas + eliminación intercompañía, sin mover la utilidad.
  4. La verificación del exportador atrapa una cifra que no cuadra.
  5. En la PANTALLA (el JavaScript real de plantilla.html, corrido con node):
     cada nivel abierto suma exactamente su padre, en cada columna; el pie dice
     que cuadra con el Estado de Resultados, y dice que NO cuando no cuadra.

    python finanzas/prueba_calculo_rentabilidad.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
for _p in (AQUI, os.path.join(AQUI, 'erp'), os.path.join(AQUI, 'configuracion')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
sys.stdout.reconfigure(encoding='utf-8')

import analisis_vertical_horizontal as av                       # noqa: E402
import calculo_rentabilidad as cr                               # noqa: E402
import detective_costos as dc                                   # noqa: E402
import mapeo_kpis as mk                                         # noqa: E402
import pruebas_detective_costos as pd                           # noqa: E402

MESES = ('2030-01', '2030-02')
# Lo comprado tiene que pasar del costo directo IC de las empresas (196 en
# enero, 392 en febrero) para que también se elimine gasto de operación; si no,
# la parte de cuentas sin marcar no tendría de dónde salir.
ELIMINADO = 500.0         # lo vendido entre empresas en el Grupo, inventado
COMPRADO = 480.0          # lo comprado: la diferencia (20) va a su renglón
FUERA = 30.0              # de lo comprado, lo registrado en cuentas sin marcar


# Dos casos que el catálogo del detective no trae y la tabla sí tiene que
# acomodar: D&A que NO va en el costo del servicio (renglón propio, debajo del
# EBITDA) y una cuenta de clase Otro (después de la operación).
EXTRA = [pd._c('6153', 'Depreciacion - Mobiliario de Oficina', '615'),
         pd._c('8', 'Otros Ingresos y Gastos', acum=True),
         pd._c('81', 'Otros Gastos', '8'),
         pd._c('512', 'Costo de Activo Fijo Vendido', '51'),
         # no deducible: no recurrente, pero gasto de operación (no sale)
         pd._c('617', 'Gastos No Deducibles', '61', True),
         pd._c('6171', 'Multas y Recargos', '617')]
MOVS_EXTRA = {'6153': (25, 0), '81': (6, 0), '512': (10, 0), '6171': (4, 0)}


def _empresa(ini, factor):
    catalogo, movs = pd.CATALOGO, pd.MOVS
    try:
        pd.CATALOGO, pd.MOVS = catalogo + EXTRA, {**movs, **MOVS_EXTRA}
        cuentas, saldos = pd._empresa(ini, factor)
    finally:
        pd.CATALOGO, pd.MOVS = catalogo, movs
    clasif = dc.clasificar_catalogo_resultados(cuentas, ini, pd._reglas())
    return cuentas, saldos, clasif


def _datos():
    """kpis.json mínimo de dos empresas y su Grupo, como lo publica el
    exportador: series por mes y el cálculo por cuenta."""
    calculo, series = {}, {}
    for ini, factor in (('AA', 1.37), ('BB', 0.81)):
        cuentas, saldos, clasif = _empresa(ini, factor)
        calculo[ini] = cr.calculo_empresa(cuentas, saldos, clasif)
        series[ini] = [mk.fila_financiera(ini, 2030, m, (cuentas, saldos), None, clasif)
                       for m in (1, 2)]
    grupo, eliminacion = [], {}
    for j, p in enumerate(MESES):
        filas = [series[e][j] for e in calculo]
        suma = lambda k: sum(f[k] for f in filas)       # noqa: E731
        icd = min(suma('costo_ic_directo'), COMPRADO)
        dif = ELIMINADO - COMPRADO          # debajo de la operación
        g = {'periodo': p, 'origen_costo': 'detective',
             'ingresos': suma('ingresos') - ELIMINADO,
             'costo_servicio': suma('costo_servicio') - icd,
             'ebitda': suma('ebitda') - dif, 'ebit': suma('ebit') - dif,
             'ebitda_recurrente': suma('ebitda_recurrente') - dif,
             'depreciacion': suma('depreciacion'),
             'utilidad_neta': suma('utilidad_neta'),
             'ic_eliminado': ELIMINADO, 'ic_compras_eliminadas': COMPRADO,
             'ic_fuera_de_cuentas': FUERA, 'costo_ic_directo': icd,
             'mes_incompleto': p == '2030-02'}
        grupo.append(g)
        eliminacion[p] = cr.eliminacion_grupo(g)
    series['__G__'] = grupo
    return calculo, eliminacion, series


# ---------------------------------------------------------------------------
def prueba_un_solo_renglon():
    cuentas, saldos, clasif = _empresa('AA', 1.0)
    calc = cr.calculo_empresa(cuentas, saldos, clasif)
    codigos = [c['c'] for c in calc['cuentas']]
    assert len(codigos) == len(set(codigos)), 'una cuenta salió dos veces'
    con_mov = {s['codigo'] for s in saldos if not s.get('es_apertura')
               and s['codigo'] in cuentas and not cuentas[s['codigo']]['es_acumulativa']
               and cuentas[s['codigo']]['clase'] in cr.CLASES}
    assert set(codigos) == con_mov, f'cuentas perdidas o de más: {set(codigos) ^ con_mov}'
    assert all(c['r'] in cr.RENGLONES for c in calc['cuentas'])
    assert '11' not in codigos, 'una cuenta de balance entró al cálculo'
    assert '61' not in codigos, 'una acumulativa entró al cálculo'
    por_r = {c['c']: c['r'] for c in calc['cuentas']}
    assert por_r['631'] == 'impuestos' and por_r['711'] == 'financiero'
    assert por_r['6181'] == 'costo_servicio' and por_r['6151'] == 'costo_servicio'
    assert por_r['411'] == 'ingresos'
    assert por_r['412'] == 'no_recurrentes', 'la venta de activo fijo no es ingreso'
    assert por_r['512'] == 'no_recurrentes', 'ni su costo es costo del servicio'
    assert por_r['6153'] == 'dya', 'la D&A de oficina no va en el costo del servicio'
    assert por_r['81'] == 'financiero', 'lo de clase Otro va después de la operación'
    assert cuentas['81']['clase'] == 'OTRO'
    # la regla, su confianza, su porqué y su lugar en el catálogo viajan
    c = next(c for c in calc['cuentas'] if c['c'] == '6121')
    assert c['regla'] == 'nw-d1-nomina-operativa' and c['conf'] == 'confirmada'
    assert c['origen'] == 'cliente' and c['porque'] and 'Sueldos' in c['ruta']
    sin = next(c for c in calc['cuentas'] if c['c'] == '6191')
    assert sin['cat'] == 'sin_clasificar' and sin['regla'] == ''


def prueba_igual_que_lo_publicado():
    for ini, factor in (('AA', 1.37), ('BB', 0.81)):
        cuentas, saldos, clasif = _empresa(ini, factor)
        calc = cr.calculo_empresa(cuentas, saldos, clasif)
        for m in (1, 2):
            r = cr.renglones_del_mes(calc, f'2030-{m:02d}')
            fila = mk.fila_financiera(ini, 2030, m, (cuentas, saldos), None, clasif)
            assert not cr.comparar_con_publicado(r, fila), cr.comparar_con_publicado(r, fila)
            er = av.estado_resultados(saldos, cuentas, 2030, m)
            assert abs(r['utilidad_neta'] - er['utilidad_neta']) < 0.005, (r, er)
            # la D&A que se suma de vuelta es la que está dentro del costo
            assert r['mas_dya_costo'] > 0
            assert abs(r['ebitda_recurrente'] - (r['utilidad_bruta'] + r['gasto_operacion']
                                                 + r['mas_dya_costo'])) < 0.005
            assert abs(r['ebitda'] - (r['ebitda_recurrente'] + r['no_recurrentes'])) < 0.005
            # la venta del activo (50) menos su costo (10)
            assert abs(r['no_recurrentes'] - 40 * factor * m) < 0.005, 'la venta de activo'
            assert r['diferencia_ic'] == 0, 'una empresa no tiene diferencia IC'
            # la fila publicada: el gasto de operación es el renglón más la D&A
            # de fuera del costo, sin el costo del activo vendido, y los
            # renglones vuelven a dar la utilidad de operación
            assert abs(fila['gastos_operacion'] + r['gasto_operacion'] + r['dya']) < 0.005
            assert abs(fila['ingresos'] - fila['costo_servicio'] - fila['gastos_operacion']
                       + fila['otros_ingresos_no_recurrentes'] - fila['ebit']) < 0.005


def prueba_grupo():
    calculo, eliminacion, series = _datos()
    for j, p in enumerate(MESES):
        g = cr.renglones_grupo(calculo, eliminacion, p)
        emp = [cr.renglones_del_mes(calculo[e], p) for e in calculo]
        assert abs(g['utilidad_neta'] - sum(x['utilidad_neta'] for x in emp)) < 0.005, \
            'consolidar movió la utilidad'
        assert abs(g['ingresos'] - (sum(x['ingresos'] for x in emp) - ELIMINADO)) < 0.005
        assert abs(g['diferencia_ic'] - (ELIMINADO - COMPRADO)) < 0.005
        # la diferencia va debajo de la operación, no dentro
        assert abs(g['utilidad_operacion'] - (sum(x['utilidad_operacion'] for x in emp)
                                              - (ELIMINADO - COMPRADO))) < 0.005
        assert not cr.comparar_con_publicado(g, series['__G__'][j])
        e = eliminacion[p]
        assert abs(sum(e[k] for k in cr.RENGLONES if k in e)) < 0.005, \
            'la eliminación no suma cero'
        assert e['gasto_operacion'] == COMPRADO - e['costo_servicio']
        assert e['fuera_de_cuentas'] == FUERA
    assert not cr.verificar_contra_series(calculo, eliminacion, series, '__G__')


def prueba_verificacion_atrapa():
    calculo, eliminacion, series = _datos()
    calculo['AA']['montos']['2030-01'][0][1] += 1.0       # un peso de más
    fallos = cr.verificar_contra_series(calculo, eliminacion, series, '__G__')
    assert any(f.startswith('AA 2030-01') for f in fallos), fallos
    assert any(f.startswith('__G__ 2030-01') for f in fallos), 'el Grupo no lo vio'


# ---------------------------------------------------------------------------
# La pantalla: el JavaScript de plantilla.html, corrido en node
# ---------------------------------------------------------------------------
ARNES_JS = r"""
const fs = require('fs');
const ENTRADA = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
var KPIS = ENTRADA.kpis;
const KP = {empresa: 'AA', periodo: '2030-02', base: 'mes'};
const LANG = 'es', DISCRETO = false, MASCARA = '***';
const t = (k, v) => k + (v ? JSON.stringify(v) : '');
const ajEsc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const fzMoneda = v => (v === null || v === undefined || !isFinite(v)) ? '—' : String(Math.round(v));
const rcCat = c => c, rcConf = c => c;
const rcEstadoConfianza = v => v >= 0.9 ? 'Verde' : (v >= 0.7 ? 'Amarillo' : 'Rojo');
const rcCostos = () => KPIS.costos || {};
const kpSerie = c => (KPIS.series || {})[c] || [];
const kpFila = (c, p) => kpSerie(c).find(f => f.periodo === p) || null;
const kpPeriodosDe = c => kpSerie(c).map(f => f.periodo);
const NODOS = {};
const document = {getElementById: id => NODOS[id] || (NODOS[id] = {
  id, innerHTML: '', textContent: '', disabled: false, dataset: {},
  setAttribute(){}, scrollIntoView(){},
  querySelectorAll: () => []})};
// ---- lo que viene de plantilla.html ----
__JS__
// ---- comprobaciones ----
const fallos = [];
let revisados = 0;
function revisar(n, cols, ruta){
  const hijos = [...n.hijos.values()];
  if (!hijos.length) return;
  for (const c of cols){
    const suma = hijos.reduce((a, h) => a + rtValor(h, c, cols), 0);
    revisados++;
    if (Math.abs(suma - rtValor(n, c, cols)) >= 0.005)
      fallos.push(`${ruta}/${n.id} en ${c.id}: hijos ${suma} vs ${rtValor(n, c, cols)}`);
  }
  hijos.forEach(h => revisar(h, cols, ruta));
}
const cols = rtColumnas();
const ventanas = [['2030-01'], ['2030-02'], ['2030-01', '2030-02']];
const ids = [];
for (const meses of ventanas){
  for (const def of RT_RENGLONES.filter(d => d.de)){
    const a = rtArbol(def, cols, meses);
    revisar(a, cols, meses.join('+'));
    const juntar = n => { if (n.hijos.size){ ids.push(n.id); n.hijos.forEach(juntar); } };
    juntar(a);
  }
}
ids.forEach(id => RT.abiertos.add(id));
const pies = {};
for (const p of ['2030-01', '2030-02']){
  KP.periodo = p;
  rtPintar();
  pies[p] = NODOS.kpCalc.innerHTML;
}
// Un peso de más en lo publicado tiene que poner el pie en rojo.
kpFila('AA', '2030-02').utilidad_neta += 1;
rtPintar();
const pieMal = NODOS.kpCalc.innerHTML;
console.log(JSON.stringify({
  revisados, fallos,
  cuadra: Object.values(pies).every(h => h.includes('class="rt-pie"') && !h.includes('rt-pie mal')),
  filas: (pies['2030-02'].match(/<tr/g) || []).length,
  niveles: [0, 1, 2, 3].map(n => pies['2030-02'].includes(`padding-left:${8 + n * 18}px`)),
  incompleto: pies['2030-02'].includes('rt.incompleto'),
  todos: NODOS.rtTodos.textContent,
  mal: pieMal.includes('rt-pie mal') && pieMal.includes('AA'),
}));
"""


def _js_de_la_plantilla():
    s = open(os.path.join(RAIZ, 'dashboard', 'plantilla.html'), encoding='utf-8').read()
    a = s[s.index('/* Los meses que cubre la lectura'):s.index('function kpRentPintar(')]
    b = s[s.index('const RT = {abiertos'):s.index('/* --- Ajustes: las reglas del detective')]
    return a + '\n' + b


def prueba_tabla_en_pantalla():
    node = shutil.which('node')
    assert node, 'hace falta node para probar el JavaScript de la tabla'
    calculo, eliminacion, series = _datos()
    kpis = {'empresas': list(calculo), 'clave_grupo': '__G__', 'series': series,
            'costos': {'calculo': calculo, 'eliminacion': eliminacion}}
    with tempfile.TemporaryDirectory() as tmp:
        ent = os.path.join(tmp, 'entrada.json')
        js = os.path.join(tmp, 'arnes.js')
        with open(ent, 'w', encoding='utf-8') as f:
            json.dump({'kpis': kpis}, f)
        with open(js, 'w', encoding='utf-8') as f:
            f.write(ARNES_JS.replace('__JS__', _js_de_la_plantilla()))
        r = subprocess.run([node, js, ent], capture_output=True, text=True,
                           encoding='utf-8', timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert not out['fallos'], out['fallos'][:5]
    assert out['revisados'] > 100, f'se revisaron muy pocos nodos: {out["revisados"]}'
    assert out['cuadra'], 'el pie no dice que cuadra con el Estado de Resultados'
    assert all(out['niveles']), f'faltan niveles de sangría: {out["niveles"]}'
    assert out['filas'] > 40, f'con todo abierto salieron solo {out["filas"]} filas'
    assert out['incompleto'], 'no marcó el mes incompleto'
    assert out['todos'].startswith('▼▼'), 'con todo abierto el botón debe ofrecer cerrar'
    assert out['mal'], 'un peso de diferencia no puso el pie en rojo'


def prueba_aviso_margen_al_cierre():
    """El aviso «margen bruto no interpretable» se decide con los doce meses
    que terminan en el último mes CERRADO, no con un mes a medio registrar."""
    sys.path.insert(0, os.path.join(RAIZ, 'dashboard'))
    import exportar_kpis as ek

    def serie(meses):
        return [{'periodo': f'2030-{i + 1:02d}', 'costo_servicio': cs,
                 'gastos_operacion': go, 'mes_incompleto': inc}
                for i, (cs, go, inc) in enumerate(meses)]
    # Un grupo sano cuyo último mes aún no trae su costo: NO se avisa.
    grupo = serie([(800, 200, False)] * 11 + [(10, 90, True)])
    assert ek.costo_inmaterial_al_cierre(grupo) == (False, '2030-11')
    assert ek.costo_inmaterial(grupo[-1]), 'el mes suelto sí lo parecía'
    # Una empresa sin costo del servicio: SÍ se avisa, aunque el mes cierre.
    admin = serie([(0, 300, False)] * 12)
    assert ek.costo_inmaterial_al_cierre(admin) == (True, '2030-12')
    # Un mes con costo alto no tapa once sin costo: cuenta la suma.
    assert ek.costo_inmaterial_al_cierre(serie([(0, 300, False)] * 11
                                               + [(900, 10, False)]))[0]
    # Sin un solo mes cerrado no hay base para decir nada.
    assert ek.costo_inmaterial_al_cierre(serie([(0, 300, True)] * 3)) == (False, None)
    # El aviso nombra solo a quien lo amerita, y nada si nadie.
    aviso = ek.aviso_costo_inmaterial({'GRUPO': grupo, 'ADMIN': admin})
    assert aviso and 'ADMIN' in aviso and 'GRUPO' not in aviso, aviso
    assert ek.aviso_costo_inmaterial({'GRUPO': grupo}) is None
    # El aviso dice la proporción REAL de cada una, truncada (nunca «50 %»
    # para algo menor a la mitad), y no exagera.
    mitad = serie([(496, 504, False)] * 12)              # 49.6 % de costo del servicio
    assert abs(ek.proporcion_costo_servicio(mitad) - 0.496) < 1e-9
    aviso = ek.aviso_costo_inmaterial({'ADMIN': admin, 'MITAD': mitad, 'GRUPO': grupo})
    assert 'ADMIN (0 %)' in aviso and 'MITAD (49 %)' in aviso and 'GRUPO' not in aviso, aviso
    assert 'casi todo' not in aviso and 'menos de la mitad' in aviso
    assert ek.proporcion_costo_servicio(serie([(0, 300, True)] * 3)) is None


def correr() -> bool:
    casos = [prueba_un_solo_renglon, prueba_igual_que_lo_publicado, prueba_grupo,
             prueba_verificacion_atrapa, prueba_tabla_en_pantalla,
             prueba_aviso_margen_al_cierre]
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
