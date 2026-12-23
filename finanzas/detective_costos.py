"""
===============================================================================
 DETECTIVE DE COSTOS — qué es costo directo, gasto, D&A o financiero
===============================================================================
EL PROBLEMA
-----------
Un margen bruto necesita saber qué parte de lo que gasta una empresa es costo
de dar el servicio y qué parte es gasto de operación. El catálogo contable
debería decirlo —para eso existe el rubro "Costo de Ventas"— pero muchos
clientes no lo usan así. En Networks el costo directo (diésel, casetas,
maniobras, refacciones, fletes entre empresas) se registra como GASTO, y el
costo de ventas queda casi vacío. Con la clase contable tal cual, el margen
bruto sale cerca de 100 % y no informa nada.

La información no falta: está en el nombre y en el árbol de cada cuenta. Este
módulo la deduce.

QUÉ HACE
--------
Asigna a cada cuenta de resultados una CATEGORÍA de rentabilidad:

    ingreso · costo_directo · gasto_operacion · dya · financiero · otros
    · impuestos · sin_clasificar

y con ella produce la forma canónica `costos_clasificados` (ver CONTRATO, más
abajo), de la que salen margen bruto, EBITDA y margen neto por empresa y para
el Grupo sin intercompañía.

CRITERIOS DE TRABAJO (no se negocian)
-------------------------------------
 1. **TRAZABLE.** Cada fila dice qué regla la decidió, con qué confianza, por
    qué, y con qué versión del juego de reglas (`version_reglas`). Cualquier
    cifra se puede seguir hasta sus cuentas y de ahí hasta la regla.

 2. **NUNCA EN SILENCIO.** Una cuenta que ninguna regla reconoce sale como
    `sin_clasificar`, visible, y NO se mete por defecto en gasto: un default
    silencioso es una adivinanza con cara de dato.

 3. **LO INFERIDO SE SEPARA DE LO DECLARADO.** Cada fila trae `origen`:
    'detective' (lo dedujimos) o 'erp_declarado' (lo dijo el ERP del cliente).
    Una regla que el cliente revisó y aceptó tiene confianza 'confirmada'.

 4. **RECLASIFICAR NO CAMBIA LA UTILIDAD.** El detective solo cambia en qué
    renglón se presenta cada peso, nunca cuántos pesos hay. La suma de todas
    las categorías es la utilidad neta del Estado de Resultados, al peso.
    `verificar_utilidad()` lo comprueba y la hoja no se escribe si falla.

 5. **NO SE COMPENSAN PARTIDAS.** Ingresos y gastos financieros se presentan
    por separado además de su neto; la intercompañía que no empareja se
    muestra en bruto, separada por causa, y nunca se "ajusta" para cuadrar.

 6. **CONSISTENCIA ENTRE PERIODOS.** Las mismas reglas se aplican a todos los
    meses. Si una regla cambia, cambia `version_reglas` y se nota.

 7. **SUPUESTOS Y LIMITACIONES A LA VISTA.** Lo que es supuesto lleva
    confianza 'media' y dice SUPUESTO en su explicación; las limitaciones
    conocidas viven en `LIMITACIONES` y salen en la hoja de revisión.

REGLAS DEL CLIENTE Y DE FÁBRICA
-------------------------------
Las reglas de fábrica (`REGLAS_FABRICA`) son genéricas y bilingües: costo de
ventas, financieros, depreciación, ISR, nómina, administración. Las del
cliente (`PoliticaFinanciera.reglas_costos`, JSON en su configuración)
describen SU catálogo y sus decisiones. Si alguna regla del cliente coincide,
gana la del cliente; si no, se busca en las de fábrica.

A las del cliente se suman, generadas, las de sus CONTRAPARTES DE
FINANCIAMIENTO (`PoliticaFinanciera.contrapartes_financiamiento`): una cuenta
de resultados que lleva el nombre de quien le presta a la empresa (comisiones,
intereses) es financiera, aunque cuelgue de un rubro de gastos.

CÓMO SE ELIGE LA REGLA (especificidad)
--------------------------------------
Dentro de cada grupo (cliente, luego fábrica) gana la regla MÁS ESPECÍFICA que
coincida: una regla que nombra la cuenta exacta gana sobre una que reconoce su
nombre, y esa gana sobre una que solo reconoce el rubro del que cuelga. En
empate, la que aparece primero en la lista. Puntos:

    cuentas (código exacto) 1000 · nombre (de la propia cuenta) 100
    · es_dya / es_impuesto_utilidad 50 · rama (cualquier eslabón) 10
    · clase 5 · empresas 1

FORMA DE UNA REGLA (JSON)
-------------------------
    {
      "id": "operacion-directo",
      "cuando": {                      # todo lo presente debe cumplirse
        "empresas": ["NTS"],           # iniciales; ausente = todas
        "clase":    ["GASTO"],         # clase contable del clasificador
        "cuentas":  ["60010"],         # códigos exactos
        "nombre":   ["diesel"],        # términos en el nombre de la cuenta
        "rama":     ["gastos de operacion"],  # en la cuenta o un antepasado
        "excepto_nombre": ["celular"], # si el nombre trae esto, no aplica
        "es_dya": true,                # el criterio contable la considera D&A
        "es_impuesto_utilidad": true   # ISR según el clasificador
      },
      "categoria": "costo_directo",
      "subcategoria": "combustible",   # libre, opcional
      "intercompania": true,           # opcional: marca la cuenta como IC
      "confianza": "alta",             # confirmada | alta | media | baja
      "porque": "texto para que el cliente lo lea"
    }

Los términos se comparan normalizados (minúsculas, sin acentos) y como
palabra que empieza ahí: "flete" coincide con "fletes", "nomina" con "nómina".

INTERCOMPAÑÍA
-------------
  · INGRESO IC → de las FACTURAS de venta, con el mismo criterio que
    `consolidacion._interco_resultados` (subtotal, documentos normales, RFC o
    CardCode del registro del cliente). El mayor no dice a quién se le vendió.
  · COSTO IC → del MAYOR, de las cuentas que una regla marca como
    intercompañía. Ahí sí está la categoría.

Al consolidar se elimina el ingreso IC de los ingresos y el costo IC de su
categoría. Lo que no empareja se muestra aparte, en bruto y separado por causa
cuando hay facturas de compra para separarla:
  · `ic_fuera_de_cuentas`: el comprador tiene la factura IC pero la registró
    fuera de sus cuentas IC (en otro gasto, o capitalizada). Es estructural:
    no se cierra sola con el tiempo.
  · `ic_desfase_facturas`: lo que una empresa facturó a otra y la otra todavía
    no registró como compra. Es el candidato natural a desfase de cierre.
Con esos renglones la utilidad del Grupo es exactamente la suma de las
utilidades de las empresas. `antiguedad_ic()` y `evolucion_ic()` dicen de qué
mes viene cada diferencia y si se va cerrando entre un corte y el siguiente.

EL ENCHUFE (ERP completo)
-------------------------
Un cliente cuyo ERP ya trae costo de ventas real o centros de costo no
necesita al detective. Su conector declara la capacidad `costos_clasificados`
(ver `registro_conectores.Capacidades`) y entrega filas con esta misma forma y
`origen = 'erp_declarado'`. `validar_filas()` es el contrato para ambos lados.
En v1 el enchufe solo está DEFINIDO; ningún conector lo implementa todavía.

USO
---
    python detective_costos.py --probar                 pruebas con datos sintéticos
    python detective_costos.py --hoja salida.xlsx --reglas-semilla
         [--datos RUTA] [--desde 2025-09] [--hasta 2026-08] [--corte 2026-10]

La hoja trae cifras reales: se escribe FUERA del repositorio (o en
`reportes/`, que git ignora). Nunca en una carpeta versionada.
===============================================================================
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

AQUI = os.path.dirname(os.path.abspath(__file__))
for _p in (AQUI, os.path.join(AQUI, 'erp'), os.path.join(AQUI, 'configuracion')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from erp.clasificador_cuentas import normalizar, es_impuesto_a_la_utilidad  # noqa: E402

CATEGORIAS = ('ingreso', 'costo_directo', 'gasto_operacion', 'no_recurrente', 'dya',
              'financiero', 'otros', 'impuestos', 'sin_clasificar')
# De mayor a menor certeza. 'confirmada' = el cliente revisó y aceptó la regla.
CONFIANZAS = ('confirmada', 'alta', 'media', 'baja')
ORIGENES = ('detective', 'erp_declarado')
CLASES_RESULTADO = ('INGRESO', 'COSTO', 'GASTO', 'FINANCIERO', 'OTRO')

# Meses que un periodo se considera "en cierre" después del corte de datos.
# El mes del corte está abierto (incompleto); los siguientes N todavía reciben
# registros tardíos. Es un parámetro explícito, no una constante escondida.
MESES_EN_CIERRE = 2

_CLAVES_CUANDO = {'empresas', 'clase', 'cuentas', 'nombre', 'rama',
                  'excepto_nombre', 'es_dya', 'es_impuesto_utilidad'}
_CLAVES_REGLA = {'id', 'cuando', 'categoria', 'subcategoria', 'intercompania',
                 'confianza', 'porque'}
_CLAVES_FINANCIADOR = {'id', 'nombre', 'rfc', 'porque'}

# Limitaciones conocidas de la v1. Salen tal cual en la hoja de revisión:
# revelarlas es parte del resultado, no una nota al pie.
LIMITACIONES = [
    'El costo directo se deduce del nombre y el rubro de cada cuenta contable; '
    'no hay centros de costo ni costo por cliente, servicio o embarque.',
    'Los supuestos (confianza media) cambian el margen bruto, nunca la utilidad: '
    'mueven pesos entre costo directo y gasto de operación.',
    'Desde dic-2026 la PTU se presenta como gasto de personal, arriba del '
    'EBITDA (antes iba junto con el impuesto a la utilidad). Todo el histórico '
    'se recalcula con el mismo criterio.',
    'La venta de activo fijo o de inmuebles, con el costo de lo vendido, sale de '
    'los ingresos y de la utilidad bruta y va a su propio renglón, «otros '
    'ingresos no recurrentes». Se publican dos EBITDA: el EBITDA, que lo '
    'incluye, y el EBITDA recurrente, que no. Los gastos no deducibles son '
    'gasto de operación y se revelan aparte.',
    'El margen bruto se presenta por función: incluye la depreciación de los '
    'activos con que se presta el servicio (subcategoría "operativa"). El margen '
    'antes de esa depreciación se reporta aparte con su propio nombre; el EBITDA '
    'excluye toda la depreciación y amortización.',
    'La separación entre operativo y administrativo se hace por cuenta. Los '
    'centros de costo del ERP permitirían afinarla (nómina, gastos mixtos); queda '
    'para una etapa posterior.',
    'Cada empresa se lee con su intercompañía adentro (su estado propio). Solo '
    'el Grupo la elimina. Las empresas que venden casi todo al grupo tienen un '
    'margen que refleja el precio interno, no el mercado.',
    'El Grupo elimina todo lo que una empresa le facturó a otra (facturas de '
    'venta, subtotal sin IVA) de los ingresos, y todo lo que la otra le compró '
    '(facturas de compra) del costo y del gasto: del costo del servicio lo que '
    'las cuentas IC tienen ahí y el resto del gasto de operación, incluidas las '
    'compras IC registradas en cuentas sin marcar, que se publican aparte. Lo '
    'vendido menos lo comprado no se reparte: va en su propio renglón, '
    '«diferencia intercompañía por conciliar», debajo de la utilidad de '
    'operación, y el cuadre por pareja y mes del paso 9 lo explica factura por '
    'factura.',
    'Los intereses entre empresas del grupo no se eliminan del renglón '
    'financiero en v1: el neto del Grupo es correcto, pero ingresos y gastos '
    'financieros brutos incluyen ambos lados.',
    'Ingresos y gastos financieros se separan por el signo neto de cada cuenta '
    'en el mes; dentro de una misma cuenta y mes sí quedan netos.',
    'Los meses recientes al corte de datos pueden cambiar (registros tardíos): '
    'su confianza de cierre es menor y se indica en cada mes.',
    'El impuesto a la utilidad puede registrarse solo al cierre del año; los '
    'márgenes netos mensuales se leen mejor en 12 meses.',
]

# ---------------------------------------------------------------------------
# REGLAS DE FÁBRICA
# ---------------------------------------------------------------------------
# Genéricas y bilingües: lo que casi cualquier catálogo dice igual. Lo que es
# propio de un cliente (cómo usa SU rubro de "gastos de operación", qué nómina
# es operativa) NO va aquí: va en su configuración.
#
# Falta a propósito "gastos de operación": en unos catálogos es el costo del
# servicio y en otros el gasto general. Adivinar estaría mal la mitad de las
# veces; sin regla del cliente esas cuentas salen `sin_clasificar` y se ven.
REGLAS_FABRICA: List[Dict] = [
    {'id': 'f-ingreso', 'cuando': {'clase': ['INGRESO']},
     'categoria': 'ingreso', 'confianza': 'alta',
     'porque': 'Cuenta de la clase Ingresos del catálogo.'},
    {'id': 'f-ingreso-activo-fijo',
     'cuando': {'clase': ['INGRESO'],
                'nombre': ['venta de activo fijo', 'venta de activos fijos',
                           'sale of fixed assets', 'gain on sale of assets']},
     'categoria': 'no_recurrente', 'confianza': 'media',
     'porque': 'Vender activo fijo no es ingreso del servicio: partida no '
               'recurrente. Se queda dentro del EBITDA y se revela en su propio '
               'renglón, junto con su costo.'},
    {'id': 'f-costo', 'cuando': {'clase': ['COSTO']},
     'categoria': 'costo_directo', 'confianza': 'alta',
     'porque': 'Cuenta de la clase Costo de Ventas del catálogo.'},
    {'id': 'f-costo-activo-fijo',
     'cuando': {'clase': ['COSTO'],
                'nombre': ['activo fijo', 'activos fijos', 'fixed assets']},
     'categoria': 'no_recurrente', 'confianza': 'media',
     'porque': 'Es el costo del activo fijo vendido, no del servicio: partida no '
               'recurrente, en el mismo renglón que la venta del activo.'},
    {'id': 'f-financiero', 'cuando': {'clase': ['FINANCIERO']},
     'categoria': 'financiero', 'confianza': 'alta',
     'porque': 'Cuenta de la raíz Financieros: intereses, comisiones bancarias, '
               'diferencia cambiaria.'},
    {'id': 'f-otro', 'cuando': {'clase': ['OTRO']},
     'categoria': 'otros', 'confianza': 'media',
     'porque': 'Raíz fuera de las clases estándar (otros ingresos y egresos). Se '
               'presenta debajo de la utilidad de operación, como en el Estado de '
               'Resultados.'},
    {'id': 'f-isr', 'cuando': {'clase': ['GASTO'], 'es_impuesto_utilidad': True},
     'categoria': 'impuestos', 'confianza': 'alta',
     'porque': 'Impuesto a la utilidad según el clasificador del catálogo.'},
    {'id': 'f-ptu',
     'cuando': {'clase': ['GASTO'],
                'nombre': ['ptu', 'participacion de los trabajadores',
                           'employee profit sharing', 'profit sharing']},
     'categoria': 'gasto_operacion', 'subcategoria': 'personal',
     'confianza': 'alta',
     'porque': 'La participación de los trabajadores en las utilidades es una '
               'prestación al personal: costo laboral de operación, no impuesto a '
               'la utilidad.'},
    # Las dos de D&A excluyen los seguros POR NOMBRE, y no solo por la norma:
    # «Amortización - Primas de Seguro» dice amortización, y si la norma del
    # cliente no excluyera los pagos anticipados, f-dya y f-seguros aplicarían
    # a la vez y la cuenta dependería del orden o del puntaje. Así no compiten.
    {'id': 'f-dya', 'cuando': {'clase': ['GASTO'], 'es_dya': True,
                               'excepto_nombre': ['seguro', 'insurance']},
     'categoria': 'dya', 'subcategoria': 'administrativa', 'confianza': 'alta',
     'porque': 'Depreciación o amortización de activos de uso general (oficina, '
               'cómputo, programas, mejoras): fuera del costo del servicio.'},
    {'id': 'f-dya-operativa',
     'cuando': {'clase': ['GASTO'], 'es_dya': True,
                'excepto_nombre': ['seguro', 'insurance'],
                'nombre': ['equipo de transporte', 'maquinaria', 'montacarga',
                           'tractocamion', 'vehiculos', 'transport equipment',
                           'machinery', 'vehicles', 'forklift']},
     'categoria': 'dya', 'subcategoria': 'operativa', 'confianza': 'alta',
     'porque': 'Depreciación de los activos con los que se presta el servicio: '
               'forma parte del costo del servicio (margen bruto por función) y '
               'se suma de vuelta para el EBITDA.'},
    {'id': 'f-seguros',
     'cuando': {'clase': ['GASTO'],
                'nombre': ['seguro', 'seguros', 'primas de seguro', 'insurance']},
     'categoria': 'gasto_operacion', 'confianza': 'alta',
     'porque': 'Seguro pagado por anticipado que se va consumiendo: gasto de '
               'operación, no depreciación ni amortización de un activo.'},
    {'id': 'f-nomina',
     'cuando': {'clase': ['GASTO'],
                'rama': ['nomina', 'sueldos', 'salarios', 'payroll', 'salaries',
                         'wages']},
     'categoria': 'gasto_operacion', 'subcategoria': 'personal',
     'confianza': 'media',
     'porque': 'Nómina. Sin saber si es personal operativo o administrativo se '
               'deja como gasto de operación; el cliente puede decir lo contrario.'},
    {'id': 'f-administracion',
     'cuando': {'clase': ['GASTO'],
                'rama': ['administrativo', 'administrativos', 'administracion',
                         'honorarios', 'viaje', 'viajes', 'gastos de venta',
                         'gastos de ventas', 'mercadotecnia', 'publicidad',
                         'general and administrative', 'administrative',
                         'selling', 'marketing', 'professional fees', 'travel']},
     'categoria': 'gasto_operacion', 'confianza': 'alta',
     'porque': 'Gasto general: administración, honorarios, viajes o ventas.'},
    {'id': 'f-no-deducibles',
     'cuando': {'clase': ['GASTO'],
                'rama': ['no deducible', 'no deducibles', 'non deductible',
                         'non-deductible']},
     'categoria': 'no_recurrente', 'confianza': 'media',
     'porque': 'Gasto no deducible: partida no recurrente. Se queda dentro del '
               'EBITDA y se revela en su propio renglón.'},
]


class ErrorRegla(ValueError):
    """Una regla mal formada. Se levanta al cargar, no a media clasificación."""


# ---------------------------------------------------------------------------
# Validación de reglas
# ---------------------------------------------------------------------------
def validar_regla(r: Dict) -> Dict:
    """La regla normalizada (términos en minúsculas sin acentos), o ErrorRegla."""
    if not isinstance(r, dict):
        raise ErrorRegla(f'Una regla debe ser un objeto, no {type(r).__name__}.')
    rid = str(r.get('id') or '').strip()
    if not rid:
        raise ErrorRegla('Toda regla necesita un "id" para poder citarla.')
    sobran = set(r) - _CLAVES_REGLA
    if sobran:
        raise ErrorRegla(f'Regla {rid}: claves desconocidas {sorted(sobran)}. '
                         f'Una errata aquí haría que la condición se ignore.')
    if r.get('categoria') not in CATEGORIAS or r.get('categoria') == 'sin_clasificar':
        raise ErrorRegla(f'Regla {rid}: categoría inválida {r.get("categoria")!r}. '
                         f'Válidas: {", ".join(CATEGORIAS[:-1])}.')
    if r.get('confianza') not in CONFIANZAS:
        raise ErrorRegla(f'Regla {rid}: confianza inválida {r.get("confianza")!r}.')
    if not str(r.get('porque') or '').strip():
        raise ErrorRegla(f'Regla {rid}: falta "porque". Una clasificación sin '
                         f'explicación es justo lo que este módulo no hace.')
    cuando = r.get('cuando') or {}
    if not isinstance(cuando, dict) or not cuando:
        raise ErrorRegla(f'Regla {rid}: "cuando" vacío aplicaría a todo.')
    sobran = set(cuando) - _CLAVES_CUANDO
    if sobran:
        raise ErrorRegla(f'Regla {rid}: condiciones desconocidas {sorted(sobran)}.')
    limpio = {}
    for k, v in cuando.items():
        if k in ('es_dya', 'es_impuesto_utilidad'):
            if not isinstance(v, bool):
                raise ErrorRegla(f'Regla {rid}: {k} debe ser true o false.')
            limpio[k] = v
            continue
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list) or not v:
            raise ErrorRegla(f'Regla {rid}: {k} debe ser una lista no vacía.')
        if k in ('empresas', 'clase'):
            limpio[k] = [str(x).strip().upper() for x in v]
        elif k == 'cuentas':
            limpio[k] = [str(x).strip() for x in v]
        else:
            limpio[k] = [normalizar(str(x)) for x in v]
    ic = r.get('intercompania')
    if ic is not None and not isinstance(ic, bool):
        raise ErrorRegla(f'Regla {rid}: intercompania debe ser true, false o ausente.')
    return {'id': rid, 'cuando': limpio, 'categoria': r['categoria'],
            'subcategoria': (r.get('subcategoria') or '').strip(),
            'intercompania': ic, 'confianza': r['confianza'],
            'porque': str(r['porque']).strip()}


def validar_reglas(reglas: Iterable[Dict]) -> List[Dict]:
    salida, vistos = [], set()
    for r in reglas or []:
        v = validar_regla(r)
        if v['id'] in vistos:
            raise ErrorRegla(f'El id {v["id"]} está repetido: una cita a esa regla '
                             f'sería ambigua.')
        vistos.add(v['id'])
        salida.append(v)
    return salida


def validar_financiadores(lista: Iterable[Dict]) -> List[Dict]:
    """Contrapartes de financiamiento normalizadas, o ErrorRegla.

    Forma: {"id", "nombre": [términos], "rfc": [opcional], "porque"}.
    """
    salida, vistos = [], set()
    for f in lista or []:
        if not isinstance(f, dict) or not str(f.get('id') or '').strip():
            raise ErrorRegla('Cada contraparte de financiamiento necesita un "id".')
        fid = f['id'].strip()
        sobran = set(f) - _CLAVES_FINANCIADOR
        if sobran:
            raise ErrorRegla(f'Financiador {fid}: claves desconocidas {sorted(sobran)}.')
        nombres = f.get('nombre') or []
        nombres = [nombres] if isinstance(nombres, str) else nombres
        rfcs = f.get('rfc') or []
        rfcs = [rfcs] if isinstance(rfcs, str) else rfcs
        if not nombres and not rfcs:
            raise ErrorRegla(f'Financiador {fid}: necesita "nombre" o "rfc".')
        if not str(f.get('porque') or '').strip():
            raise ErrorRegla(f'Financiador {fid}: falta "porque".')
        if fid in vistos:
            raise ErrorRegla(f'Financiador {fid}: id repetido.')
        vistos.add(fid)
        salida.append({'id': fid, 'nombre': [normalizar(str(x)) for x in nombres],
                       'rfc': [str(x).strip().upper() for x in rfcs],
                       'porque': str(f['porque']).strip()})
    return salida


def reglas_de_financiadores(financiadores: List[Dict]) -> List[Dict]:
    """Una regla por financiador: una cuenta de RESULTADOS con su nombre
    (comisiones, intereses) es financiera, cuelgue de donde cuelgue. Ya
    validadas. Las cuentas de balance con su nombre (la deuda misma) no
    entran: el detective solo clasifica resultados."""
    reglas = []
    for f in financiadores:
        if not f['nombre']:
            continue
        reglas.append(validar_regla({
            'id': f'fin-{f["id"]}',
            'cuando': {'clase': ['GASTO', 'COSTO', 'FINANCIERO', 'OTRO'],
                       'nombre': f['nombre']},
            'categoria': 'financiero', 'confianza': 'alta',
            'porque': f'Cuenta con el nombre de una contraparte de financiamiento '
                      f'({f["id"]}): {f["porque"]}'}))
    return reglas


def version_reglas(reglas_cliente: List[Dict]) -> str:
    """Huella corta del juego COMPLETO de reglas (cliente + fábrica). Va en
    cada fila: dos cifras calculadas con huellas distintas no se comparan sin
    saberlo."""
    crudo = json.dumps({'cliente': reglas_cliente, 'fabrica': REGLAS_FABRICA_VALIDADAS},
                       sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(crudo.encode('utf-8')).hexdigest()[:12]


# ---------------------------------------------------------------------------
# Coincidencia
# ---------------------------------------------------------------------------
def _hay(terminos: List[str], textos: List[str]) -> Optional[str]:
    """El primer término que aparece como palabra (al inicio) en algún texto."""
    for t in terminos:
        patron = r'\b' + re.escape(t)
        for x in textos:
            if re.search(patron, x):
                return t
    return None


def _cadena(codigo: str, cuentas: Dict[str, Dict]) -> List[Dict]:
    """La cuenta y sus antepasados, de hoja a raíz. Protegido contra ciclos."""
    visto, salida = set(), []
    actual = cuentas.get(codigo)
    while actual and actual['codigo'] not in visto:
        visto.add(actual['codigo'])
        salida.append(actual)
        padre = (actual.get('cuenta_padre') or '').strip()
        actual = cuentas.get(padre) if padre else None
    return salida


def _puntaje(regla: Dict, ctx: Dict) -> Optional[int]:
    """Puntos de especificidad si la regla aplica a la cuenta; None si no."""
    c, p = regla['cuando'], 0
    if 'empresas' in c:
        if ctx['empresa'] not in c['empresas']:
            return None
        p += 1
    if 'clase' in c:
        if ctx['clase'] not in c['clase']:
            return None
        p += 5
    if 'cuentas' in c:
        if ctx['codigo'] not in c['cuentas']:
            return None
        p += 1000
    if 'excepto_nombre' in c and _hay(c['excepto_nombre'], [ctx['nombre']]):
        return None
    if 'nombre' in c:
        if not _hay(c['nombre'], [ctx['nombre']]):
            return None
        p += 100
    if 'rama' in c:
        if not _hay(c['rama'], ctx['rama']):
            return None
        p += 10
    for k in ('es_dya', 'es_impuesto_utilidad'):
        if k in c:
            if ctx[k]() != c[k]:
                return None
            p += 50
    return p


def _mejor(reglas: List[Dict], ctx: Dict) -> Tuple[Optional[Dict], int]:
    mejor, mp, n = None, -1, 0
    for r in reglas:
        p = _puntaje(r, ctx)
        if p is None:
            continue
        n += 1
        if p > mp:          # estricto: en empate gana la primera de la lista
            mejor, mp = r, p
    return mejor, n


def _es_dya_perezoso(codigo, cuentas, clave_norma):
    cache = {}

    def f():
        if 'v' not in cache:
            from mapeo_kpis import es_depreciacion_gasto
            cache['v'] = es_depreciacion_gasto(codigo, cuentas, clave_norma)
        return cache['v']
    return f


def clasificar_cuenta(codigo: str, cuentas: Dict[str, Dict], empresa: str,
                      reglas_cliente: List[Dict], reglas_fabrica: List[Dict] = None,
                      clave_norma: str = None) -> Dict:
    """Categoría, confianza y evidencia de UNA cuenta de resultados.

    `reglas_*` ya validadas. Devuelve también cuántas reglas coincidieron,
    para que la hoja de revisión muestre dónde hubo competencia.
    """
    fabrica = REGLAS_FABRICA_VALIDADAS if reglas_fabrica is None else reglas_fabrica
    cad = _cadena(codigo, cuentas)
    cta = cad[0] if cad else {'codigo': codigo, 'nombre': '', 'clase': None}
    nombres = [normalizar(x.get('nombre', '')) for x in cad]
    ctx = {
        'empresa': (empresa or '').upper(), 'codigo': codigo,
        'clase': cta.get('clase'), 'nombre': nombres[0] if nombres else '',
        'rama': nombres,
        'es_dya': _es_dya_perezoso(codigo, cuentas, clave_norma),
        'es_impuesto_utilidad': lambda: es_impuesto_a_la_utilidad(codigo, cuentas),
    }
    ruta = ' › '.join(x.get('nombre', '') for x in reversed(cad))
    for grupo, reglas in (('cliente', reglas_cliente or []), ('fábrica', fabrica)):
        r, n = _mejor(reglas, ctx)
        if r:
            return {'categoria': r['categoria'], 'subcategoria': r['subcategoria'],
                    'confianza': r['confianza'], 'regla': r['id'],
                    'grupo_regla': grupo,
                    'es_intercompania': bool(r['intercompania']),
                    'evidencia': f'{r["porque"]} [regla {grupo} {r["id"]}; '
                                 f'cuenta: {ruta}]',
                    'coincidencias': n}
    return {'categoria': 'sin_clasificar', 'subcategoria': '', 'confianza': 'baja',
            'regla': '', 'grupo_regla': '', 'es_intercompania': False,
            'evidencia': f'Ninguna regla reconoce esta cuenta [cuenta: {ruta}]. '
                         f'Hace falta una regla del cliente.',
            'coincidencias': 0}


def clasificar_catalogo_resultados(cuentas: Dict[str, Dict], empresa: str,
                                   reglas_cliente: List[Dict],
                                   clave_norma: str = None) -> Dict[str, Dict]:
    """{código: clasificación} de todas las cuentas de resultados que no son
    acumulativas (las acumulativas duplicarían a sus hijas)."""
    salida = {}
    for codigo, cta in cuentas.items():
        if cta.get('es_acumulativa') or cta.get('clase') not in CLASES_RESULTADO:
            continue
        salida[codigo] = clasificar_cuenta(codigo, cuentas, empresa, reglas_cliente,
                                           clave_norma=clave_norma)
    return salida


# ---------------------------------------------------------------------------
# CONTRATO: costos_clasificados
# ---------------------------------------------------------------------------
# Una fila por empresa × periodo × cuenta (o concepto, si el ERP declara en
# otra granularidad). Cubre TODO el resultado —ingresos incluidos— para que la
# suma reconcilie con la utilidad neta.
#
#   empresa            iniciales de la empresa en la configuración del cliente
#   periodo            'AAAA-MM'
#   cuenta, nombre     código y nombre de la cuenta o concepto
#   categoria          una de CATEGORIAS
#   subcategoria       libre ('' si no hay)
#   efecto_resultado   pesos (moneda base) con el signo de su efecto en la
#                      utilidad: ingreso +, costo −. Así utilidad = Σ.
#   es_intercompania   bool
#   contraparte        iniciales de la otra empresa del grupo, o None si no se
#                      sabe (el mayor de Networks no lo dice)
#   origen             'detective' | 'erp_declarado'
#   regla              id de la regla ('' si el ERP la declaró o sin clasificar)
#   confianza          una de CONFIANZAS
#   evidencia          texto: de dónde sale y por qué
#   version_reglas     huella del juego de reglas ('' si la declaró el ERP)
CAMPOS_CONTRATO = ('empresa', 'periodo', 'cuenta', 'nombre', 'categoria',
                   'subcategoria', 'efecto_resultado', 'es_intercompania',
                   'contraparte', 'origen', 'regla', 'confianza', 'evidencia',
                   'version_reglas')
_PERIODO = re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')


def validar_filas(filas: List[Dict]) -> List[str]:
    """Problemas del contrato (lista vacía = bien). Vale igual para lo que
    produce el detective y para lo que entregue un ERP por el enchufe."""
    problemas = []
    for i, f in enumerate(filas):
        faltan = [c for c in CAMPOS_CONTRATO if c not in f]
        if faltan:
            problemas.append(f'fila {i}: faltan {faltan}')
            continue
        if f['categoria'] not in CATEGORIAS:
            problemas.append(f'fila {i}: categoría {f["categoria"]!r}')
        if f['confianza'] not in CONFIANZAS:
            problemas.append(f'fila {i}: confianza {f["confianza"]!r}')
        if f['origen'] not in ORIGENES:
            problemas.append(f'fila {i}: origen {f["origen"]!r}')
        if not _PERIODO.match(str(f['periodo'])):
            problemas.append(f'fila {i}: periodo {f["periodo"]!r} no es AAAA-MM')
        if not isinstance(f['efecto_resultado'], (int, float)):
            problemas.append(f'fila {i}: efecto_resultado no numérico')
        if not str(f['evidencia']).strip():
            problemas.append(f'fila {i}: sin evidencia')
        if f['origen'] == 'detective':
            if f['categoria'] != 'sin_clasificar' and not f['regla']:
                problemas.append(f'fila {i}: el detective clasificó sin citar regla')
            if not f['version_reglas']:
                problemas.append(f'fila {i}: el detective no dijo con qué reglas')
    return problemas


def costos_clasificados(empresa: str, cuentas: Dict[str, Dict], saldos: List[Dict],
                        reglas_cliente: List[Dict], desde: str = None,
                        hasta: str = None, clave_norma: str = None) -> List[Dict]:
    """Filas del contrato para una empresa, a partir de catálogo y saldos.

    `cuentas` ya clasificadas por `clasificar_catalogo` (con `clase`).
    `reglas_cliente` ya validadas (incluye las de financiadores, si hay). Se
    omiten el renglón de apertura (no es un mes) y las cuentas acumulativas,
    igual que el Estado de Resultados.
    """
    clasif = clasificar_catalogo_resultados(cuentas, empresa, reglas_cliente,
                                            clave_norma)
    version = version_reglas(reglas_cliente)
    acum = defaultdict(float)
    for s in saldos:
        if s.get('es_apertura') or s['codigo'] not in clasif:
            continue
        periodo = f'{s["anio"]:04d}-{s["mes"]:02d}'
        if (desde and periodo < desde) or (hasta and periodo > hasta):
            continue
        acum[(periodo, s['codigo'])] += s['haber'] - s['debe']
    filas = []
    for (periodo, codigo), v in sorted(acum.items()):
        c = clasif[codigo]
        filas.append({
            'empresa': empresa, 'periodo': periodo, 'cuenta': codigo,
            'nombre': cuentas[codigo].get('nombre', ''),
            'categoria': c['categoria'], 'subcategoria': c['subcategoria'],
            'efecto_resultado': round(v, 2),
            'es_intercompania': c['es_intercompania'], 'contraparte': None,
            'origen': 'detective', 'regla': c['regla'],
            'confianza': c['confianza'], 'evidencia': c['evidencia'],
            'version_reglas': version,
        })
    return filas


# ---------------------------------------------------------------------------
# Estado de cierre de cada mes
# ---------------------------------------------------------------------------
def _meses_entre(periodo: str, corte: str) -> int:
    return (int(corte[:4]) - int(periodo[:4])) * 12 + int(corte[5:]) - int(periodo[5:])


def estado_cierre(periodo: str, corte: Optional[str],
                  meses_en_cierre: int = MESES_EN_CIERRE) -> Tuple[str, str]:
    """(estado, confianza) de un mes según su distancia al corte de datos.

    'abierto' (el mes del corte: incompleto) → confianza baja;
    'en cierre' (los `meses_en_cierre` anteriores) → media; 'cerrado' → alta.
    Sin corte conocido no se presume nada: ('sin corte', 'media').
    """
    if not corte:
        return 'sin corte', 'media'
    m = _meses_entre(periodo, corte)
    if m <= 0:
        return 'abierto', 'baja'
    if m <= meses_en_cierre:
        return 'en cierre', 'media'
    return 'cerrado', 'alta'


# ---------------------------------------------------------------------------
# Resúmenes: margen bruto, EBITDA, neto
# ---------------------------------------------------------------------------
_COSTOS = ('costo_directo', 'gasto_operacion', 'no_recurrente', 'dya', 'financiero',
           'otros', 'sin_clasificar', 'impuestos')
# Clave auxiliar: la parte de 'dya' cuya subcategoría es 'operativa'. Es un
# SUBCONJUNTO de dya, no una categoría más (no se suma dos veces).
DYA_OPERATIVA = 'dya_operativa'


def _por_categoria(filas: List[Dict]) -> Dict[str, float]:
    cat = defaultdict(float)
    for f in filas:
        cat[f['categoria']] += f['efecto_resultado']
        if f['categoria'] == 'dya' and f['subcategoria'] == 'operativa':
            cat[DYA_OPERATIVA] += f['efecto_resultado']
    return cat


def _renglones(por_cat: Dict[str, float]) -> Dict[str, float]:
    """De efectos por categoría (ingreso +, costo −) al estado presentado
    (todo en positivo, cada total restando lo de arriba)."""
    g = {c: -por_cat.get(c, 0.0) for c in _COSTOS}
    ing = por_cat.get('ingreso', 0.0)
    dya_op = -por_cat.get(DYA_OPERATIVA, 0.0)
    # Margen bruto POR FUNCIÓN: el costo del servicio incluye la depreciación
    # de los activos con que se presta. El margen antes de esa depreciación se
    # reporta aparte, con su nombre, para no confundir uno con otro.
    antes_dya = ing - g['costo_directo']
    mb = antes_dya - dya_op
    # Lo SIN CLASIFICAR resta dentro de la operación: solo una cuenta de gasto
    # puede quedar sin regla, y sacarla de la operación inflaría el EBITDA con
    # justo lo que no sabemos qué es. Se ve en su propio renglón.
    # Las partidas NO RECURRENTES también se quedan dentro: sacarlas para
    # mejorar la cifra es justo lo que no se hace. Se revelan en su renglón.
    ebitda = antes_dya - g['gasto_operacion'] - g['sin_clasificar'] - g['no_recurrente']
    uo = ebitda - g['dya']
    neta = uo - g['financiero'] - g['otros'] - g['impuestos']
    r = {'ingresos': ing, **g, 'dya_operativa': dya_op, 'margen_antes_dya': antes_dya,
         'margen_bruto': mb, 'ebitda': ebitda,
         'utilidad_operacion': uo, 'utilidad_neta': neta}
    for k, base in (('margen_bruto_pct', mb), ('ebitda_pct', ebitda),
                    ('margen_neto_pct', neta)):
        r[k] = (base / ing) if ing > 0 else None
    return r


def _financiero_bruto(filas: List[Dict]) -> Dict[str, float]:
    """Ingresos y gastos financieros SIN compensar: por el signo de cada
    cuenta en el mes."""
    ing = sum(f['efecto_resultado'] for f in filas
              if f['categoria'] == 'financiero' and f['efecto_resultado'] > 0)
    gas = -sum(f['efecto_resultado'] for f in filas
               if f['categoria'] == 'financiero' and f['efecto_resultado'] < 0)
    return {'ingresos_financieros': ing, 'gastos_financieros': gas}


def _calidad(filas: List[Dict]) -> Dict[str, Optional[float]]:
    """Cobertura y confianza, sobre el monto de costos y gastos (no ingresos)."""
    tot = alta = sin = 0.0
    for f in filas:
        if f['categoria'] == 'ingreso':
            continue
        m = abs(f['efecto_resultado'])
        tot += m
        if f['categoria'] == 'sin_clasificar':
            sin += m
        elif f['confianza'] in ('confirmada', 'alta'):
            alta += m
    return {'cobertura': (1 - sin / tot) if tot else None,
            'confianza_alta': (alta / tot) if tot else None}


def resumen_empresa(filas: List[Dict], corte: str = None) -> Dict[str, Dict]:
    """{periodo: renglones + calidad + cierre} de UNA empresa, con su
    intercompañía adentro: es su estado propio."""
    por_p = defaultdict(list)
    for f in filas:
        por_p[f['periodo']].append(f)
    salida = {}
    for p, fs in sorted(por_p.items()):
        cat = _por_categoria(fs)
        est, conf = estado_cierre(p, corte)
        salida[p] = {**_renglones(cat), **_financiero_bruto(fs), **_calidad(fs),
                     'estado_cierre': est, 'confianza_cierre': conf,
                     'suma_filas': round(sum(f['efecto_resultado'] for f in fs), 2)}
    return salida


def intercompania_por_facturas(facturas: Dict[str, List[Dict]],
                               mapa_interco: Dict[str, str]) -> Dict[str, Dict[str, float]]:
    """{periodo: {empresa que emite o recibe: subtotal IC}}.

    Mismo criterio que `consolidacion._interco_resultados`: documentos
    'normal', subtotal (sin IVA), contraparte por RFC o por
    '<iniciales>:<CardCode>' en el registro del cliente. Sirve igual para
    facturas de venta (quién vendió) que de compra (quién compró).
    """
    tot = defaultdict(lambda: defaultdict(float))
    for ini, docs in facturas.items():
        for d in docs:
            if d.get('clase_documento') != 'normal':
                continue
            rfc = (d.get('rfc') or '').strip().upper()
            cc = (d.get('contraparte_id') or '').strip().upper()
            if mapa_interco.get(rfc) or mapa_interco.get(f'{ini}:{cc}'):
                tot[f'{d["anio"]:04d}-{d["mes"]:02d}'][ini] += d.get('subtotal') or 0.0
    return {p: {e: round(v, 2) for e, v in d.items()} for p, d in tot.items()}


def ingresos_intercompania(facturas_venta: Dict[str, List[Dict]],
                           mapa_interco: Dict[str, str]) -> Dict[str, float]:
    """{periodo: total facturado a empresas del grupo}, todas las empresas."""
    return {p: round(sum(d.values()), 2)
            for p, d in intercompania_por_facturas(facturas_venta, mapa_interco).items()}


def resumen_grupo(filas: List[Dict], ic_ingresos: Dict[str, float],
                  ic_compras: Dict[str, Dict[str, float]] = None,
                  corte: str = None) -> Dict[str, Dict]:
    """{periodo: renglones} del Grupo sin intercompañía.

    MISMA CONSOLIDACIÓN QUE EL TABLERO (consolidacion.consolidar): sale TODO
    lo que las empresas se facturaron (ventas IC) de los ingresos y TODO lo que
    registraron como compra IC del costo; lo vendido menos lo comprado va en su
    propio renglón, `diferencia_ic`, debajo de la operación. La utilidad del
    Grupo sigue siendo exactamente la suma de las de las empresas.
    Lo único que este módulo agrega es EN QUÉ RENGLÓN del costo se elimina:
      · primero el costo intercompañía que las cuentas IC tienen como costo
        directo (sin pasar de lo comprado);
      · el resto de lo comprado, del gasto de operación.
    Es lo mismo que hace exportar_kpis._costo_funcion_grupo, para que la hoja y
    el tablero no puedan dar dos cifras distintas.

    Lo que NO empareja no se reparte en ingresos ni en gastos: va a su renglón
    y se informa además por causa:
      · ic_desfase_facturas = ventas IC − compras IC facturadas (= el renglón;
        lo explica el cuadre por pareja, cuadre_intercompania);
      · ic_fuera_de_cuentas = compras IC facturadas − costo IC en cuentas
        marcadas IC (el comprador lo registró en otra cuenta: estructural);
      · ic_sin_conciliar = la suma de ambas = ventas IC − costo IC en cuentas.
    Sin `ic_compras` (no hay facturas de compra) se usa el costo IC de las
    cuentas como lado comprador.
    """
    por_p = defaultdict(list)
    for f in filas:
        por_p[f['periodo']].append(f)
    salida = {}
    for p in sorted(set(por_p) | set(ic_ingresos)):
        fs = por_p.get(p, [])
        cat, ic_cat = _por_categoria(fs), defaultdict(float)
        ic_por_empresa = defaultdict(float)
        for f in fs:
            # Solo el lado del costo sale del mayor: el ingreso IC sale de las
            # facturas, y contarlo también aquí lo eliminaría dos veces.
            if f['es_intercompania'] and f['categoria'] != 'ingreso':
                ic_cat[f['categoria']] -= f['efecto_resultado']
                ic_por_empresa[f['empresa']] -= f['efecto_resultado']
        ic_ing = ic_ingresos.get(p, 0.0)
        ic_cuentas = sum(ic_cat.values())
        compras_p = (ic_compras or {}).get(p, {})
        ic_comp = sum(compras_p.values()) if ic_compras is not None else ic_cuentas
        elim_cd = min(ic_cat.get('costo_directo', 0.0), ic_comp)
        neto = dict(cat)
        neto['ingreso'] = cat.get('ingreso', 0.0) - ic_ing
        neto['costo_directo'] = cat.get('costo_directo', 0.0) + elim_cd
        neto['gasto_operacion'] = cat.get('gasto_operacion', 0.0) + (ic_comp - elim_cd)
        r = _renglones(neto)
        # Lo vendido menos lo comprado: debajo de la operación, en la utilidad.
        dif = ic_ing - ic_comp
        r['diferencia_ic'] = round(dif, 2)
        r['utilidad_neta'] += dif
        r['margen_neto_pct'] = (r['utilidad_neta'] / r['ingresos']
                                if r['ingresos'] > 0 else None)
        emparejada = min(ic_ing, ic_comp)
        r.update(_financiero_bruto(fs))
        r['ic_ingresos'] = round(ic_ing, 2)
        r['ic_compras_facturas'] = round(ic_comp, 2)
        r['ic_costos'] = round(ic_cuentas, 2)
        r['ic_emparejada'] = round(emparejada, 2)
        r['ic_desfase_facturas'] = round(ic_ing - ic_comp, 2)
        r['ic_fuera_de_cuentas'] = round(ic_comp - ic_cuentas, 2)
        r['ic_sin_conciliar'] = round(ic_ing - ic_cuentas, 2)
        if ic_compras is not None:
            compradores = set(compras_p) | set(ic_por_empresa)
            r['ic_fuera_por_empresa'] = {
                e: round(compras_p.get(e, 0.0) - ic_por_empresa.get(e, 0.0), 2)
                for e in sorted(compradores)}
        r.update(_calidad(fs))
        r['estado_cierre'], r['confianza_cierre'] = estado_cierre(p, corte)
        salida[p] = r
    return salida


def antiguedad_ic(grupo: Dict[str, Dict], corte: str) -> List[Dict]:
    """La diferencia intercompañía por MES DE ORIGEN, con su antigüedad y el
    estado de cierre del mes. Una diferencia en un mes 'cerrado' que no
    desaparece no es desfase: es algo que hay que conciliar."""
    filas, acum = [], 0.0
    for p, r in sorted(grupo.items()):
        acum += r['ic_sin_conciliar']
        est, conf = estado_cierre(p, corte)
        filas.append({
            'periodo': p, 'meses_desde_corte': _meses_entre(p, corte) if corte else None,
            'estado_cierre': est, 'confianza_cierre': conf,
            'ic_ingresos': r['ic_ingresos'], 'ic_costos': r['ic_costos'],
            'ic_sin_conciliar': r['ic_sin_conciliar'],
            'pct_de_ic': (r['ic_sin_conciliar'] / r['ic_ingresos']) if r['ic_ingresos'] else None,
            'ic_fuera_de_cuentas': r.get('ic_fuera_de_cuentas'),
            'ic_desfase_facturas': r.get('ic_desfase_facturas'),
            'acumulado': round(acum, 2),
        })
    return filas


def evolucion_ic(historial: Dict, antiguedad: List[Dict], corte: str) -> Tuple[Dict, List[Dict]]:
    """Compara la diferencia de cada mes contra la del corte anterior.

    `historial` = {'cortes': {corte: {periodo: ic_sin_conciliar}}} (el que se
    guardó la vez pasada, o {}). Devuelve (historial actualizado, filas con
    'anterior' y 'tendencia': se cerró | bajó | igual | subió | nuevo).
    Así se ve, corte tras corte, si una diferencia es desfase (se va cerrando)
    o estructural (se queda).
    """
    cortes = dict((historial or {}).get('cortes', {}))
    previos = sorted(c for c in cortes if c < corte)
    anterior = cortes[previos[-1]] if previos else {}
    filas = []
    for a in antiguedad:
        p, v = a['periodo'], a['ic_sin_conciliar']
        if p not in anterior:
            t = 'nuevo'
        else:
            w = anterior[p]
            if abs(v) < 0.5 and abs(w) >= 0.5:
                t = 'se cerró'
            elif abs(v - w) < 0.5:
                t = 'igual'
            else:
                t = 'bajó' if abs(v) < abs(w) else 'subió'
        filas.append({**a, 'anterior': anterior.get(p), 'tendencia': t})
    cortes[corte] = {a['periodo']: a['ic_sin_conciliar'] for a in antiguedad}
    return {'cortes': cortes}, filas


def naturaleza_compras(facturas_compra: Dict[str, List[Dict]],
                       mapa_interco: Dict[str, str],
                       financiadores: List[Dict]) -> Dict[str, Dict]:
    """Cada factura de compra a una de tres naturalezas, por empresa:
    'intercompania' | 'financiamiento' | 'tercero'.

    No alimenta el margen (el costo sale del mayor), pero muestra que lo
    facturado por quienes financian a la empresa NO es costo, y cuáles RFC se
    reconocieron como financiadores (con su evidencia).
    """
    salida = {}
    for ini, docs in facturas_compra.items():
        tot = defaultdict(float)
        vistos = defaultdict(lambda: {'monto': 0.0, 'nombres': set(), 'financiador': ''})
        for d in docs:
            if d.get('clase_documento') != 'normal':
                continue
            rfc = (d.get('rfc') or '').strip().upper()
            cc = (d.get('contraparte_id') or '').strip().upper()
            nom = normalizar(d.get('contraparte') or '')
            if mapa_interco.get(rfc) or mapa_interco.get(f'{ini}:{cc}'):
                tot['intercompania'] += d.get('subtotal') or 0.0
                continue
            fin = next((f for f in financiadores
                        if rfc in f['rfc'] or _hay(f['nombre'], [nom])), None)
            if fin:
                tot['financiamiento'] += d.get('subtotal') or 0.0
                v = vistos[rfc or nom]
                v['monto'] += d.get('subtotal') or 0.0
                v['nombres'].add(d.get('contraparte') or '')
                v['financiador'] = fin['id']
            else:
                tot['tercero'] += d.get('subtotal') or 0.0
        salida[ini] = {
            'totales': {k: round(v, 2) for k, v in tot.items()},
            'financiadores': [{'rfc': k, 'financiador': v['financiador'],
                               'nombres': sorted(v['nombres']),
                               'monto': round(v['monto'], 2)}
                              for k, v in sorted(vistos.items())],
        }
    return salida


def costo_por_funcion(saldos: List[Dict], cuentas: Dict[str, Dict], anio: int,
                      mes: int, clasif: Dict[str, Dict]) -> Dict[str, float]:
    """El costo del servicio POR FUNCIÓN de un mes, para el tablero.

    Solo REPARTE lo que el Estado de Resultados ya tiene en costo + gastos de
    operación: se toman únicamente cuentas que el estado suma ahí (clase COSTO o
    GASTO, sin el impuesto a la utilidad). Así quien llama puede dejar
    `gastos_operacion = costo + gastos − costo_servicio` y la utilidad de
    operación, el EBITDA y todo lo de abajo no se mueven ni un peso.

    Devuelve (todo en positivo = costo):
      costo_servicio      costo directo + D&A operativa  (margen bruto)
      costo_antes_dya     costo directo                  (margen antes de D&A)
      dya_operativa       la D&A que va dentro del costo del servicio
      costo_alta          parte de costo_servicio con confianza alta/confirmada
      costo_ic_directo    parte de costo_servicio que es intercompañía
      costo_ic_cuentas    todo el costo IC del mes en cuentas marcadas IC
      costo_ic_costo      la parte de costo_ic_cuentas en cuentas de clase
                          Costo (el resto está en clase Gasto): así el
                          consolidado contable lo elimina de su renglón
      sin_clasificar      lo que ninguna regla reconoce (dentro de gastos)
      no_recurrentes      partidas no recurrentes dentro de la operación
                          (venta y costo de activo fijo, no deducibles);
                          + = restan. Solo se revelan.
      ingreso_no_recurrente  lo que una cuenta de clase Ingreso marcada no
                          recurrente aportó (venta de activo fijo o de un
                          inmueble); + = ingreso
      costo_no_recurrente    lo de las cuentas de clase Costo marcadas no
                          recurrentes (el costo del activo vendido); + = costo
    Las dos últimas salen de «ingresos» y del costo y van a su propio renglón,
    «Otros ingresos no recurrentes» (ver mapeo_kpis.fila_financiera). Los
    gastos no deducibles NO: son gasto de operación, aunque se revelen.
    """
    out = dict.fromkeys(('costo_servicio', 'costo_antes_dya', 'dya_operativa',
                         'costo_alta', 'costo_ic_directo', 'costo_ic_cuentas',
                         'costo_ic_costo', 'sin_clasificar', 'no_recurrentes',
                         'ingreso_no_recurrente', 'costo_no_recurrente'), 0.0)
    for s in saldos:
        if s['anio'] != anio or s['mes'] != mes or s.get('es_apertura'):
            continue
        c = clasif.get(s['codigo'])
        cta = cuentas.get(s['codigo'])
        if (c and cta and c['categoria'] == 'no_recurrente'
                and cta.get('clase') in ('INGRESO', 'COSTO', 'GASTO')):
            # dentro de la operación, en su propio renglón (+ = resta)
            out['no_recurrentes'] += s['debe'] - s['haber']
            if cta['clase'] == 'INGRESO':
                out['ingreso_no_recurrente'] += s['haber'] - s['debe']
            elif cta['clase'] == 'COSTO':
                out['costo_no_recurrente'] += s['debe'] - s['haber']
        if not c or not cta or cta.get('clase') not in ('COSTO', 'GASTO'):
            continue
        if cta['clase'] == 'GASTO' and es_impuesto_a_la_utilidad(s['codigo'], cuentas):
            continue
        m = s['debe'] - s['haber']
        if c['es_intercompania'] and c['categoria'] != 'ingreso':
            out['costo_ic_cuentas'] += m
            if cta['clase'] == 'COSTO':
                out['costo_ic_costo'] += m
        directo = c['categoria'] == 'costo_directo'
        dya_op = c['categoria'] == 'dya' and c['subcategoria'] == 'operativa'
        if c['categoria'] == 'sin_clasificar':
            out['sin_clasificar'] += m
        if not (directo or dya_op):
            continue
        out['costo_servicio'] += m
        out['costo_antes_dya' if directo else 'dya_operativa'] += m
        if c['confianza'] in ('confirmada', 'alta'):
            out['costo_alta'] += m
        if c['es_intercompania']:
            out['costo_ic_directo'] += m
    return {k: round(v, 2) for k, v in out.items()}


def verificar_utilidad(filas: List[Dict], utilidad_er: Dict[str, float],
                       tolerancia: float = 0.01) -> List[str]:
    """Compara Σ filas contra la utilidad neta del Estado de Resultados por
    periodo. Devuelve los periodos que no cuadran (vacío = bien)."""
    suma = defaultdict(float)
    for f in filas:
        suma[f['periodo']] += f['efecto_resultado']
    fallos = []
    for p in sorted(set(suma) | set(utilidad_er)):
        d = suma.get(p, 0.0) - utilidad_er.get(p, 0.0)
        if abs(d) > tolerancia:
            fallos.append(f'{p}: detective {suma.get(p, 0.0):,.2f} vs ER '
                          f'{utilidad_er.get(p, 0.0):,.2f} (dif {d:,.2f})')
    return fallos


REGLAS_FABRICA_VALIDADAS = validar_reglas(REGLAS_FABRICA)


def reglas_del_cliente(politica) -> List[Dict]:
    """Las reglas del cliente ya validadas, más las de sus contrapartes de
    financiamiento. UNA sola forma de armarlas: la usan los indicadores y la
    consolidación, y si cada quien las armara a su modo el costo
    intercompañía que elimina el consolidado y el que reparte el tablero
    podrían salir de reglas distintas."""
    return (validar_reglas(politica.reglas_costos)
            + reglas_de_financiadores(
                validar_financiadores(politica.contrapartes_financiamiento)))


# ---------------------------------------------------------------------------
# Hoja de revisión (cifras reales: se escribe FUERA del repositorio)
# ---------------------------------------------------------------------------
def filas_hoja(por_empresa: Dict[str, Tuple[Dict, List[Dict]]],
               reglas_cliente: List[Dict]) -> List[Dict]:
    """Una fila por cuenta con movimiento: empresa, cuenta, categoría, por qué,
    confianza, regla y monto del periodo. `por_empresa` = {ini: (cuentas, filas)}."""
    salida = []
    for ini, (cuentas, filas) in por_empresa.items():
        monto = defaultdict(float)
        for f in filas:
            monto[f['cuenta']] += f['efecto_resultado']
        clasif = clasificar_catalogo_resultados(cuentas, ini, reglas_cliente)
        for codigo, v in monto.items():
            c = clasif[codigo]
            desde_raiz = list(reversed(_cadena(codigo, cuentas)))
            salida.append({
                'empresa': ini, 'cuenta': codigo,
                'nombre': cuentas[codigo].get('nombre', ''),
                # el rubro de tercer nivel (p. ej. "Gastos de Operación"),
                # que es el que la gente reconoce del catálogo
                'rubro': desde_raiz[2].get('nombre', '') if len(desde_raiz) > 3 else '',
                'categoria': c['categoria'], 'confianza': c['confianza'],
                'regla': c['regla'], 'grupo_regla': c['grupo_regla'],
                'intercompania': c['es_intercompania'],
                'reglas_que_coinciden': c['coincidencias'],
                'porque': c['evidencia'].split(' [')[0],
                'monto_periodo': round(-v, 2),   # costo +, ingreso −
            })
    salida.sort(key=lambda r: (r['categoria'], r['cuenta'], r['empresa']))
    return salida


_RELLENO = {'confirmada': 'C6EFCE', 'alta': 'E2EFDA', 'media': 'FFF2CC', 'baja': 'F8CBAD'}


def _tabla(wb, titulo, cols, filas, anchos=None, color_por=None, formatos=None):
    from openpyxl.styles import Font, PatternFill, Alignment
    ws = wb.create_sheet(titulo)
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.alignment = Alignment(wrap_text=True, vertical='top')
    for f in filas:
        ws.append([f.get(k) if isinstance(f, dict) else f[i] for i, k in enumerate(cols)])
        if color_por:
            col = _RELLENO.get(f.get(color_por)) if isinstance(f, dict) else None
            if isinstance(f, dict) and f.get('categoria') == 'sin_clasificar':
                col = _RELLENO['baja']
            if col:
                for x in ws[ws.max_row]:
                    x.fill = PatternFill('solid', fgColor=col)
    for i, k in enumerate(cols, 1):
        letra = ws.cell(1, i).column_letter
        ws.column_dimensions[letra].width = (anchos or {}).get(k, 14)
        fmt = (formatos or {}).get(k)
        if fmt:
            for (x,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                x.number_format = fmt
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    return ws


def _escribir_hoja(ruta: str, contenido: Dict) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
    wb = Workbook()
    ws = wb.active
    ws.title = 'Léeme'
    lineas = [
        contenido['titulo'], '',
        'Qué es: cada cuenta de resultados con la categoría que le asigna el '
        'Detective de costos, la regla que la decidió, por qué y con qué confianza.',
        'Qué pedimos: revisar sobre todo las filas en AMARILLO (confianza media). '
        'Son supuestos; si alguno está mal, se corrige la regla y queda "confirmada".',
        'Reclasificar NO cambia la utilidad: solo cambia en qué renglón (costo '
        'directo, gasto, D&A...) se presenta cada peso. Se verificó al peso contra '
        'el Estado de Resultados antes de escribir esta hoja.',
        'Montos en pesos, sin IVA. En "Cuentas": costos y gastos en positivo, '
        'ingresos en negativo.',
        f'Versión de reglas: {contenido["version"]} · Corte de datos: '
        f'{contenido["corte"]} · Meses en cierre: {MESES_EN_CIERRE}',
        '',
        'Pestañas: Supuestos y limitaciones · Resumen · Conciliación con el tablero · '
        'Mensual Grupo · '
        'Intercompañía · Compras por naturaleza · Cuentas · Reglas · Financiadores.',
    ]
    for linea in lineas:
        ws.append([linea])
    ws['A1'].font = Font(bold=True, size=13)
    ws.column_dimensions['A'].width = 130
    for (c,) in ws.iter_rows():
        c.alignment = Alignment(wrap_text=True)

    sup = [{'tipo': 'Supuesto', 'id': r['id'], 'texto': r['porque']}
           for r in contenido['reglas'] if r['confianza'] == 'media']
    sup += [{'tipo': 'Limitación', 'id': f'L{i}', 'texto': t}
            for i, t in enumerate(LIMITACIONES, 1)]
    _tabla(wb, 'Supuestos y limitaciones', ['tipo', 'id', 'texto'], sup,
           anchos={'tipo': 12, 'id': 26, 'texto': 120})

    pct = '0.0%'
    num = '#,##0'
    cols_r = ['entidad', 'ingresos', 'costo_directo', 'margen_antes_dya',
              'dya_operativa', 'margen_bruto', 'margen_bruto_pct',
              'gasto_operacion', 'no_recurrente', 'ebitda', 'ebitda_pct', 'dya',
              'utilidad_operacion',
              'ingresos_financieros', 'gastos_financieros', 'financiero', 'otros',
              'impuestos', 'sin_clasificar', 'ic_sin_conciliar', 'utilidad_neta',
              'margen_neto_pct', 'cobertura', 'confianza_alta']
    fm = {k: (pct if k.endswith('_pct') or k in ('cobertura', 'confianza_alta') else num)
          for k in cols_r[1:]}
    _tabla(wb, 'Resumen', cols_r,
           [{'entidad': e, **r} for e, r in contenido['resumenes'].items()],
           anchos={'entidad': 16}, formatos=fm)

    conc = dict(contenido['conciliacion'])
    if conc:
        conc['GRUPO (sin IC)'] = {k: sum(v[k] for v in contenido['conciliacion'].values())
                                  for k in next(iter(contenido['conciliacion'].values()))}
    cols_c = ['entidad', 'ebitda_tablero', 'ptu_como_gasto', 'no_recurrentes',
              'financiero_desde_gasto', 'residual', 'ebitda_detective', 'diferencia']
    _tabla(wb, 'Conciliación con el tablero', cols_c,
           [{'entidad': e, **r} for e, r in conc.items()],
           anchos={'entidad': 16, 'ptu_como_gasto': 16, 'financiero_desde_gasto': 20},
           formatos={k: num for k in cols_c[1:]})
    ws = wb['Conciliación con el tablero']
    ws.append([])
    for linea in (
        'El EBITDA del tablero es el de los estados financieros tal como se registraron. '
        'El del detective presenta por función: la PTU como costo de personal (el tablero '
        'la pone junto con el impuesto a la utilidad) y las partidas no recurrentes debajo '
        'de la operación. La utilidad neta es la misma en los dos.',
        'Llevar este criterio al tablero cambiaría su EBITDA publicado: es una decisión '
        'pendiente, no un error de cálculo.'):
        ws.append([linea])

    cols_m = ['periodo', 'estado_cierre', 'confianza_cierre'] + cols_r[1:]
    _tabla(wb, 'Mensual Grupo', cols_m,
           [{'periodo': p, **r} for p, r in contenido['grupo_mensual'].items()],
           color_por='confianza_cierre', formatos=fm)

    cols_ic = ['periodo', 'meses_desde_corte', 'estado_cierre', 'ic_ingresos',
               'ic_costos', 'ic_sin_conciliar', 'pct_de_ic', 'ic_fuera_de_cuentas',
               'ic_desfase_facturas', 'acumulado', 'anterior', 'tendencia']
    _tabla(wb, 'Intercompañía', cols_ic, contenido['ic'],
           formatos={**{k: num for k in cols_ic[3:]}, 'pct_de_ic': pct,
                     'meses_desde_corte': '0'})
    ws = wb['Intercompañía']
    ws.append([])
    ws.append(['Compras IC registradas fuera de cuentas IC, por empresa compradora '
               '(todo el periodo):'])
    for e, v in sorted(contenido['ic_fuera_por_empresa'].items()):
        ws.append([e, round(v, 2)])

    filas_c = []
    for e, d in contenido['compras'].items():
        t = d['totales']
        filas_c.append({'empresa': e, 'tercero': t.get('tercero', 0),
                        'intercompania': t.get('intercompania', 0),
                        'financiamiento': t.get('financiamiento', 0)})
    _tabla(wb, 'Compras por naturaleza',
           ['empresa', 'tercero', 'intercompania', 'financiamiento'], filas_c,
           formatos={'tercero': num, 'intercompania': num, 'financiamiento': num})
    ws = wb['Compras por naturaleza']
    ws.append([])
    ws.append(['Lo facturado por financiadores NO es costo: su deuda vive en el '
               'pasivo y sus intereses y comisiones en financiero.'])
    ws.append(['empresa', 'financiador', 'rfc', 'nombres en factura', 'monto'])
    for e, d in contenido['compras'].items():
        for f in d['financiadores']:
            ws.append([e, f['financiador'], f['rfc'], '; '.join(f['nombres']), f['monto']])

    _tabla(wb, 'Cuentas', ['empresa', 'cuenta', 'nombre', 'rubro', 'categoria',
                           'confianza', 'porque', 'regla', 'grupo_regla',
                           'intercompania', 'reglas_que_coinciden', 'monto_periodo'],
           contenido['cuentas'], color_por='confianza',
           anchos={'nombre': 38, 'rubro': 30, 'categoria': 16, 'porque': 70,
                   'regla': 26},
           formatos={'monto_periodo': num})

    reglas_h = [{'grupo': g, 'id': r['id'],
                 'cuando': json.dumps(r['cuando'], ensure_ascii=False),
                 'categoria': r['categoria'], 'subcategoria': r['subcategoria'],
                 'intercompania': '' if r['intercompania'] is None else r['intercompania'],
                 'confianza': r['confianza'], 'porque': r['porque']}
                for g, rs in (('cliente', contenido['reglas']),
                              ('fábrica', REGLAS_FABRICA_VALIDADAS)) for r in rs]
    _tabla(wb, 'Reglas', ['grupo', 'id', 'cuando', 'categoria', 'subcategoria',
                          'intercompania', 'confianza', 'porque'], reglas_h,
           color_por='confianza',
           anchos={'id': 28, 'cuando': 60, 'categoria': 16, 'porque': 90})
    _tabla(wb, 'Financiadores', ['id', 'nombre', 'rfc', 'porque'],
           [{**f, 'nombre': ', '.join(f['nombre']), 'rfc': ', '.join(f['rfc'])}
            for f in contenido['financiadores']],
           anchos={'id': 18, 'nombre': 30, 'porque': 90})
    wb.save(ruta)


def conciliar_ebitda(filas: List[Dict], cuentas: Dict[str, Dict],
                     ebitda_tablero: float) -> Dict[str, float]:
    """EBITDA del detective contra el que publica el tablero, con cada
    diferencia en su renglón (nada se compensa):
      · ptu_como_gasto: la PTU, que el Estado de Resultados del tablero
        presenta junto con el impuesto a la utilidad y el detective trata como
        costo de personal;
      · no_recurrentes: partidas que el tablero deja dentro de la operación y el
        detective presenta debajo de ella (venta y costo de activo fijo, no
        deducibles);
      · financiero_desde_gasto: cargos de quien financia a la empresa que el
        catálogo registró como gasto;
      · residual: lo que quede sin explicar. Debe ser cero.
    `filas` del lapso a conciliar; `ebitda_tablero` del mismo lapso."""
    ptu = no_rec = fin = 0.0
    for f in filas:
        cta = cuentas.get(f['cuenta']) or {}
        clase = cta.get('clase')
        imp = clase == 'GASTO' and es_impuesto_a_la_utilidad(f['cuenta'], cuentas)
        if imp and f['categoria'] == 'gasto_operacion':
            ptu += f['efecto_resultado']
        elif clase in ('INGRESO', 'COSTO', 'GASTO') and not imp:
            if f['categoria'] == 'otros':
                no_rec -= f['efecto_resultado']
            elif f['categoria'] == 'financiero':
                fin -= f['efecto_resultado']
    det = sum(r['ebitda'] for r in resumen_empresa(filas).values())
    residual = det - ebitda_tablero - ptu - no_rec - fin
    return {'ebitda_detective': round(det, 2), 'ebitda_tablero': round(ebitda_tablero, 2),
            'diferencia': round(det - ebitda_tablero, 2),
            'ptu_como_gasto': round(ptu, 2), 'no_recurrentes': round(no_rec, 2),
            'financiero_desde_gasto': round(fin, 2), 'residual': round(residual, 2)}


def _principal(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description='Detective de costos')
    ap.add_argument('--probar', action='store_true',
                    help='pruebas con datos sintéticos')
    ap.add_argument('--hoja', help='ruta del .xlsx de revisión (FUERA del repo)')
    ap.add_argument('--datos', default=os.path.join(AQUI, 'datos_erp'),
                    help='carpeta con cuentas_*.json, saldos_*.json, facturas_*')
    ap.add_argument('--desde', default=None, help='AAAA-MM')
    ap.add_argument('--hasta', default=None, help='AAAA-MM')
    ap.add_argument('--corte', default=None,
                    help='AAAA-MM del corte de datos (por omisión, el último mes '
                         'con movimientos)')
    ap.add_argument('--historial', default=None,
                    help='JSON del historial de diferencias IC entre cortes '
                         '(por omisión, junto a la hoja)')
    ap.add_argument('--reglas', help='JSON con {reglas_costos, contrapartes_financiamiento}')
    ap.add_argument('--financiadores', metavar='RUTA.json',
                    help='con --reglas-semilla: contrapartes de financiamiento del '
                         'cliente (archivo fuera del repositorio)')
    ap.add_argument('--reglas-semilla', action='store_true',
                    help='usar las reglas semilla de configurar.py en vez de las de la '
                         'configuración (no escribe el almacén; las empresas sí se '
                         'leen de él)')
    a = ap.parse_args(argv)

    if a.probar:
        import pruebas_detective_costos as pr
        return 0 if pr.correr() else 1
    if not a.hoja:
        ap.print_help()
        return 2

    # La hoja y el historial traen cifras reales: nunca dentro del repositorio.
    repo = os.path.dirname(AQUI)
    destino = os.path.abspath(a.hoja)
    historial_ruta = os.path.abspath(a.historial or os.path.join(
        os.path.dirname(destino), 'RENT_historial_ic.json'))
    ignorada = os.path.join(repo, 'reportes') + os.sep
    for ruta in (destino, historial_ruta):
        if ruta.startswith(repo + os.sep) and not ruta.startswith(ignorada):
            print(f'{ruta}: trae cifras reales y no puede escribirse dentro del '
                  f'repositorio (salvo en reportes/, que git ignora).')
            return 2

    from erp.clasificador_cuentas import clasificar_catalogo
    import analisis_vertical_horizontal as av
    import configurar as cf
    if a.reglas:
        with open(a.reglas, encoding='utf-8') as f:
            cfg = json.load(f)
        crudas = cfg.get('reglas_costos', [])
        financiadores = validar_financiadores(cfg.get('contrapartes_financiamiento', []))
    elif a.reglas_semilla:
        crudas = cf.SEMILLA_REGLAS_COSTOS
        extra = []
        if a.financiadores:
            with open(a.financiadores, encoding='utf-8') as f:
                extra = json.load(f)
        financiadores = validar_financiadores(
            cf.SEMILLA_CONTRAPARTES_FINANCIAMIENTO + extra)
    else:
        print('Indica --reglas ARCHIVO o --reglas-semilla. Leer la configuración '
              'del almacén (S3) desde aquí queda para cuando el tablero lo use.')
        return 2
    reglas = validar_reglas(list(crudas)) + reglas_de_financiadores(financiadores)
    version = version_reglas(reglas)
    # Las empresas, de la configuración del almacén (o de la semilla local si
    # el almacén aún no tiene cliente). Sin ninguna, se detiene con su aviso.
    try:
        empresas = cf.empresas_configuradas()
    except cf.ErrorConfiguracion as e:
        print(f'No se pueden leer las empresas del cliente: {e}')
        return 2
    mapa = {e['rfc'].upper(): e['iniciales'] for e in empresas if e.get('rfc')}

    def en_rango(d):
        p = f'{d["anio"]:04d}-{d["mes"]:02d}'
        return (not a.desde or p >= a.desde) and (not a.hasta or p <= a.hasta)

    por_empresa, todas, ventas, compras, conciliacion = {}, [], {}, {}, {}
    ultimo = ''
    for e in empresas:
        ini = e['iniciales']
        rc = os.path.join(a.datos, f'cuentas_{ini}.json')
        if not os.path.exists(rc):
            continue
        with open(rc, encoding='utf-8') as f:
            cuentas, _ = clasificar_catalogo(json.load(f), ini)
        cuentas = {c['codigo']: c for c in cuentas}
        with open(os.path.join(a.datos, f'saldos_{ini}.json'), encoding='utf-8') as f:
            saldos = json.load(f)
        ultimo = max([ultimo] + [f'{s["anio"]:04d}-{s["mes"]:02d}' for s in saldos
                                 if not s.get('es_apertura')])
        filas = costos_clasificados(ini, cuentas, saldos, reglas, a.desde, a.hasta)
        malos = validar_filas(filas)
        if malos:
            print(f'{ini}: el contrato falla: {malos[:3]}')
            return 1
        # PUNTO DE PARO: la reclasificación no puede mover la utilidad.
        periodos = sorted({f_['periodo'] for f_ in filas})
        er = {p: av.estado_resultados(saldos, cuentas, int(p[:4]), int(p[5:]))['utilidad_neta']
              for p in periodos}
        fallos = verificar_utilidad(filas, er)
        if fallos:
            print(f'{ini}: la utilidad no cuadra con el Estado de Resultados '
                  f'({len(fallos)} meses), no se escribe la hoja: {fallos[:3]}')
            return 1
        print(f'  {ini}: utilidad = Estado de Resultados al peso en {len(periodos)} meses')
        import mapeo_kpis as mk
        eb_tab = sum(mk.fila_financiera(ini, int(p[:4]), int(p[5:]), (cuentas, saldos))['ebitda']
                     or 0.0 for p in periodos)
        conciliacion[ini] = conciliar_ebitda(filas, cuentas, eb_tab)
        if abs(conciliacion[ini]['residual']) > 1:
            print(f'{ini}: la conciliación del EBITDA deja {conciliacion[ini]["residual"]:,.2f} '
                  f'sin explicar; no se escribe la hoja.')
            return 1
        por_empresa[ini] = (cuentas, filas)
        todas.extend(filas)
        for tipo, destino_ in (('venta', ventas), ('compra', compras)):
            r = os.path.join(a.datos, f'facturas_{ini}_{tipo}.json')
            if os.path.exists(r):
                with open(r, encoding='utf-8') as f:
                    destino_[ini] = [d for d in json.load(f) if en_rango(d)]
    corte = a.corte or ultimo

    resumenes = {}
    for ini, (_, filas) in por_empresa.items():
        resumenes[ini] = _sumar_periodos(resumen_empresa(filas, corte), filas)
    ic_v = ingresos_intercompania(ventas, mapa)
    ic_c = intercompania_por_facturas(compras, mapa)
    grupo = resumen_grupo(todas, ic_v, ic_c, corte)
    resumenes['GRUPO (sin IC)'] = _sumar_periodos(grupo, todas)

    antig = antiguedad_ic(grupo, corte)
    historial = {}
    if os.path.exists(historial_ruta):
        with open(historial_ruta, encoding='utf-8') as f:
            historial = json.load(f)
    historial, antig = evolucion_ic(historial, antig, corte)
    fuera = defaultdict(float)
    for r in grupo.values():
        for e, v in (r.get('ic_fuera_por_empresa') or {}).items():
            fuera[e] += v

    contenido = {
        'titulo': f'Detective de costos v1 — revisión de reglas · periodo '
                  f'{a.desde or "inicio"} a {a.hasta or "fin"}',
        'version': version, 'corte': corte, 'reglas': reglas,
        'financiadores': financiadores, 'resumenes': resumenes,
        'grupo_mensual': grupo, 'ic': antig, 'ic_fuera_por_empresa': dict(fuera),
        'compras': naturaleza_compras(compras, mapa, financiadores),
        'cuentas': filas_hoja(por_empresa, reglas),
        'conciliacion': conciliacion,
    }
    _escribir_hoja(destino, contenido)
    with open(historial_ruta, 'w', encoding='utf-8') as f:
        json.dump(historial, f, ensure_ascii=False, indent=1)
    print(f'Hoja escrita: {destino}')
    print(f'Historial IC: {historial_ruta}  (corte {corte}, versión de reglas {version})')
    for ent, r in resumenes.items():
        print(f'  {ent:<15} MB {_pct(r["margen_bruto_pct"])}  EBITDA '
              f'{_pct(r["ebitda_pct"])}  neto {_pct(r["margen_neto_pct"])}  '
              f'cobertura {_pct(r["cobertura"])}  confianza alta {_pct(r["confianza_alta"])}')
    return 0


def _pct(x):
    return '   —  ' if x is None else f'{x:6.1%}'


def _sumar_periodos(por_periodo: Dict[str, Dict], filas: List[Dict]) -> Dict:
    """Agrega varios meses en uno: suma montos y recalcula porcentajes con las
    sumas (nunca promediando porcentajes). La calidad se mide sobre las filas
    de todo el lapso."""
    claves_monto = ('ingresos', 'margen_antes_dya', 'dya_operativa',
                    'margen_bruto', 'ebitda', 'utilidad_operacion',
                    'utilidad_neta', 'ingresos_financieros', 'gastos_financieros',
                    'ic_ingresos', 'ic_costos', 'ic_emparejada', 'ic_sin_conciliar',
                    'ic_fuera_de_cuentas', 'ic_desfase_facturas') + _COSTOS
    s = defaultdict(float)
    for r in por_periodo.values():
        for k in claves_monto:
            s[k] += r.get(k) or 0.0
    ing = s['ingresos']
    s['margen_bruto_pct'] = s['margen_bruto'] / ing if ing > 0 else None
    s['ebitda_pct'] = s['ebitda'] / ing if ing > 0 else None
    s['margen_neto_pct'] = s['utilidad_neta'] / ing if ing > 0 else None
    s.update(_calidad(filas))
    return dict(s)


if __name__ == '__main__':
    raise SystemExit(_principal())
