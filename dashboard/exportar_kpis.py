# -*- coding: utf-8 -*-
"""
===============================================================================
 PREPARA LOS INDICADORES PARA EL DASHBOARD DE DIRECCIÓN Y EL TABLERO DE FINANZAS
===============================================================================
Produce `kpis.json`: por empresa y por mes, los campos financieros derivados
(EBITDA, NOPAT, FCF, WACC...), las razones, la descomposición DuPont del ROE y
el semáforo contra las metas que el cliente configuró.

DE DÓNDE SALE CADA COSA — Y POR QUÉ IMPORTA DECIRLO
---------------------------------------------------
Un WACC impreso con cuatro decimales parece un hecho medido. No lo es. En este
grupo:

  · **Tasa libre de riesgo** — observable (Banxico).
  · **Tasa efectiva de impuestos** — se calcula del ERP, por empresa y periodo.
  · **Beta y prima de mercado** — NO son observables. Networks es privada: no
    hay precio de acción del cual estimar una beta. Son juicios capturados en la
    configuración, y viajan marcados como tales hasta la pantalla.
  · **Costo de la deuda** — capturado; sustituible por el costo real de los
    financiamientos que ya registra HopDesk.

Por eso cada indicador que depende de un supuesto sale acompañado de su origen.
Un número que no se puede verificar y no dice que no se puede verificar es peor
que no tenerlo.

EL CONSOLIDADO SALE DE `finanzas.json`, A PROPÓSITO
---------------------------------------------------
No se vuelve a consolidar aquí. Se leen los totales que ya calculó
`exportar_finanzas.py` —con sus eliminaciones— y se construye encima.

Es una decisión de diseño, no un atajo: si cada pantalla consolidara por su
cuenta, la utilidad consolidada del Estado de Resultados y el margen neto
consolidado del tablero de KPIs podrían diferir, y no habría forma de saber
cuál de las dos está bien. Leyendo de la misma fuente, o las dos están bien o
las dos están mal — y eso sí se detecta.

LO QUE NO SE PUEDE CALCULAR SE DEJA VACÍO
-----------------------------------------
El flujo libre sale del estado de flujo de efectivo (operación + inversión en
activo fijo, neta de bajas). Una empresa o un mes sin estado lo deja como
hueco, no como cero: un cero en el margen de flujo libre se lee como "esta
empresa no genera flujo", que es una afirmación, y no la podemos sostener.
===============================================================================
"""
import os
import sys
import json

sys.stdout.reconfigure(encoding='utf-8')

AQUI = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(AQUI)
FINANZAS = os.path.join(BASE, 'finanzas')

sys.path.insert(0, FINANZAS)
sys.path.insert(0, os.path.join(FINANZAS, 'erp'))
sys.path.insert(0, os.path.join(FINANZAS, 'configuracion'))

import mapeo_kpis as mk                 # noqa: E402
import razones_financieras as rz        # noqa: E402
import analisis_vertical_horizontal as av  # noqa: E402
import entradas_manuales as em          # noqa: E402
import calculo_rentabilidad as cr       # noqa: E402

# Clave con la que viaja el grupo consolidado. Se distingue de unas iniciales de
# empresa por los guiones bajos: ninguna empresa real puede llamarse así, porque
# el modelo solo admite letras y dígitos en las iniciales. Es la misma que usan
# las metas del Grupo: se declara una vez, en el modelo.
from modelo import CLAVE_GRUPO          # noqa: E402

# Campos derivados que se publican por periodo. Se enumeran en vez de volcar
# todo el diccionario para que el archivo no crezca con campos intermedios que
# nadie grafica — y para que agregar uno sea una decisión, no un accidente.
CAMPOS_DERIVADOS = (
    'ingresos', 'costo_servicio', 'gastos_operacion', 'depreciacion',
    'ebit', 'ebitda', 'gastos_financieros', 'ebt', 'impuestos', 'utilidad_neta',
    'tasa_efectiva', 'tasa_confiable',
    'activos_totales', 'pasivos_totales', 'patrimonio',
    'efectivo', 'cuentas_x_cobrar', 'inventarios', 'cuentas_x_pagar',
    'deuda_con_costo', 'deuda_neta', 'capital_invertido',
    'activo_circulante', 'pasivo_circulante', 'partes_relacionadas',
    'nopat', 'fcf', 'ke', 'wacc',
    'base_cobranza', 'base_pago',
    'mes_incompleto', 'es_cierre_anual', 'costo_inmaterial',
    'sin_base_dias',
    # Con qué tasa se calcularon el NOPAT y el escudo fiscal del WACC, y de
    # dónde salió. Sin esto, dos empresas con el mismo ROIC podrían estar
    # calculadas con tasas distintas —una medida del ERP, otra supuesta— y no
    # habría forma de saberlo mirando la pantalla.
    'tasa_usada_nopat', 'origen_tasa_nopat', 'tasa_estimada',
    '_supuestos', '_supuestos_manuales', 'wacc_no_aplica',
    # Qué campos de esta fila los puso una persona, con su motivo. Es lo que
    # permite al tablero resaltarlos: sin este rastro, una cifra sobrescrita se
    # ve idéntica a una calculada y seis meses después nadie sabe cuál era cuál.
    '_manual',
    # COSTO POR FUNCIÓN (detective_costos). Lo inferido viaja marcado como tal
    # (`origen_costo`) y junto a lo registrado (`costo_registrado`), para que el
    # tablero pueda mostrar los dos y nadie confunda uno con otro.
    'origen_costo', 'costo_registrado', 'costo_antes_dya', 'dya_operativa',
    'costo_alta', 'costo_ic_directo', 'costo_ic_cuentas', 'costo_sin_clasificar',
    'partidas_no_recurrentes',
    # Venta (y costo) de activo fijo e inmuebles: fuera de ingresos y costo, en
    # su propio renglón, y el EBITDA sin ellos (ver mapeo_kpis.fila_financiera).
    'ingreso_no_recurrente', 'costo_no_recurrente', 'otros_ingresos_no_recurrentes',
    'ebitda_recurrente',
    # Del estado de flujo (finanzas/flujo_efectivo): la operación, el flujo
    # libre en sus dos versiones, la inversión en activo fijo y la D&A.
    'flujo_operacion_estado', 'fcf_estado', 'fcf_accionista_estado',
    'inversion_af_estado', 'dya_estado',
    # Intercompañía del Grupo (solo el consolidado los trae): lo eliminado y lo
    # que no empareja, por causa. Ver serie_consolidada.
    'ic_ventas_facturas', 'ic_compras_facturas', 'ic_eliminado',
    'ic_compras_eliminadas', 'ic_fuera_de_cuentas', 'ic_desfase_facturas',
    'diferencia_ic',
)

# Campos que son TASAS y no importes. Van con seis decimales porque dos los
# destruyen: una tasa libre de riesgo de 0.085 redondeada a dos decimales queda
# en 0.09 —medio punto de más— y el WACC construido sobre ella deja de
# reproducir el spread contra el ROIC que se muestra a su lado. El error se ve
# chiquito en pantalla (el segundo decimal del porcentaje) y mueve el EVA en
# millones.
CAMPOS_TASA = frozenset({'tasa_efectiva', 'ke', 'wacc', 'tasa_usada_nopat'})

# Nota: qué razones se publican YA NO se enumera aquí. Lo decide
# `razones_financieras.CATALOGO_KPIS`, que es el mismo que usa el tablero para
# armar sus tablas. Dos listas paralelas se desincronizan: un indicador nuevo
# quedaba calculado, publicado y sin aparecer en ninguna pantalla.


def _r(v, dec=2):
    """Redondea sin convertir None en cero — esa conversión es el error que más
    veces se cuela en un export, porque el resultado se ve perfectamente bien."""
    if v is None:
        return None
    try:
        if v != v:            # NaN
            return None
        return round(float(v), dec)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
def serie_consolidada(fin, series_empresa):
    """Arma la serie del grupo consolidado a partir de `finanzas.json`.

    Los totales de estado (ingresos, utilidad, activo, pasivo) vienen ya
    consolidados. Los rubros de balance se suman de las empresas, y ahí hay una
    distinción que decide si los números significan algo:

      · **Cuentas por cobrar y por pagar**: se suman tal cual. En este catálogo
        los saldos entre empresas del grupo NO viven ahí —cuelgan de Deudores y
        Acreedores Diversos, y los de largo plazo de "empresas relacionadas"—,
        así que la suma ya es contra terceros. Restarles la eliminación los
        dejaría por debajo de lo que la empresa realmente tiene por cobrar, y el
        DSO saldría artificialmente bueno.

      · **Activo y pasivo circulante**: ahí sí están. Se les resta la
        eliminación de su propio lado, que es exactamente lo que se le restó al
        activo y al pasivo totales.
    """
    cons = fin.get('consolidado') or {}
    if not cons:
        return []
    salida = []
    for periodo in sorted(cons):
        c = cons[periodo]
        b, r = c['balance'], c['resultados']
        a, m = (int(x) for x in periodo.split('-'))

        # Lo que no cambia al consolidar: depreciación y los rubros de terceros.
        # Ninguna de las dos cosas tiene componente intercompañía.
        suma = {k: 0.0 for k in ('depreciacion', 'efectivo', 'cuentas_x_cobrar',
                                 'inventarios', 'cuentas_x_pagar',
                                 'deuda_con_costo', 'partes_relacionadas',
                                 'activo_circulante', 'pasivo_circulante')}
        presente = {k: False for k in suma}
        for ini, serie in series_empresa.items():
            fila = serie.get(periodo)
            if not fila:
                continue
            for k in suma:
                v = fila.get(k)
                if v is not None:
                    suma[k] += v
                    presente[k] = True

        fila = {
            'empresa': CLAVE_GRUPO, 'anio': a, 'mes': m, 'periodo': periodo,
            'ingresos': r['ingresos'], 'costo_servicio': r['costo'],
            'gastos_operacion': r['gastos'],
            'gastos_financieros': r['financiero'],
            'impuestos': r['impuestos'],
            # LA UTILIDAD DE OPERACIÓN SE ENTREGA HECHA, igual que en cada
            # empresa. Sin ella, derivar_estado la recalculaba restando la
            # depreciación de unos gastos que YA la incluyen: el Grupo perdía
            # su depreciación dos veces —una cifra importante en doce meses— y su EBITDA, su
            # utilidad, su ROE y su flujo salían muy por debajo de la suma de
            # sus empresas. Consolidar no crea ni destruye utilidad.
            'ebit': r['operacion'],
            # Lo vendido menos lo comprado entre empresas del grupo: su propio
            # renglón, DEBAJO de la operación (ya está en el EBT y en la
            # utilidad, no en el EBIT ni en el EBITDA). Ver consolidacion.
            'diferencia_ic': c.get('diferencia_ic', r.get('diferencia_ic')),
            'ebt': r['antes_impuestos'],
            'utilidad_neta': r['neta'],
            'activos_totales': b['activo'], 'pasivos_totales': b['pasivo'],
            'patrimonio': b['capital'],
            'es_cierre_anual': bool(b.get('cierre')),
            'descuadre': b.get('descuadre', 0.0),
            # Un mes incompleto lo es para el grupo si lo es para cualquiera:
            # basta que a una empresa le falte el cierre para que el EBITDA
            # consolidado salga inflado.
            'mes_incompleto': any(
                (s.get(periodo) or {}).get('mes_incompleto')
                for s in series_empresa.values()),
        }
        for k in suma:
            fila[k] = suma[k] if presente[k] else None
        fila.update(_costo_funcion_grupo(periodo, fila, c, series_empresa,
                                         fin.get('interco') or {}))
        if 'otros_ingresos_no_recurrentes' in fila and fila.get('depreciacion') is not None:
            fila['ebitda_recurrente'] = (fila['ebit'] + fila['depreciacion']
                                         - fila['otros_ingresos_no_recurrentes'])
        # Apertura: el grupo conserva su balance y sus flujos van vacíos, igual
        # que cada empresa (ver mapeo_kpis.fila_financiera).
        if c.get('apertura'):
            fila['es_apertura'] = True
            for k in ('ingresos', 'costo_servicio', 'gastos_operacion',
                      'gastos_financieros', 'impuestos', 'depreciacion',
                      'costo_antes_dya', 'costo_alta'):
                fila[k] = None
        for k, elim in (('activo_circulante', c.get('eliminado_activo') or 0.0),
                        ('pasivo_circulante', c.get('eliminado_pasivo') or 0.0)):
            if fila[k] is not None:
                fila[k] -= elim
        salida.append(fila)
    return salida


def _costo_funcion_grupo(periodo, fila, c, series_empresa, interco):
    """Costo por función del Grupo y la intercompañía no emparejada, por causa.

    El consolidado ya eliminó la intercompañía que EMPAREJA (`eliminado_
    resultados`, ver consolidacion.consolidar) y la quitó de los gastos. Aquí
    no se toca ese total: solo se REPARTE entre costo del servicio y gasto,
    igual que en cada empresa, así que EBIT, EBITDA y utilidad del Grupo no se
    mueven.
      · costo del servicio del Grupo = suma de las empresas − la parte
        intercompañía que las empresas tenían en su costo del servicio (sin
        pasar de lo que el consolidado eliminó);
      · gasto = (costo + gasto del consolidado) − costo del servicio.
    El consolidado elimina TODO lo vendido al grupo de los ingresos y TODO lo
    comprado al grupo del costo y el gasto; lo que no empareja va en su propio
    renglón (`diferencia_ic`, debajo de la operación). Aquí se publica, por
    causa:
      · ic_desfase_facturas = ventas IC facturadas − compras IC facturadas
        (= diferencia_ic; lo explica el cuadre por pareja);
      · ic_fuera_de_cuentas = compras IC facturadas − costo IC en cuentas
        marcadas IC (el comprador lo registró en otra cuenta: se elimina del
        gasto y se publica para que se corrija con una regla).
    La venta y el costo de activo fijo salen de ingresos y gasto, igual que en
    cada empresa, a «otros ingresos no recurrentes».
    Si alguna empresa no trae costo por función, el Grupo tampoco: mezclar
    criterios daría un margen que no es ninguno de los dos.
    """
    filas = [s.get(periodo) for s in series_empresa.values()]
    filas = [f for f in filas if f]
    if not filas or any(f.get('origen_costo') != 'detective' for f in filas):
        return {}
    suma = lambda k: sum(f.get(k) or 0.0 for f in filas)       # noqa: E731
    eliminado = c.get('eliminado_resultados') or 0.0
    # Lo que el consolidado quitó del costo y el gasto: todas las compras al
    # grupo. Un finanzas.json anterior solo traía `eliminado_resultados`, que
    # entonces era el mismo número para los dos lados.
    compras_elim = c.get('eliminado_compras', eliminado) or 0.0
    ic_directo = min(suma('costo_ic_directo'), compras_elim)
    ing_nr, costo_nr = suma('ingreso_no_recurrente'), suma('costo_no_recurrente')
    total = (fila.get('costo_servicio') or 0.0) + (fila.get('gastos_operacion') or 0.0)
    cs = suma('costo_servicio') - ic_directo
    # Ventas y compras IC del mes: las del consolidado, que es lo que de verdad
    # se eliminó; las de `interco` solo si el consolidado no las trae.
    ventas = eliminado if 'eliminado_compras' in c else sum(
        ((interco.get(e) or {}).get(periodo) or {}).get('ingresos') or 0.0 for e in interco)
    compras = compras_elim if 'eliminado_compras' in c else sum(
        ((interco.get(e) or {}).get(periodo) or {}).get('gastos') or 0.0 for e in interco)
    return {
        'origen_costo': 'detective',
        'costo_registrado': fila.get('costo_servicio'),
        'ingresos': (fila.get('ingresos') or 0.0) - ing_nr,
        'ingreso_no_recurrente': ing_nr,
        'costo_no_recurrente': costo_nr,
        'otros_ingresos_no_recurrentes': round(ing_nr - costo_nr, 2),
        'costo_servicio': cs,
        'gastos_operacion': total - cs - costo_nr,
        'costo_antes_dya': suma('costo_antes_dya') - ic_directo,
        'dya_operativa': suma('dya_operativa'),
        # Lo intercompañía del costo del servicio se clasificó con reglas de
        # confianza alta; al eliminarlo sale también de la parte alta.
        'costo_alta': max(0.0, suma('costo_alta') - ic_directo),
        'costo_ic_directo': ic_directo,
        'costo_ic_cuentas': suma('costo_ic_cuentas'),
        'costo_sin_clasificar': suma('costo_sin_clasificar'),
        'partidas_no_recurrentes': suma('partidas_no_recurrentes'),
        'ic_ventas_facturas': ventas,
        'ic_compras_facturas': compras,
        'ic_eliminado': eliminado,
        'ic_compras_eliminadas': compras_elim,
        'ic_desfase_facturas': ventas - compras,
        'ic_fuera_de_cuentas': compras - suma('costo_ic_cuentas'),
    }


# Fila de indicadores ← renglón del estado de flujo de efectivo.
DEL_ESTADO_FLUJO = {'flujo_operacion_estado': 'operacion', 'fcf_estado': 'fcf_empresa',
                    'fcf_accionista_estado': 'fcf_accionista',
                    'inversion_af_estado': 'activo_fijo', 'dya_estado': 'dya'}


def poner_flujo_operacion(crudas, flujo):
    """Pone en cada fila lo que los indicadores toman del estado de flujo de ese
    mes (DEL_ESTADO_FLUJO): la operación, el flujo libre de la empresa y al
    accionista, la inversión en activo fijo y la D&A. La apertura y los meses
    sin estado quedan sin ellos (los indicadores salen vacíos, no en cero)."""
    for clave, filas in crudas.items():
        est = flujo.get('__CONSOL__' if clave == CLAVE_GRUPO else clave) or {}
        for f in filas:
            e = est.get(f.get('periodo'))
            if e and not f.get('es_apertura'):
                for campo, renglon in DEL_ESTADO_FLUJO.items():
                    if renglon in e:
                        f[campo] = e[renglon]


# ---------------------------------------------------------------------------
# Bases de las razones de días
# ---------------------------------------------------------------------------
BASES_DIAS_PAGO = ('costo_de_ventas', 'costos_operativos_efectivo')

# La resolución del dato: los importes se publican al peso con dos decimales,
# así que por debajo de un peso no hay información, hay ruido de redondeo.
RESOLUCION_IMPORTE = 1.0


class ConvencionDesconocida(ValueError):
    """Se configuró una convención de cálculo que el código no implementa."""


def bases_de_dias(fila, interco_mes, convenciones):
    """Contra qué se miden los días de cobranza y los días de pago.

    **Cobranza.** Las cuentas por cobrar de este catálogo son a TERCEROS: los
    saldos con empresas del grupo viven en Deudores Diversos y en las cuentas de
    partes relacionadas, no ahí. Medirlas contra los ingresos de libros —que sí
    traen la facturación intercompañía— da días de cobranza bajos, y el sesgo es
    peor en la empresa que más le factura al grupo. Se usan los ingresos a
    terceros.

    **Pago.** El denominador clásico es el costo de ventas. Eso supone que las
    compras pasan por ahí, y en este grupo no pasan. La convención la declara el
    cliente en su configuración; aquí solo se aplica la que haya elegido, y una
    desconocida LEVANTA en vez de caer a la clásica: un tablero que dice medir
    contra una base y mide contra otra no da ninguna señal de estarlo haciendo.
    """
    conv = (convenciones or {}).get('base_dias_pago') or 'costo_de_ventas'
    if conv not in BASES_DIAS_PAGO:
        raise ConvencionDesconocida(
            f'base_dias_pago = {conv!r} no está implementada. Las disponibles '
            f'son: {", ".join(BASES_DIAS_PAGO)}.')

    ic = interco_mes or {}
    ing = fila.get('ingresos')
    base_cob = None if ing is None else ing - (ic.get('ingresos') or 0.0)

    if conv == 'costo_de_ventas':
        base_pag = fila.get('costo_servicio')
    else:
        # Salidas operativas en efectivo: costo más gastos de operación, menos
        # la depreciación, que está dentro de los gastos y no se le paga a nadie.
        partes = (fila.get('costo_servicio'), fila.get('gastos_operacion'),
                  fila.get('depreciacion'))
        base_pag = (None if any(p is None for p in partes)
                    else partes[0] + partes[1] - partes[2])
    if base_pag is not None:
        base_pag -= (ic.get('gastos') or 0.0)

    # UNA BASE QUE NO ES POSITIVA NO ES UNA BASE.
    #
    # Hay empresas del grupo que le facturan casi todo al propio grupo. Al
    # quitarles lo intercompañía, sus ventas a terceros quedan en cero o en
    # negativo —la facturación entre hermanas del mes llega a superar el ingreso
    # registrado en el mayor, por diferencias de fecha entre el documento y su
    # póliza—. Dividir entre eso produjo días de cobranza y días de pago
    # negativos, de miles de días.
    #
    # Un número negativo de días no se puede leer mal de una sola forma: parece
    # un error de captura, o un cobro anticipado, o cualquier cosa menos lo que
    # es. Se devuelve None y el tablero muestra el hueco con su explicación:
    # esta empresa opera esencialmente dentro del grupo y sus días contra
    # terceros no significan nada.
    # El corte es UN PESO, no cero, y la diferencia importó de verdad. Los
    # importes se publican con dos decimales, así que por debajo de un peso ya
    # no hay dato: lo que queda es ruido de punto flotante de restar dos cifras
    # casi iguales. Una empresa quedó con base de 1e-14 y sus días de cobranza
    # salieron en 1.8 × 10^16 — un número que la pantalla habría mostrado tal
    # cual. Cero no basta como frontera porque el ruido cae de los dos lados.
    motivo = None
    if base_cob is not None and base_cob < RESOLUCION_IMPORTE:
        base_cob, motivo = None, 'sin_ventas_a_terceros'
    if base_pag is not None and base_pag < RESOLUCION_IMPORTE:
        base_pag = None
        motivo = motivo or 'sin_compras_a_terceros'
    return base_cob, base_pag, motivo


def leer_convenciones(pol):
    """Traduce las convenciones capturadas a los valores que usa el cálculo.

    Se valida aquí y se levanta al primer error, no se ignora lo que no se
    entienda. Una convención mal escrita que cae en silencio al valor por
    defecto produce un tablero que dice medir de una forma y mide de otra.
    """
    c = dict(pol.convenciones or {})
    out = {'base_dias_pago': c.get('base_dias_pago') or 'costo_de_ventas'}
    if out['base_dias_pago'] not in BASES_DIAS_PAGO:
        raise ConvencionDesconocida(
            f"base_dias_pago = {out['base_dias_pago']!r} no está implementada. "
            f"Las disponibles son: {', '.join(BASES_DIAS_PAGO)}.")
    try:
        out['dias_anio'] = int(float(c.get('dias_anio') or rz.DIAS_ANIO))
        out['holgura_semaforo'] = float(
            c.get('holgura_semaforo') or rz.HOLGURA_AMARILLO)
        banda = c.get('banda_tasa_efectiva')
        if banda:
            lo, hi = (float(x) for x in str(banda).split(','))
        else:
            lo, hi = av.BANDA_TASA_EFECTIVA
        out['banda_tasa_efectiva'] = (lo, hi)
    except (TypeError, ValueError) as e:
        raise ConvencionDesconocida(
            f'Una convención de cálculo no se pudo leer: {e}. '
            f'`dias_anio` y `holgura_semaforo` son números; '
            f'`banda_tasa_efectiva` son dos números separados por coma.')
    if out['dias_anio'] <= 0:
        raise ConvencionDesconocida('dias_anio tiene que ser positivo.')
    if not 0 <= out['holgura_semaforo'] < 1:
        raise ConvencionDesconocida(
            'holgura_semaforo va en tanto por uno, entre 0 y 1 — 0.10 es 10%.')
    lo, hi = out['banda_tasa_efectiva']
    if lo >= hi:
        raise ConvencionDesconocida(
            'banda_tasa_efectiva: el límite inferior tiene que ser menor que '
            'el superior.')
    return out


def depurar_dias(r, dias_anio):
    """Suprime las razones de días cuando dejan de describir lo que nombran.

    Una empresa tenía millones por cobrar contra unas pocas decenas de miles de
    ventas a terceros en el mes: días de cobranza, miles. La división es
    correcta y el resultado
    no significa nada — el saldo por cobrar no lo explican esas ventas, así que
    no es un plazo de cobranza sino otra cosa (saldos viejos, o partidas que el
    registro intercompañía todavía no reconoce).

    El límite es un año, y no es un número de ajuste: la razón se construye
    anualizando el mes, así que un año es el horizonte completo que el cálculo
    abarca. Pasado eso, el numerador no cabe en el denominador ni una vez, y lo
    que el indicador está diciendo es "este saldo no viene de aquí".

    Se suprime en vez de recortarse. Un valor recortado al límite se ve como un
    dato y se compara contra la meta como si lo fuera.
    """
    limite = dias_anio
    motivos = {}
    # La versión de doce meses se depura igual: con un año de ventas en el
    # denominador, un saldo que no cabe ni una vez tampoco es un plazo.
    for suf in ('', '_ttm'):
        quitados = False
        for k in ('dso', 'dio', 'dpo'):
            k = k + suf
            if r.get(k) is not None and r[k] > limite:
                motivos[k] = r[k]
                r[k] = None
                quitados = True
        if quitados:
            # El ciclo de efectivo es la suma de los tres: si falta uno, no existe.
            r['ccc' + suf] = None
    return motivos


def costo_inmaterial(fila):
    """¿El costo de ventas es tan chico que el margen bruto no dice nada?

    No lleva un umbral inventado: la pregunta es si el costo de ventas explica
    los costos del negocio, y se contesta comparándolo contra el total de
    costos y gastos de operación. Si el costo directo es la parte menor de lo
    que la empresa gasta en operar, el margen bruto no es un margen bruto — es
    casi el 100% y no se puede comparar contra nada.
    """
    c, g = fila.get('costo_servicio'), fila.get('gastos_operacion')
    if c is None or g is None:
        return False
    total = abs(c) + abs(g)
    return total > 0 and abs(c) < abs(g)


def costo_inmaterial_al_cierre(serie):
    """¿El margen bruto deja de ser interpretable en esta entidad? (para el
    aviso de arriba de la pantalla)

    Se mira la SUMA de los doce meses que terminan en el último mes CERRADO,
    no el último mes de la serie. El último mes suele estar a medio registrar:
    sin su costo, el costo del servicio sale chico contra el gasto y el aviso
    decía que el margen del Grupo "no es interpretable" justo cuando la tabla
    de doce meses daba un margen bruto perfectamente normal. Un mes suelto
    también lo hace saltar por un solo asiento tardío.
    Devuelve (inmaterial, periodo en que termina la ventana)."""
    agg, periodo = _ventana_al_cierre(serie)
    if agg is None:
        return False, None
    return costo_inmaterial(agg), periodo


def _ventana_al_cierre(serie):
    """({costo_servicio, gastos_operacion} sumados en los doce meses que
    terminan en el último mes cerrado, periodo final), o (None, None)."""
    filas = [f for f in serie if not f.get('es_apertura')]
    cerrados = [i for i, f in enumerate(filas)
                if not f.get('mes_incompleto') and f.get('costo_servicio') is not None]
    if not cerrados:
        return None, None
    fin = cerrados[-1]
    ventana = filas[max(0, fin - 11):fin + 1]
    return ({'costo_servicio': _sumar([f.get('costo_servicio') for f in ventana]),
             'gastos_operacion': _sumar([f.get('gastos_operacion') for f in ventana])},
            filas[fin]['periodo'])


def proporcion_costo_servicio(serie):
    """Qué parte de lo que la entidad gasta en operar (costo del servicio +
    gasto de operación) es costo del servicio, en la misma ventana del aviso.
    None si no hay con qué calcularla."""
    agg, _ = _ventana_al_cierre(serie)
    if agg is None or agg['costo_servicio'] is None or agg['gastos_operacion'] is None:
        return None
    c, g = abs(agg['costo_servicio']), abs(agg['gastos_operacion'])
    return c / (c + g) if c + g > 0 else None


def aviso_costo_inmaterial(series):
    """El aviso de arriba de la pantalla, o None si ninguna entidad lo amerita.

    Dice la proporción REAL de cada entidad, sin redondear hacia arriba: el
    texto anterior decía «casi todo lo que gasta no es costo del servicio», y
    para una empresa cuyo costo del servicio rondaba la mitad eso exageraba."""
    inmateriales = sorted(c for c, s in series.items()
                          if costo_inmaterial_al_cierre(s)[0])
    if not inmateriales:
        return None
    partes = []
    for c in inmateriales:
        p = proporcion_costo_servicio(series[c])
        # Truncado, no redondeado: 49.6 % redondeado sería «50 %», y el aviso
        # existe justo porque la proporción es MENOR a la mitad.
        partes.append(f'{c} ({int(p * 100)} %)' if p is not None else c)
    return (f'El margen bruto no es interpretable en {", ".join(partes)}: en sus '
            f'últimos doce meses cerrados, el costo de prestar el servicio es '
            f'menos de la mitad de lo que gastan en operar (entre paréntesis, la '
            f'parte que sí lo es), así que su margen bruto no se puede comparar '
            f'con el de las demás.')


# ---------------------------------------------------------------------------
def _preparar(filas, supuestos, interco, conv, entradas, empresa):
    """Cada mes listo para derivar: con sus entradas manuales, sus supuestos y
    sus bases de días. Lo comparten procesar() —el mes— y series_periodicas()
    —trimestres, años—: un mes se prepara de una sola forma, la use quien la
    use. Devuelve (fila, supuestos de la fila) por cada mes."""
    for f in filas:
        f = dict(f)
        # Los supuestos se resuelven POR FILA, no una vez para toda la serie.
        # Una beta capturada para una empresa y un periodo concreto no serviría
        # de nada si el costo de capital se calculara con un único juego de
        # supuestos para las 81 filas — y el que quedaría es el global, así que
        # la captura específica desaparecería sin dejar rastro.
        sup_fila = supuestos
        sup_manuales = []
        if entradas is not None:
            resueltas = entradas.resolver(empresa or f.get('empresa') or '',
                                          f['periodo'])
            f = em.aplicar_a_fila(f, resueltas)
            sup_fila = em.aplicar_a_supuestos(supuestos, resueltas)
            sup_manuales = [k for k in sup_fila if k in resueltas]
        # LOS SUPUESTOS QUE DE VERDAD SE USARON, guardados en la fila.
        #
        # La tabla de costo de capital mostraba los de la CONFIGURACIÓN, no
        # éstos. Así que capturar una tasa libre de riesgo nueva movía el Ke
        # —el cálculo sí los usaba— pero la tabla que explica de dónde sale el
        # Ke seguía enseñando el valor viejo. Peor: la beta parecía funcionar,
        # porque la capturada y la de la semilla coincidían por casualidad.
        #
        # `_manuales` dice cuáles vinieron de una captura, para que la columna
        # de origen no llame "observado" a algo que alguien escribió a mano.
        f['_supuestos'] = dict(sup_fila)
        f['_supuestos_manuales'] = sup_manuales
        f['base_cobranza'], f['base_pago'], f['sin_base_dias'] = bases_de_dias(
            f, (interco or {}).get(f['periodo']), conv)
        f['costo_inmaterial'] = costo_inmaterial(f)
        yield f, sup_fila


def procesar(filas, supuestos, metas, interco=None, conv=None, entradas=None,
             empresa=None):
    """Deriva, calcula razones y pinta semáforo para una serie completa.

    `entradas` son las capturas manuales del cliente. Se aplican ANTES de
    derivar nada: si se aplicaran después, una sobrescritura de ingresos
    quedaría en la fila pero los márgenes seguirían calculados con el valor
    viejo, y la pantalla mostraría un ingreso corregido con un margen que no
    corresponde a él.
    """
    derivadas, anterior = [], None
    for f, sup_fila in _preparar(filas, supuestos, interco, conv, entradas, empresa):
        d = rz.derivar_estado(f, sup_fila, anterior)
        derivadas.append(d)
        anterior = d

    salida = []
    for i, d in enumerate(derivadas):
        ttm = rz.calcular_ttm(derivadas, i)
        if ttm:
            # La tasa del año, con la MISMA regla y la misma banda que el mes y
            # que los periodos agregados.
            ttm['tasa_efectiva'], ttm['tasa_confiable'] = av.tasa_efectiva_de(
                ttm.get('impuestos'), ttm.get('ebt'), conv.get('banda_tasa_efectiva'))
        ant = derivadas[i - 1] if i else None
        # El mismo mes del año anterior, para el crecimiento de ventas.
        hace_un_anio = derivadas[i - rz.PERIODOS_POR_ANIO] if i >= rz.PERIODOS_POR_ANIO else None
        r = rz.razones(d, ant, ttm, dias_anio=conv['dias_anio'],
                       fila_hace_un_anio=hace_un_anio)
        suprimidos = depurar_dias(r, conv['dias_anio'])
        du = rz.dupont_5_factores(d, ant)
        fila = {'periodo': d['periodo']}
        if suprimidos:
            fila['dias_no_explicados'] = sorted(suprimidos)
        for k in CAMPOS_DERIVADOS:
            v = d.get(k)
            # Las banderas y los motivos pasan tal cual. `_r` convierte a float
            # lo que le den y devuelve None cuando no puede: un motivo de
            # supresión como 'sin_ventas_a_terceros' salía anulado, así que el
            # tablero no podía explicar el hueco que él mismo había dejado.
            # Las banderas, los motivos y el rastro de captura manual pasan
            # tal cual. `_r` convierte a float lo que le den y devuelve None
            # cuando no puede: el diccionario de marcas manuales salía anulado
            # y el tablero no podía resaltar lo que él mismo había marcado.
            fila[k] = (v if isinstance(v, (bool, str, dict, list))
                       else _r(v, 6 if k in CAMPOS_TASA else 2))
        # TODO INDICADOR DEL CATÁLOGO VIVE EN UN SOLO LUGAR: `r`.
        #
        # El catálogo declara de dónde sale cada uno, y aquí se resuelve de una
        # vez. Antes el tablero buscaba primero en las razones y, si no estaba,
        # en los campos derivados — y esa búsqueda de respaldo deshacía las
        # supresiones: la tasa efectiva se anula en razones() cuando no es
        # confiable, y reaparecía desde el campo crudo con su valor absurdo.
        #
        # Que falte una llave significa ahora una sola cosa: no se pudo
        # calcular. Sin segundas lecturas.
        valores = {}
        for k, cat in rz.CATALOGO_KPIS.items():
            v = d.get(k) if cat['fuente'] == 'derivado' else r.get(k)
            if v is not None:
                valores[k] = v
            if cat['ttm'] and r.get(cat['ttm']) is not None:
                valores[cat['ttm']] = r[cat['ttm']]
        # Las razones llevan más decimales: un margen redondeado a dos queda en
        # 0.19 y pierde justo la diferencia contra una meta de 0.19.
        fila['r'] = {k: _r(v, 6) for k, v in valores.items()}
        fila['dupont'] = {k: _r(v, 6) for k, v in du.items() if v is not None}
        # NO se publica el semáforo ya resuelto, y es deliberado. El tablero
        # tiene que recalcularlo de todos modos: el usuario puede ver la base de
        # doce meses, y entonces lo que hay que comparar contra la meta es el
        # acumulado, no el valor del mes. Un semáforo precocido contra el mes
        # sería un segundo dato que dice lo mismo de otra forma, y el día que
        # los dos no coincidan nadie sabría cuál manda.
        salida.append(fila)
    return salida


# ---------------------------------------------------------------------------
# PERIODICIDAD: los indicadores por trimestre, semestre, año…
# ---------------------------------------------------------------------------
# Cuántos periodos caben en un año. Solo los que reparten los doce meses en
# partes iguales y alineadas al calendario —un trimestre empieza en enero,
# abril, julio u octubre—: un "periodo de 5 meses" no corresponde a ningún
# cierre que alguien pueda reconocer. El 12 (mensual) ya es la serie de siempre.
PERIODICIDADES = (6, 4, 3, 2, 1)

# Qué se SUMA y qué se toma AL CIERRE al juntar meses. Es la distinción de
# siempre: un trimestre de ingresos es la suma de sus tres meses; el
# patrimonio de un trimestre es el del último día, no la suma de tres fotos.
FLUJOS_PERIODO = ('ingresos', 'costo_servicio', 'gastos_operacion',
                  'depreciacion', 'ebit', 'ebitda', 'ebt', 'gastos_financieros',
                  'impuestos', 'utilidad_neta',
                  # costo por función: sin ellos el trimestre o el año no
                  # tendrían margen antes de D&A ni confianza del costo
                  'costo_antes_dya', 'costo_alta',
                  # del estado de flujo (finanzas/flujo_efectivo)
                  'flujo_operacion_estado', 'fcf_estado', 'fcf_accionista_estado',
                  'inversion_af_estado', 'dya_estado')
SALDOS_PERIODO = ('activo_circulante', 'activo_fijo', 'activos_totales',
                  'cuentas_x_cobrar', 'cuentas_x_pagar', 'deuda_con_costo',
                  'efectivo', 'inventarios', 'pasivo_circulante',
                  'pasivos_totales', 'patrimonio', 'partes_relacionadas',
                  'descuadre')


def _sumar(vals):
    """Suma de un flujo, o None si falta un mes: un trimestre con un mes sin
    dato no es un trimestre, es un número más chico que se ve igual."""
    return sum(vals) if vals and all(v is not None for v in vals) else None


def series_periodicas(filas, supuestos, interco=None, conv=None, entradas=None,
                      empresa=None, periodicidades=PERIODICIDADES):
    """{periodicidad: [periodo, …]} con las razones de cada periodo.

    NO SE PROMEDIAN RAZONES. El margen de un año es el EBITDA del año entre los
    ingresos del año, no el promedio de doce márgenes mensuales: un mes chico
    con un margen raro pesaría lo mismo que diciembre. Así que se juntan las
    cifras —flujos sumados, saldos al cierre— y se calculan las razones del
    periodo con las MISMAS funciones del mes (derivar_estado y razones), que
    anualizan con los periodos que caben en un año. Ninguna fórmula se copia.

    Un periodo al que le faltan meses (el año en curso, el trimestre que no ha
    terminado) sale marcado `completo: False`: el tablero lo trata como dudoso,
    porque nueve meses de ingresos se leen igual que doce.
    """
    from collections import OrderedDict
    conv = conv or {}
    preparadas = list(_preparar(filas, supuestos, interco, conv, entradas, empresa))
    banda = conv.get('banda_tasa_efectiva')
    salida = {}
    for p in periodicidades:
        meses_por_periodo = rz.PERIODOS_POR_ANIO // p
        bloques = OrderedDict()
        for f, sup in preparadas:
            llave = (f['anio'], (f['mes'] - 1) // meses_por_periodo + 1)
            bloques.setdefault(llave, []).append((f, sup))
        filas_p, anterior, derivadas_p = [], None, []
        for (anio, idx), meses in bloques.items():
            fs = [m[0] for m in meses]
            agg = {'empresa': fs[-1].get('empresa'), 'anio': anio,
                   'periodo': f'{anio}-{p}-{idx}'}
            for c in FLUJOS_PERIODO:
                agg[c] = _sumar([x.get(c) for x in fs])
            for c in SALDOS_PERIODO:
                agg[c] = fs[-1].get(c)
            agg['tasa_efectiva'], agg['tasa_confiable'] = av.tasa_efectiva_de(
                agg['impuestos'], agg['ebt'], banda)
            ic_meses = [(interco or {}).get(x['periodo']) or {} for x in fs]
            ic = {'ingresos': sum(i.get('ingresos') or 0.0 for i in ic_meses),
                  'gastos': sum(i.get('gastos') or 0.0 for i in ic_meses)}
            agg['base_cobranza'], agg['base_pago'], agg['sin_base_dias'] = \
                bases_de_dias(agg, ic, conv)
            agg['costo_inmaterial'] = costo_inmaterial(agg)
            # Los supuestos del último mes: son los vigentes al cerrar el periodo.
            d = rz.derivar_estado(agg, meses[-1][1], anterior)
            # El mismo periodo del año anterior: p periodos atrás (un trimestre
            # contra el mismo trimestre, un año contra el anterior).
            r = rz.razones(d, anterior, None, dias_anio=conv.get('dias_anio'),
                           periodos_por_anio=p,
                           fila_hace_un_anio=derivadas_p[-p] if len(derivadas_p) >= p else None)
            depurar_dias(r, conv.get('dias_anio') or rz.DIAS_ANIO)
            # Un periodo a medias no tiene crecimiento: nueve meses de 2026
            # contra el año completo de 2025 saldría "−8%" sin serlo.
            if len(fs) != meses_por_periodo:
                r['crecimiento_ventas'] = None
            valores = {}
            for k, cat in rz.CATALOGO_KPIS.items():
                v = d.get(k) if cat['fuente'] == 'derivado' else r.get(k)
                if v is not None:
                    valores[k] = _r(v, 6)
            filas_p.append({
                'periodo': agg['periodo'], 'anio': anio, 'idx': idx,
                'meses': len(fs), 'completo': len(fs) == meses_por_periodo,
                'ultimo_mes': fs[-1]['periodo'],
                'mes_incompleto': any(x.get('mes_incompleto') for x in fs),
                'es_cierre_anual': any(x.get('es_cierre_anual') for x in fs),
                'r': valores})
            anterior = d
            derivadas_p.append(d)
        salida[str(p)] = filas_p
    return salida


# ---------------------------------------------------------------------------
def main():
    import repositorio as repo
    cliente = repo.cliente_actual(repo.almacen_por_defecto())
    pol = cliente.politica
    supuestos = dict(pol.supuestos)
    # Las metas son de cada empresa y del Grupo (ver PoliticaFinanciera.
    # metas_por_entidad). Se resuelven más abajo, cuando ya se sabe qué series hay.
    hay_metas = bool(pol.metas_por_entidad or pol.metas)
    print(f'cliente: {cliente.nombre} · norma: {cliente.normas}')
    if not supuestos:
        print('  AVISO: sin supuestos de costo de capital. El WACC, el ROIC '
              'contra WACC y el EVA no se van a poder calcular.')
        print('  Se llenan con: python finanzas/configuracion/configurar.py '
              '--sembrar-politica')
    if not hay_metas:
        print('  AVISO: sin metas configuradas. Los indicadores salen sin '
              'semáforo — no hay contra qué compararlos.')

    # El vocabulario extra del cliente se aplica ANTES de leer nada del ERP:
    # después, los rubros ya estarían clasificados con el de fábrica.
    mk.aplicar_vocabulario_cliente(getattr(pol, 'vocabulario_rubros', None))

    # Las capturas manuales del equipo. Se cargan aquí y no dentro del bucle:
    # leer el archivo una vez por empresa multiplicaría el trabajo y, peor,
    # abriría la puerta a que dos series se construyeran con versiones
    # distintas si alguien guarda a media corrida.
    entradas = em.cargar(repo.almacen_por_defecto(), cliente)
    if entradas.entradas:
        n_sob = len(entradas.sobrescrituras())
        print(f'  entradas manuales: {len(entradas.entradas)} '
              f'({n_sob} sobrescritura(s) de cifras calculadas)')

    conv = leer_convenciones(pol)
    print(f'  convenciones: días/año {conv["dias_anio"]} · '
          f'holgura {conv["holgura_semaforo"]:.0%} · '
          f'base de días de pago "{conv["base_dias_pago"]}"')

    ruta_fin = os.path.join(AQUI, 'finanzas.json')
    if not os.path.exists(ruta_fin):
        print('Falta finanzas.json. Corre antes exportar_finanzas.py: el '
              'consolidado de este archivo se construye sobre aquél para que '
              'las dos pantallas no puedan contradecirse.')
        return 1
    with open(ruta_fin, encoding='utf-8') as f:
        fin = json.load(f)

    anio_min = cliente.retencion.anio_minimo()
    empresas = [e for e in fin['empresas']]

    # El costo por función (detective_costos) con las reglas del cliente y las
    # de sus contrapartes de financiamiento. Sin reglas del cliente se usan
    # solo las de fábrica: lo que no reconozcan queda en gasto y se cuenta
    # como "sin clasificar", nunca se adivina.
    import detective_costos as dc
    reglas_costos = dc.reglas_del_cliente(pol)
    print(f'  costo por función: {len(pol.reglas_costos)} reglas del cliente, '
          f'versión {dc.version_reglas(reglas_costos)}')
    aviso_ptu = ('Desde dic-2026 la PTU se presenta como gasto de personal, arriba '
                 'del EBITDA (antes iba junto con el impuesto a la utilidad). Todo el '
                 'histórico está recalculado con el mismo criterio.')

    crudas, series_idx = {}, {}
    for ini in empresas:
        filas = mk.serie_financiera(ini, anio_min, cliente.normas, reglas_costos)
        crudas[ini] = filas
        series_idx[ini] = {f['periodo']: f for f in filas}
        print(f'  {ini}: {len(filas)} periodos')

    cons = serie_consolidada(fin, series_idx)
    if cons:
        crudas[CLAVE_GRUPO] = cons
        print(f'  consolidado: {len(cons)} periodos')
    # El flujo de operación y el flujo libre de cada mes: del estado de flujo
    # que ya calculó exportar_finanzas (finanzas/flujo_efectivo).
    poner_flujo_operacion(crudas, fin.get('flujo') or {})

    salida = {
        'cliente': cliente.nombre,
        'norma': cliente.normas,
        'clave_grupo': CLAVE_GRUPO,
        'empresas': empresas,
        'nombres': fin.get('nombres', {}),
        'periodos': fin.get('periodos', []),
        'metas': {},          # {entidad: {indicador: meta}}; se llena abajo
        'supuestos': supuestos,
        'fuentes': dict(pol.fuentes),
        'catalogo': rz.CATALOGO_KPIS,
        'familias': [{'id': k, 'nombre': n} for k, n in rz.FAMILIAS],
        'holgura_semaforo': conv['holgura_semaforo'],
        'series': {},
        'periodicas': {},     # {entidad: {periodicidad: [periodo, …]}}
        'avisos': [aviso_ptu],
    }
    convenciones_pub = dict(pol.convenciones)
    salida['convenciones'] = convenciones_pub
    # EL CÁLCULO COMPLETO DE LA RENTABILIDAD (finanzas/calculo_rentabilidad):
    # por empresa, TODAS las cuentas de resultados con su renglón, su regla, su
    # confianza y su porqué, y su efecto en la utilidad de cada mes; y la
    # eliminación intercompañía del Grupo por renglón. Es lo que la tabla
    # «Cálculo de rentabilidad» abre nivel por nivel. Más las reglas con que se
    # calculó y su versión, para que el tablero distinga lo publicado de lo que
    # alguien acaba de editar en la configuración.
    salida['costos'] = {
        'version': dc.version_reglas(reglas_costos),
        'reglas': list(pol.reglas_costos),
        'contrapartes_financiamiento': list(pol.contrapartes_financiamiento),
        'reglas_fabrica': [dict(r) for r in dc.REGLAS_FABRICA_VALIDADAS],
        'categorias': list(dc.CATEGORIAS[:-1]),
        'confianzas': list(dc.CONFIANZAS),
        'limitaciones': list(dc.LIMITACIONES),
        'calculo': {},
        'eliminacion': {},
    }
    for ini in empresas:
        cuentas_e, saldos_e = mk.cargar_empresa(ini)
        clasif_e = dc.clasificar_catalogo_resultados(cuentas_e, ini, reglas_costos,
                                                     cliente.normas)
        salida['costos']['calculo'][ini] = cr.calculo_empresa(
            cuentas_e, saldos_e, clasif_e, anio_min, cliente.normas)
    for f in crudas.get(CLAVE_GRUPO, []):
        if f.get('origen_costo') == 'detective' and not f.get('es_apertura'):
            salida['costos']['eliminacion'][f['periodo']] = {
                k: _r(v) for k, v in cr.eliminacion_grupo(f).items()}
    interco = fin.get('interco') or {}
    for clave, filas in crudas.items():
        # El consolidado NO lleva ajuste de intercompañía: sus ingresos y gastos
        # ya vienen eliminados. Restárselo otra vez lo quitaría dos veces.
        ic = {} if clave == CLAVE_GRUPO else interco.get(clave, {})
        # El consolidado NO recibe las entradas manuales: ya se construyó sobre
        # los estados de las empresas, que sí las llevan. Aplicárselas otra vez
        # sumaría dos veces la misma corrección.
        ent_serie = None if clave == CLAVE_GRUPO else entradas
        metas_ent = pol.metas_de(clave)
        salida['metas'][clave] = metas_ent
        salida['series'][clave] = procesar(filas, supuestos, metas_ent, ic, conv,
                                           ent_serie, clave)
        # Las mismas cifras por trimestre, semestre, año… (ver series_periodicas).
        salida['periodicas'][clave] = series_periodicas(filas, supuestos, ic, conv,
                                                        ent_serie, clave)

    # La tabla «Cálculo de rentabilidad» tiene que decir lo mismo que el resto
    # del tablero, renglón por renglón. Si no, se dice aquí y arriba en la
    # pantalla; la tabla lo marca además en su pie.
    descuadres = cr.verificar_contra_series(
        salida['costos']['calculo'], salida['costos']['eliminacion'],
        salida['series'], CLAVE_GRUPO)
    if descuadres:
        print(f'  AVISO: el cálculo de rentabilidad no cuadra en {len(descuadres)} caso(s):')
        for d in descuadres[:10]:
            print(f'    {d}')
        salida['avisos'].append(
            f'La tabla «Cálculo de rentabilidad» no cuadra con las cifras publicadas '
            f'en {len(descuadres)} caso(s). Su pie dice en qué columna.')
    else:
        print('  cálculo de rentabilidad: cuadra con lo publicado en todas las '
              'empresas, el Grupo y todos los meses')

    # --- Avisos que el tablero muestra arriba, no escondidos en un log -------
    faltan = [k for k in ('rf', 'beta', 'erp', 'kd') if k not in supuestos]
    if faltan:
        salida['avisos'].append(
            f'Sin {", ".join(faltan)} en la configuración, el WACC no se calcula.')
    sin_fcf = all(f.get('fcf') is None
                  for s in salida['series'].values() for f in s)
    if sin_fcf:
        salida['avisos'].append(
            'No hay estado de flujo de efectivo, así que el flujo libre no se '
            'puede calcular. Aparece vacío, no en cero.')
    if conv['base_dias_pago'] != 'costo_de_ventas':
        salida['avisos'].append(
            'Los días de pago se miden contra costos y gastos de operación en '
            'efectivo, no contra el costo de ventas: en este grupo el costo '
            'directo se registra como gasto de operación y el cálculo clásico '
            'daba cientos de días. Se cambia desde la configuración.')
    solo_grupo = sorted({c for c, s in salida['series'].items()
                         if s and s[-1].get('sin_base_dias') == 'sin_ventas_a_terceros'})
    if solo_grupo:
        salida['avisos'].append(
            f'Los días de cobranza y el ciclo de efectivo salen vacíos en '
            f'{", ".join(solo_grupo)}: al descontar la facturación entre '
            f'empresas del grupo no les quedan ventas a terceros contra las '
            f'cuales medirlos. No es un dato faltante; es que la razón no '
            f'aplica a una empresa que opera hacia adentro del grupo.')
    aviso = aviso_costo_inmaterial(salida['series'])
    if aviso:
        salida['avisos'].append(aviso)
    # Si el capital propio sale más barato que la deuda, los supuestos están
    # al revés. No es un error de cálculo —la fórmula da lo que tiene que dar—
    # pero sí una señal de que alguien capturó algo raro, y sin decirlo el WACC
    # resultante se usa para decidir como si nada.
    sin_wacc = sorted({c for c, serie in salida['series'].items()
                       if serie and serie[-1].get('wacc_no_aplica')
                       == 'patrimonio_negativo'})
    if sin_wacc:
        salida['avisos'].append(
            f'{", ".join(sin_wacc)} tiene patrimonio NEGATIVO, así que no se '
            f'calcula su costo de capital: el WACC es un promedio ponderado '
            f'por la estructura de capital, y con patrimonio negativo el peso '
            f'sale negativo y el resultado deja de ser un promedio. Sin WACC '
            f'tampoco hay spread contra el ROIC ni EVA.')
    raros = []
    for clave, serie in salida['series'].items():
        if not serie:
            continue
        f = serie[-1]
        sup = f.get('_supuestos') or {}
        t_us, ke = f.get('tasa_usada_nopat'), f.get('ke')
        if None in (sup.get('kd'), t_us, ke):
            continue
        if sup['kd'] * (1 - t_us) > ke:
            raros.append(clave)
    if raros:
        salida['avisos'].append(
            f'En {", ".join(raros)} el capital propio sale MÁS BARATO que la '
            f'deuda después de impuestos. Aritméticamente es correcto, pero al '
            f'revés de lo normal: revisa la tasa libre de riesgo y la prima de '
            f'riesgo de mercado capturadas.')
    incompletos = sorted({f['periodo'] for s in salida['series'].values()
                          for f in s if f.get('mes_incompleto')})
    if incompletos:
        salida['avisos'].append(
            f'Periodo(s) a medio cerrar: {", ".join(incompletos)}. Les falta el '
            f'asiento de depreciación del mes, así que su EBITDA sale alto.')

    # ---------------------------------------------------------------------
    # La BASE del cálculo, aparte de los indicadores ya calculados
    # ---------------------------------------------------------------------
    # Son las filas tal como salen del ERP, ANTES de aplicarles supuestos. Con
    # esto —y sin necesidad de los 180 MB de extracción— se puede recalcular
    # todo lo que depende del costo de capital: Ke, WACC, NOPAT, ROIC, el
    # spread y el EVA.
    #
    # Existe para que el servidor pueda rehacer los indicadores cuando alguien
    # cambia una beta, en vez de tener que correr el pipeline entero. Sin este
    # archivo, cambiar un supuesto obliga a una reextracción de cinco minutos
    # para ver el efecto — y en la práctica eso significa que nadie lo prueba.
    #
    # Se publica aparte de kpis.json a propósito: kpis.json es el RESULTADO y
    # lo consume la pantalla; esto es la ENTRADA y lo consume el servidor.
    ruta_base = os.path.join(AQUI, 'base_financiera.json')
    with open(ruta_base, 'w', encoding='utf-8') as f:
        json.dump({'series': crudas, 'empresas': empresas,
                   'clave_grupo': CLAVE_GRUPO, 'interco': interco,
                   'metas': salida['metas'], 'convenciones': convenciones_pub,
                   'norma': cliente.normas},
                  f, ensure_ascii=False, separators=(',', ':'))
    print(f'base_financiera.json: {os.path.getsize(ruta_base) / 1024:.0f} KB '
          f'(lo que el servidor necesita para recalcular sin el ERP)')

    ruta = os.path.join(AQUI, 'kpis.json')
    with open(ruta, 'w', encoding='utf-8') as f:
        json.dump(salida, f, ensure_ascii=False, separators=(',', ':'))
    print(f'\nkpis.json: {os.path.getsize(ruta) / 1024:.0f} KB · '
          f'{len(salida["series"])} series · {len(salida["periodos"])} periodos')
    for a in salida['avisos']:
        print(f'  aviso: {a}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
