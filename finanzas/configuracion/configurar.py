# -*- coding: utf-8 -*-
"""
===============================================================================
 CONFIGURAR — alta y edición de clientes, empresas, conectores y retención
===============================================================================
Esta es hoy la herramienta de configuración. Corre en la máquina local, que es
la única que debe ver una credencial de ERP.

POR QUÉ NO ES UNA PANTALLA DEL TABLERO (todavía)
------------------------------------------------
El tablero publicado es HTML estático: no tiene servidor. Un formulario de
contraseñas ahí significa que la credencial del ERP viaja al navegador de
cualquiera que abra el enlace y queda en el código de la página. No es un
detalle de implementación que se pueda pulir después: es la diferencia entre un
secreto y un secreto publicado.

Así que el reparto es:
  · **Capturar** configuración y credenciales → aquí, en local.
  · **Mostrar** la configuración vigente (sin secretos) → panel de Ajustes del
    tablero, que lee lo que este comando publica.

El plan para convertir esto en una pantalla de verdad —servida, con sesión, sin
que el secreto salga del servidor— está en `PLAN_UNIFICACION.md`. Lo que sí
queda hecho desde hoy es el modelo de datos: el día que exista esa pantalla,
escribirá exactamente estos mismos objetos.

USO
---
    python configurar.py --semilla              crea el cliente inicial
    python configurar.py --mostrar              muestra la configuración
    python configurar.py --retencion 7          años de historia (o "todo")
    python configurar.py --credenciales NG      captura usuario y contraseña
    python configurar.py --importar-renviron    trae las credenciales existentes
    python configurar.py --agregar-empresa      da de alta una empresa nueva
    python configurar.py --publicar             escribe la config para el tablero
===============================================================================
"""
import os
import sys
import json
import getpass
import argparse
import dataclasses

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from modelo import (Cliente, Empresa, ConexionERP, Retencion,  # noqa: E402
                    PoliticaFinanciera, ErrorConfiguracion, RETENCION_TODO,
                    CLAVE_GRUPO)
import repositorio as repo                                      # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import razones_financieras as rf_mod                            # noqa: E402
from secretos import AlmacenSecretos, SecretoNoDisponible       # noqa: E402


# ---------------------------------------------------------------------------
# Datos semilla del primer cliente
# ---------------------------------------------------------------------------
# La identidad del cliente (nombre, servidor del ERP, empresas con su RFC) y su
# política de arranque (supuestos del costo de capital y metas) son DATOS DEL
# CLIENTE, y este repositorio es público. No viven aquí: viven en un archivo
# local FUERA del repositorio, `~/.analitica/semilla_cliente.json` (o donde
# diga la variable ANALITICA_SEMILLA), como ya vivían los financiadores.
# `semilla_ejemplo.json`, versionado, trae la forma con datos inventados.
#
# La semilla solo se lee para SEMBRAR: el alta del primer cliente (--semilla) y
# completar supuestos o metas nuevos (--sembrar-politica). Una vez sembrado,
# todo lo demás —incluidas las empresas que usa el Detective— sale de la
# configuración del almacén (empresas_configuradas()), no de este archivo.
SEMILLA_CONECTOR = 'sap_b1_service_layer'
SEMILLA_VERSION = 'SAP Business One 10.0 — Service Layer v1'
VAR_SEMILLA = 'ANALITICA_SEMILLA'
ARCHIVO_SEMILLA = os.path.join(os.path.expanduser('~'), '.analitica', 'semilla_cliente.json')
ARCHIVO_SEMILLA_EJEMPLO = os.path.join(AQUI, 'semilla_ejemplo.json')


class SemillaNoDisponible(ErrorConfiguracion):
    """No hay semilla local y hacía falta. Nunca se sigue con una lista vacía."""


def ruta_semilla() -> str:
    return os.environ.get(VAR_SEMILLA, '').strip() or ARCHIVO_SEMILLA


def cargar_semilla(ruta: str = None) -> dict:
    """La semilla local: {nombre, servidor, empresas, supuestos, metas}.

    Falta o está incompleta → SemillaNoDisponible con lo que hay que hacer.
    Un archivo que existe pero no se puede leer tampoco se ignora."""
    ruta = ruta or ruta_semilla()
    if not os.path.exists(ruta):
        raise SemillaNoDisponible(
            f'No hay semilla del cliente en {ruta}. Es un archivo local, fuera del '
            f'repositorio (los datos del cliente no van al repositorio público): '
            f'cópialo de quien ya lo tenga, o créalo con la forma de '
            f'{os.path.basename(ARCHIVO_SEMILLA_EJEMPLO)}. Otra ruta: variable '
            f'{VAR_SEMILLA}.')
    try:
        with open(ruta, encoding='utf-8') as f:
            s = json.load(f)
    except (OSError, ValueError) as e:
        raise SemillaNoDisponible(f'{ruta} existe pero no se pudo leer: {e}') from e
    faltan = [k for k in ('nombre', 'servidor', 'empresas', 'supuestos', 'metas')
              if not s.get(k)]
    if faltan:
        raise SemillaNoDisponible(f'{ruta} no trae: {", ".join(faltan)}')
    for e in s['empresas']:
        if not e.get('iniciales') or not e.get('nombre'):
            raise SemillaNoDisponible(f'{ruta}: cada empresa necesita iniciales y nombre')
    return s


def empresas_configuradas(almacen=None) -> list:
    """Las empresas del cliente, como dicts {iniciales, nombre, rfc, id_en_erp}.

    Primero de la configuración del almacén (S3, o el disco si así está la
    instalación). Si el almacén todavía no tiene cliente, de la semilla local.
    Si no hay ninguna de las dos, SemillaNoDisponible: nunca una lista vacía en
    silencio, que dejaría al Detective sin empresas y sin aviso."""
    almacen = almacen or _almacen()
    clientes = repo.listar_clientes(almacen)
    if len(clientes) > 1:
        raise ErrorConfiguracion(
            f'El almacén tiene {len(clientes)} clientes y esto no sabe cuál usar.')
    if clientes:
        cliente = repo.cargar_cliente(almacen, clientes[0]['id'])
        if cliente is None or not cliente.empresas:
            raise ErrorConfiguracion(
                f'El índice nombra al cliente {clientes[0]["id"]}, pero su '
                f'configuración no se pudo leer o no tiene empresas '
                f'({repo.descripcion_almacen()}).')
        return [{'iniciales': e.iniciales, 'nombre': e.nombre, 'rfc': e.rfc or '',
                 'id_en_erp': e.id_en_erp or ''} for e in cliente.empresas]
    try:
        return [dict(e) for e in cargar_semilla()['empresas']]
    except SemillaNoDisponible as e:
        raise SemillaNoDisponible(
            f'El almacén ({repo.descripcion_almacen()}) no tiene ningún cliente '
            f'configurado, y tampoco hay semilla local. {e}') from e

# Política financiera de arranque: los supuestos del costo de capital y las
# metas del semáforo. Son los valores con los que arrancó la Gerencia de
# Finanzas; desde entonces se editan en la app (hoja de captura y vista
# Avanzado) o con --politica.
#
# Están aquí y no en el código porque son de ESTE cliente. Otro grupo, en otro
# sector, tiene otro ciclo de cobranza y otro costo de capital; debe poder
# cambiarlos desde la configuración sin que nadie edite un archivo .py.
# Los valores viven en la semilla local (cargar_semilla()['supuestos']).

# De dónde sale cada supuesto. Se guarda para que quien lea un WACC sepa qué
# parte viene de un mercado observable y qué parte es un juicio: en una empresa
# privada, beta y prima de mercado NO se pueden observar, y presentarlos sin
# decirlo hace que el WACC parezca más preciso de lo que es.
SEMILLA_FUENTES = {
    'rf': 'Banxico — se refresca automáticamente cuando hay conexión; este '
          'valor es el respaldo.',
    'beta': 'ENTRADA MANUAL. Networks es privada: no hay precio de acción del '
            'cual estimarla. Es un juicio, revisable.',
    'erp': 'ENTRADA MANUAL. Prima de riesgo de mercado para México.',
    'kd': 'Se puede sustituir por el costo real de los financiamientos '
          'registrados en HopDesk.',
    'tasa_impositiva': 'Respaldo. La tasa efectiva real se calcula del ERP por '
                       'empresa y periodo, y gana sobre este valor cuando es '
                       'confiable.',
}

# Convenciones de cálculo de este cliente. La de días de pago NO es la clásica,
# y la razón está medida: el costo de ventas de este grupo es una parte chica de
# los ingresos en su empresa más grande, una fracción mínima en otra y
# exactamente cero en una tercera, porque el diesel, el personal de operación y
# las rentas de equipo se registran como gastos de operación. Contra esa base los
# días de pago salían en un año entero para una empresa y en varios años para el
# consolidado.
#
# Si contabilidad reclasifica el costo directo a la clase de costo —que es una
# de las decisiones que están sobre la mesa—, esto vuelve a 'costo_de_ventas'
# cambiando la configuración, no el código.
SEMILLA_CONVENCIONES = {
    'base_dias_pago': 'costos_operativos_efectivo',
    # Días del año para las razones de días. 365 es lo usual en estados
    # financieros; 360 se usa en tesorería y en varios contratos de crédito.
    'dias_anio': '365',
    # Qué tan cerca de la meta sigue siendo amarillo, en tanto por uno: 10% de
    # la meta. Lo decide quien fija las metas.
    'holgura_semaforo': '0.10',
    # Dentro de qué banda una tasa efectiva de impuestos es utilizable. La de
    # aquí cubre el régimen mexicano (ISR 30%, con diferencias permanentes que
    # en la práctica la mueven varios puntos) con holgura. Desde dic-2026 la
    # PTU ya no entra a esta tasa: es gasto de operación. Un cliente en otra jurisdicción
    # tiene otra banda: con ésta se le marcarían como no confiables tasas
    # perfectamente normales de su país.
    'banda_tasa_efectiva': '0.0,0.60',
}

# Reglas del Detective de costos (finanzas/detective_costos.py) para el catálogo
# de Networks. Describen CÓMO USA ESTE CLIENTE su catálogo, por eso no son de
# fábrica: en Networks el costo directo se registra en "Gastos de Operación" y
# en "Gastos Partes Relacionadas", y el rubro "Costo de Ventas" queda casi vacío.
#
# Las de confianza 'media' son SUPUESTOS que esperan la decisión del cliente
# (reporte RENT paso 0, §4). Cuando decida, la regla se edita en su
# configuración y pasa a 'confirmada'; esta semilla no vuelve a tocarla.
# Sin cifras: solo nombres de cuentas y criterios.
SEMILLA_REGLAS_COSTOS = [
    {'id': 'nw-operacion-directo',
     'cuando': {'clase': ['GASTO'], 'rama': ['gastos de operacion']},
     'categoria': 'costo_directo', 'confianza': 'alta',
     'porque': 'Networks registra aquí el costo directo del servicio: diésel, '
               'casetas, maniobras, refacciones, llantas, fletes.'},
    {'id': 'nw-operacion-ambiguo',
     'cuando': {'clase': ['GASTO'], 'rama': ['gastos de operacion'],
                'nombre': ['gastos no reunen requisitos', 'telefonia celular']},
     'categoria': 'costo_directo', 'confianza': 'media',
     'porque': 'Está en Gastos de Operación, pero el concepto no dice si es del '
               'servicio o administrativo.'},
    {'id': 'nw-agente-aduanal',
     'cuando': {'clase': ['GASTO'], 'nombre': ['honorarios agente aduanal']},
     'categoria': 'costo_directo', 'confianza': 'alta',
     'porque': 'El despacho aduanal es parte del servicio que se le cobra al cliente.'},
    {'id': 'nw-ic-servicio-operativo',
     'cuando': {'clase': ['GASTO'], 'rama': ['partes relacionadas'],
                'nombre': ['flete', 'maniobra', 'renta de equipo', 'renta patio',
                           'patio de maniobras', 'renta de montacarga',
                           'servicios logistic']},
     'categoria': 'costo_directo', 'intercompania': True, 'confianza': 'alta',
     'porque': 'Servicio operativo comprado a otra empresa del grupo (flete, '
               'maniobra, equipo, patio): costo directo; se elimina al consolidar.'},
    {'id': 'nw-ic-administrativo',
     'cuando': {'clase': ['GASTO'], 'rama': ['partes relacionadas']},
     'categoria': 'gasto_operacion', 'intercompania': True, 'confianza': 'alta',
     'porque': 'Servicio administrativo de otra empresa del grupo (oficina, '
               'consultoría, marketing, representación); se elimina al consolidar.'},
    {'id': 'nw-nomina-servicio-interno',
     'cuando': {'empresas': ['NG', 'NL', 'NRS'], 'clase': ['GASTO'], 'rama': ['nomina']},
     'categoria': 'gasto_operacion', 'subcategoria': 'personal', 'confianza': 'alta',
     'porque': 'Empresas de servicio al propio grupo: su personal no opera '
               'transporte ni crossdock, es gasto de operación.'},
    # --- Supuestos que decide Luis (RENT paso 0, §4) ---------------------------
    {'id': 'nw-d1-nomina-operativa',
     'cuando': {'empresas': ['NTS', 'NCS'], 'clase': ['GASTO'], 'rama': ['nomina']},
     'categoria': 'costo_directo', 'subcategoria': 'personal_operativo',
     'confianza': 'confirmada',
     'porque': 'Decisión del cliente (2026-12-03): la nómina de NTS (operadores) y '
               'de NCS (cuadrilla del crossdock) es costo directo.'},
    {'id': 'nw-d2-renta-crossdock',
     'cuando': {'empresas': ['NCS'], 'clase': ['GASTO'],
                'rama': ['partes relacionadas'], 'nombre': ['renta de inmueble']},
     'categoria': 'costo_directo', 'subcategoria': 'ocupacion_operativa',
     'intercompania': True, 'confianza': 'alta',
     'porque': 'Decidido por el equipo (2026-12-03): el costo se presenta por '
               'función, y la nave que NCS renta a NRS es donde se presta el '
               'crossdock. Para el Grupo se elimina de todos modos.'},
    {'id': 'nw-d3-seguro-flota',
     'cuando': {'empresas': ['NTS'], 'clase': ['GASTO'],
                'nombre': ['primas de seguro', 'primas seguros']},
     'categoria': 'costo_directo', 'subcategoria': 'seguro_flota',
     'confianza': 'alta',
     'porque': 'Decidido por el equipo (2026-12-03): en NTS la prima de seguro es '
               'de la flota con que se presta el servicio; por función, es costo '
               'del servicio.'},
    {'id': 'nw-dya-inmuebles-nrs',
     'cuando': {'empresas': ['NRS'], 'clase': ['GASTO'], 'es_dya': True,
                'nombre': ['edificio', 'edificios', 'inmueble', 'inmuebles']},
     'categoria': 'dya', 'subcategoria': 'operativa', 'confianza': 'alta',
     'porque': 'NRS presta su servicio rentando inmuebles: la depreciación de sus '
               'edificios es costo de ese servicio.'},
]

# Quiénes FINANCIAN a las empresas aunque lleguen como "compras" (facturas de
# proveedor). Lo que facturan no es costo: la deuda vive en el pasivo y sus
# intereses y comisiones son financieros. Se reconocen por nombre (y por RFC si
# se captura).
#
# VACÍA A PROPÓSITO: son nombres de terceros con los que trata el cliente, y
# eso es dato del cliente, no código. Se siembran desde un archivo JSON que
# vive fuera del repositorio:
#     configurar.py --sembrar-reglas-costos --codigo-ya-publicado \
#                   --financiadores RUTA.json
# con la forma [{"id", "nombre": [términos], "rfc": [opcional], "porque"}].
SEMILLA_CONTRAPARTES_FINANCIAMIENTO = []

# D4 (margen bruto por función, con la depreciación operativa dentro) y D5
# (cada empresa con su intercompañía, el Grupo sin ella) no son reglas sino cómo
# se presenta el estado: viven en `detective_costos._renglones` y
# `resumen_grupo`, y están explicadas en finanzas/CRITERIOS_DETECTIVE.md.

# Las metas de arranque también: cargar_semilla()['metas'].

# Cómo se llamaban las variables del sistema anterior, para poder importarlas.
_RENVIRON_HOPDESK = r'C:\Users\luisr\Antiguedad_App\.Renviron'


def _almacen():
    return repo.almacen_por_defecto()


# ---------------------------------------------------------------------------
def sembrar(almacen) -> Cliente:
    existentes = repo.listar_clientes(almacen)
    if existentes:
        print('Ya hay clientes configurados:')
        for c in existentes:
            print(f"   {c['nombre']}  ({c['id']})")
        print('La semilla no se vuelve a correr para no duplicar. Usa '
              '--agregar-empresa o --mostrar.')
        return repo.cargar_cliente(almacen, existentes[0]['id'])

    s = cargar_semilla()          # SemillaNoDisponible si no hay: nada se crea
    conexion = ConexionERP(
        nombre='SAP Business One — producción',
        conector=SEMILLA_CONECTOR,
        version=SEMILLA_VERSION,
        parametros={'url': s['servidor'], 'ssl_verify': False,
                    'requiere_vpn': True},
    )
    empresas = []
    for e in s['empresas']:
        datos = dict(e)
        # Solo se conecta lo que tiene base de datos en el ERP.
        datos['conexion_id'] = conexion.id if datos.get('id_en_erp') else ''
        empresas.append(Empresa(**datos))

    cliente = Cliente(nombre=s['nombre'], empresas=empresas,
                      conexiones=[conexion], retencion=Retencion(),
                      politica=PoliticaFinanciera(
                          supuestos=dict(s['supuestos']),
                          metas=dict(s['metas']),
                          fuentes=dict(SEMILLA_FUENTES),
                          convenciones=dict(SEMILLA_CONVENCIONES)))
    repo.guardar_cliente(almacen, cliente)
    print(f'Cliente creado: {cliente.nombre}')
    print(f'   id      : {cliente.id}')
    print(f'   carpeta : {cliente.prefijo_s3()}/')
    print(f'   empresas: {len(cliente.empresas)} '
          f'({len(cliente.empresas_conectadas())} conectadas, '
          f'{len(cliente.empresas_sin_conectar())} pendientes)')
    print(f'   retención: {cliente.retencion.anios} años')
    print()
    print('Siguiente paso: cargar las credenciales del ERP con')
    print('   python configurar.py --importar-renviron')
    return cliente


# ---------------------------------------------------------------------------
def mostrar(cliente: Cliente, almacen) -> None:
    # DÓNDE se está leyendo, antes que QUÉ se leyó. Correr contra el disco
    # creyendo que se corre contra el bucket compartido es el error que este
    # renglón existe para hacer imposible de cometer sin darse cuenta: los
    # datos se ven idénticos, y solo el encabezado distingue una configuración
    # que ve todo el equipo de una que vive en una laptop.
    print(f'\nalmacén: {repo.descripcion_almacen()}')
    print(f'\n=== {cliente.nombre} ===')
    print(f'  id        : {cliente.id}')
    print(f'  carpeta   : {cliente.prefijo_s3()}/')
    r = cliente.retencion
    minimo = r.anio_minimo()
    print(f'  retención : {r.anios}'
          + (f' años (desde {minimo})' if minimo else ' (toda la historia)'))
    print('\n  Conexiones a ERP:')
    for c in cliente.conexiones:
        print(f'     {c.nombre}')
        print(f'        conector : {c.conector}')
        print(f'        versión  : {c.version or "—"}')
        print(f'        servidor : {c.parametros.get("url", "—")}')
    print('\n  Empresas:')
    try:
        secretos = AlmacenSecretos(almacen, cliente.id)
    except SecretoNoDisponible:
        secretos = None
    for e in cliente.empresas:
        cx = cliente.conexion_de(e.iniciales)
        if not cx:
            estado = 'SIN CONECTAR'
        elif secretos is None:
            estado = 'conectada (no se pudo revisar credenciales)'
        elif secretos.existe(f'{cx.id}/{e.iniciales}'):
            estado = 'lista'
        else:
            estado = 'FALTAN CREDENCIALES'
        print(f'     {e.iniciales:<5} {e.nombre[:46]:<47} {estado}')
        if e.rfc:
            print(f'           RFC {e.rfc}'
                  + (f'   ERP: {e.id_en_erp}' if e.id_en_erp else ''))
        if e.notas:
            print(f'           nota: {e.notas[:96]}')
    print()


# ---------------------------------------------------------------------------
# =============================================================================
# ⚠ VULNERABILIDAD PENDIENTE — detectada 2026-09-25, NO corregida
# =============================================================================
# Para encontrarlas todas:  grep -rn "VULNERABILIDAD PENDIENTE" .
#
# --- V1: las cinco empresas comparten la MISMA contraseña de SAP -------------
# Verificado al importar del .Renviron: SAP_NCS_PASSWORD, SAP_NG_PASSWORD,
# SAP_NL_PASSWORD, SAP_NRS_PASSWORD y SAP_NTS_PASSWORD tienen **un solo valor
# distinto entre las cinco**.
#
# Consecuencia: la contraseña de una empresa es la contraseña de todas. Si se
# filtra por cualquier vía —una captura de pantalla, un log, un respaldo— el
# alcance no es una empresa, es el grupo completo. Y rotarla obliga a rotar las
# cinco a la vez, que es justo la fricción que hace que no se rote nunca.
#
# Se descubrió de rebote: al probar el detector de fugas del tablero inyectando
# la contraseña de NG, marcó las cinco variables.
#
# Cómo se arregla: contraseñas distintas por empresa en SAP, y volver a correr
# `--importar-renviron`. Este código ya las guarda por separado, así que no hay
# cambio que hacer aquí — el arreglo es del lado del ERP.
#
# --- V2: RESEND_API_KEY es un placeholder sin rotar --------------------------
# Vale literalmente "sandbox". No es un secreto filtrado; es que el envío de
# correo no está configurado con una llave real. Lo anoto porque una variable
# que *parece* una credencial y no lo es termina excluida de las revisiones, y
# el día que reciba una llave de verdad nadie se acuerda de volver a incluirla.
# =============================================================================


def importar_renviron(cliente: Cliente, almacen) -> None:
    """Trae las credenciales que ya existen en el .Renviron de HopDesk.

    Se hace una vez, para no volver a capturar a mano lo que ya funciona. A
    partir de aquí la fuente de verdad es el almacén cifrado, y las variables
    del .Renviron dejan de consultarse para este cliente.
    """
    if not os.path.exists(_RENVIRON_HOPDESK):
        print(f'No existe {_RENVIRON_HOPDESK}; nada que importar.')
        return
    valores = {}
    with open(_RENVIRON_HOPDESK, encoding='utf-8') as f:
        for linea in f:
            linea = linea.strip()
            if not linea or linea.startswith('#') or '=' not in linea:
                continue
            k, v = linea.split('=', 1)
            valores[k.strip()] = v.strip().strip('"\'')

    secretos = AlmacenSecretos(almacen, cliente.id)
    puestas, faltantes = [], []
    for e in cliente.empresas_conectadas():
        cx = cliente.conexion_de(e.iniciales)
        usuario = valores.get(f'SAP_{e.iniciales}_USER', '')
        clave = valores.get(f'SAP_{e.iniciales}_PASSWORD', '')
        if not (usuario and clave):
            faltantes.append(e.iniciales)
            continue
        secretos.guardar(f'{cx.id}/{e.iniciales}',
                         {'usuario': usuario, 'contrasena': clave})
        puestas.append(e.iniciales)
    print(f'Credenciales importadas: {", ".join(puestas) or "ninguna"}')
    if faltantes:
        print(f'Sin credenciales en el .Renviron: {", ".join(faltantes)}')
        print('   Cárgalas con  python configurar.py --credenciales <INICIALES>')
    print('\nDesde ahora estas credenciales viven cifradas y aisladas por '
          'cliente. El .Renviron ya no es la fuente para este cliente.')


def capturar_credenciales(cliente: Cliente, almacen, iniciales: str) -> None:
    e = cliente.empresa(iniciales)
    if not e:
        raise ErrorConfiguracion(
            f'{cliente.nombre} no tiene una empresa {iniciales!r}. '
            f'Las que hay: {", ".join(x.iniciales for x in cliente.empresas)}')
    cx = cliente.conexion_de(e.iniciales)
    if not cx:
        raise ErrorConfiguracion(
            f'{e.iniciales} no está asociada a ninguna conexión de ERP, así que '
            f'no hay dónde usar una credencial. Conéctala primero.')
    print(f'Credenciales de {e.iniciales} — {e.nombre}')
    print(f'   conexión: {cx.nombre} ({cx.conector})')
    usuario = input('   usuario: ').strip()
    clave = getpass.getpass('   contraseña (no se muestra): ')
    if not usuario or not clave:
        print('   Cancelado: no se guarda una credencial incompleta.')
        return
    AlmacenSecretos(almacen, cliente.id).guardar(
        f'{cx.id}/{e.iniciales}', {'usuario': usuario, 'contrasena': clave})
    print(f'   Guardadas y cifradas para {e.iniciales}.')


# ---------------------------------------------------------------------------
def agregar_empresa(cliente: Cliente, almacen) -> None:
    print('Alta de empresa. Los campos con * son obligatorios.\n')
    ini = input('  * Iniciales (2-8, p.ej. PL): ').strip().upper()
    nombre = input('  * Nombre o razón social completa: ').strip()
    rfc = input('    RFC (opcional, se valida si lo capturas): ').strip().upper()

    print('\n  Conexión al ERP:')
    for i, c in enumerate(cliente.conexiones, 1):
        print(f'     {i}) {c.nombre}  [{c.conector}]')
    print(f'     {len(cliente.conexiones) + 1}) Sin conectar por ahora')
    op = input('  * Elige: ').strip()
    conexion_id, id_en_erp = '', ''
    try:
        idx = int(op) - 1
        if 0 <= idx < len(cliente.conexiones):
            conexion_id = cliente.conexiones[idx].id
            id_en_erp = input('  * Identificador de la empresa en el ERP '
                              '(en SAP B1 es la base de datos): ').strip()
            if not id_en_erp:
                raise ErrorConfiguracion(
                    'Sin identificador en el ERP no se puede extraer. Si aún no '
                    'lo tienes, da de alta la empresa "Sin conectar" y la '
                    'conectas después.')
    except ValueError:
        pass
    notas = input('    Notas (opcional): ').strip()

    empresa = Empresa(iniciales=ini, nombre=nombre, rfc=rfc,
                      conexion_id=conexion_id, id_en_erp=id_en_erp, notas=notas)
    cliente.empresas.append(empresa)
    cliente.__post_init__()          # revalida el conjunto, no solo la nueva
    repo.guardar_cliente(almacen, cliente)
    print(f'\n  Empresa {empresa.iniciales} dada de alta.')
    if conexion_id:
        print(f'  Falta cargar sus credenciales:')
        print(f'     python configurar.py --credenciales {empresa.iniciales}')


def detectar_interco(cliente: Cliente, almacen) -> None:
    """Llena el registro intercompañía leyendo las facturas ya extraídas.

    Busca, en los documentos de todas las empresas, con qué CardCodes y con qué
    RFC aparece cada empresa del grupo cuando es la contraparte. Es una tarea
    que nadie debería hacer de memoria: los CardCodes cambian de un libro a otro
    porque cada base de datos tiene su propio catálogo de socios, así que una
    misma empresa tiene un código distinto en cada una de las otras.

    El emparejamiento arranca por el RFC configurado, que es el identificador
    fiscal y no admite interpretación. Lo que encuentra por RFC le da los
    CardCodes; y si un CardCode aparece además con OTRO RFC, ese RFC se propone
    como alterno — así es como se detectan las erratas del maestro de socios.
    """
    datos = os.path.join(os.path.dirname(AQUI), 'datos_erp')
    if not os.path.isdir(datos):
        print('No hay facturas extraídas todavía. Corre primero la extracción.')
        return

    rfc_a_ini = {e.rfc.upper(): e.iniciales for e in cliente.empresas if e.rfc}
    if not rfc_a_ini:
        print('Ninguna empresa tiene RFC capturado; sin eso no hay por dónde '
              'empezar. Captúralos primero.')
        return

    import collections
    codigos = collections.defaultdict(collections.Counter)
    rfcs_vistos = collections.defaultdict(collections.Counter)

    # UN CARDCODE SOLO TIENE SENTIDO DENTRO DE SU LIBRO. Cada base de datos del
    # ERP tiene su propio catálogo de socios, así que "C1004" existe en las
    # cinco y en cada una nombra a alguien distinto. Se califican con el libro
    # de origen ("NCS:C1004"); sin eso, cruzar códigos entre libros mezcla
    # terceros sin relación — la primera versión de esta función proponía como
    # "RFC alterno de Paragon" el RFC de un proveedor cualquiera que compartía
    # número de código en otra empresa.
    def libro_de(nombre_archivo):
        return nombre_archivo.split('_')[1]

    archivos = [a for a in sorted(os.listdir(datos))
                if a.startswith('facturas_') and a.endswith('.json')]

    for arch in archivos:
        libro = libro_de(arch)
        with open(os.path.join(datos, arch), encoding='utf-8') as f:
            docs = json.load(f)
        for d in docs:
            rfc = (d.get('rfc') or '').strip().upper()
            ini = rfc_a_ini.get(rfc)
            if not ini:
                continue
            cc = (d.get('contraparte_id') or '').strip().upper()
            if cc:
                codigos[ini][f'{libro}:{cc}'] += 1
            rfcs_vistos[ini][rfc] += 1

    # Segunda pasada: un CardCode calificado ya conocido que aparezca con otro
    # RFC delata una errata en el maestro de socios — el mismo socio capturado
    # dos veces con el RFC mal escrito.
    cc_a_ini = {cc: ini for ini, cs in codigos.items() for cc in cs}
    for arch in archivos:
        libro = libro_de(arch)
        with open(os.path.join(datos, arch), encoding='utf-8') as f:
            docs = json.load(f)
        for d in docs:
            cc = (d.get('contraparte_id') or '').strip().upper()
            rfc = (d.get('rfc') or '').strip().upper()
            ini = cc_a_ini.get(f'{libro}:{cc}') if cc else None
            if ini and rfc and rfc not in rfc_a_ini:
                rfcs_vistos[ini][rfc] += 1

    print('Registro intercompañía detectado:\n')
    for e in cliente.empresas:
        cs = codigos.get(e.iniciales, {})
        alternos = [r for r in rfcs_vistos.get(e.iniciales, {})
                    if r != e.rfc.upper()]
        if not cs and not alternos:
            print(f'  {e.iniciales:<5} sin apariciones como contraparte')
            continue
        e.codigos_erp = sorted(cs)
        e.rfcs_alternos = sorted(alternos)
        print(f'  {e.iniciales:<5} {len(cs)} código(s): '
              f'{", ".join(sorted(cs)[:8])}{" …" if len(cs) > 8 else ""}')
        for r in alternos:
            print(f'        RFC alterno detectado: {r}  '
                  f'(probable errata del maestro de SAP — conviene corregirla allá)')

    repo.guardar_cliente(almacen, cliente)
    print('\nGuardado. La clasificación intercompañía ya sale de aquí, no de '
          'adivinar por el nombre.')


def fijar_retencion(cliente: Cliente, almacen, valor: str) -> None:
    cliente.retencion = Retencion(anios=valor)
    repo.guardar_cliente(almacen, cliente)
    minimo = cliente.retencion.anio_minimo()
    print(f'Retención: {cliente.retencion.anios}'
          + (f' años — se conserva desde {minimo}' if minimo
             else ' — se conserva toda la historia'))
    if minimo:
        print(f'Los datos anteriores a {minimo} dejan de publicarse. No se '
              f'borran del ERP: esto controla qué se sube, no qué existe.')


def sembrar_politica(cliente: Cliente, almacen) -> None:
    """Llena lo que falte de la política, sin pisar lo ya capturado.

    No sobrescribe: si el usuario ya movió una meta, su valor gana. Un comando
    de migración que pisa decisiones del usuario es peor que no tenerlo.
    """
    pol = cliente.politica
    # Supuestos y metas salen de la semilla local; las convenciones, del código.
    # Sin semilla se completan solo las convenciones, y se dice.
    try:
        s = cargar_semilla()
        semilla_sup, semilla_metas = s['supuestos'], s['metas']
    except SemillaNoDisponible as e:
        print(f'Sin semilla local: los supuestos y las metas no se revisan. {e}')
        semilla_sup, semilla_metas = {}, {}
    nuevos = [k for k in semilla_sup if k not in pol.supuestos]
    # Con metas por empresa ya fijadas, la semilla no toca metas: cada entidad
    # tiene las suyas, y escribir en la forma común anterior no lo leería nadie.
    metas_nuevas = ([] if pol.metas_por_entidad
                    else [k for k in semilla_metas if k not in pol.metas])
    for k in nuevos:
        pol.supuestos[k] = semilla_sup[k]
        pol.fuentes.setdefault(k, SEMILLA_FUENTES.get(k, ''))
    for k in metas_nuevas:
        pol.metas[k] = semilla_metas[k]
    conv_nuevas = [k for k in SEMILLA_CONVENCIONES if k not in pol.convenciones]
    for k in conv_nuevas:
        pol.convenciones[k] = SEMILLA_CONVENCIONES[k]
    if not nuevos and not metas_nuevas and not conv_nuevas:
        print('La política ya estaba completa; no se cambió nada.')
    else:
        repo.guardar_cliente(almacen, cliente)
        print(f'Agregados {len(nuevos)} supuestos, {len(metas_nuevas)} metas y '
              f'{len(conv_nuevas)} convenciones. Lo capturado no se tocó.')
    fijar_politica(cliente, almacen)


def sembrar_reglas_costos(cliente: Cliente, almacen, financiadores=None) -> None:
    """Agrega las reglas semilla del Detective que falten, por id, sin pisar
    ninguna que ya exista: si el cliente ya decidió sobre una regla, su
    versión gana.

    ORDEN DE DESPLIEGUE: el campo `reglas_costos` es nuevo en la política. Un
    servidor con código anterior no lo conoce y falla al leer la configuración.
    Esto se corre DESPUÉS de publicar el código que lo trae, nunca antes.
    """
    from detective_costos import validar_reglas, validar_financiadores
    pol = cliente.politica
    tiene = {r.get('id') for r in pol.reglas_costos}
    nuevas = [r for r in SEMILLA_REGLAS_COSTOS if r['id'] not in tiene]
    tiene_f = {f.get('id') for f in pol.contrapartes_financiamiento}
    semilla_f = SEMILLA_CONTRAPARTES_FINANCIAMIENTO + list(financiadores or [])
    nuevas_f = [f for f in semilla_f if f['id'] not in tiene_f]
    validar_reglas(pol.reglas_costos + nuevas)   # falla antes de escribir
    validar_financiadores(pol.contrapartes_financiamiento + nuevas_f)
    if not nuevas and not nuevas_f:
        print('Las reglas de costos ya estaban completas; no se cambió nada.')
        return
    pol.reglas_costos.extend(json.loads(json.dumps(nuevas)))
    pol.contrapartes_financiamiento.extend(json.loads(json.dumps(nuevas_f)))
    repo.guardar_cliente(almacen, cliente)
    print(f'Agregadas {len(nuevas)} reglas de costos y {len(nuevas_f)} contrapartes '
          f'de financiamiento. Las existentes no se tocaron.')


CATEGORIAS_EDITABLES = ('costo_directo', 'gasto_operacion', 'no_recurrente', 'dya',
                        'financiero', 'otros', 'impuestos', 'ingreso')


def cambiar_reglas_costos(almacen, cliente_id: str, cambios):
    """Aplica cambios a las reglas del Detective de costos. Una sola puerta,
    la misma que usará cualquier pantalla.

    Cada cambio es uno de:
      {'op': 'editar', 'id', 'categoria'?, 'confianza'?, 'porque'?}
      {'op': 'cuenta', 'cuenta', 'empresa'?, 'categoria', 'porque'}
          crea o reemplaza una corrección para UNA cuenta (la regla más
          específica que existe), con confianza 'confirmada': la puso el cliente.
      {'op': 'quitar', 'id'}

    Devuelve (aplicados, rechazados, reglas resultantes). Cada cambio se valida
    por separado —también contra el juego COMPLETO de reglas, que tiene que
    seguir siendo válido— y se guardan los que pasan. Escritura con comparación
    de versión, igual que las metas: se lee al escribir y, si alguien escribió
    en medio, se reintenta sobre lo nuevo.

    Lo que cambia aquí se ve en los márgenes en la siguiente actualización de
    datos: el costo por función se calcula con los saldos del ERP, que el
    servidor no tiene.
    """
    from almacen import actualizar_con_reintento
    from detective_costos import validar_reglas, ErrorRegla

    aplicados, rechazados = [], []

    def aplicar(reglas, c, emps):
        reglas = [dict(r) for r in reglas]
        op = c.get('op')
        if op == 'editar':
            r = next((x for x in reglas if x.get('id') == c.get('id')), None)
            if r is None:
                raise ErrorConfiguracion(f'No existe la regla {c.get("id")!r}.')
            antes = {k: r.get(k) for k in ('categoria', 'confianza', 'porque')}
            for k in ('categoria', 'confianza', 'porque'):
                if c.get(k) is not None:
                    r[k] = c[k]
            if r.get('categoria') not in CATEGORIAS_EDITABLES:
                raise ErrorConfiguracion(f'Categoría inválida {r.get("categoria")!r}.')
            despues = {k: r.get(k) for k in antes}
            return reglas, (('cambio', r['id'], antes, despues) if antes != despues else None)
        if op == 'cuenta':
            cuenta = str(c.get('cuenta') or '').strip()
            emp = str(c.get('empresa') or '').strip().upper()
            if not cuenta:
                raise ErrorConfiguracion('Falta el número de cuenta.')
            if emp and emp not in emps:
                raise ErrorConfiguracion(f'No existe la empresa {emp!r}.')
            if c.get('categoria') not in CATEGORIAS_EDITABLES:
                raise ErrorConfiguracion(f'Categoría inválida {c.get("categoria")!r}.')
            if not str(c.get('porque') or '').strip():
                raise ErrorConfiguracion('Una corrección necesita su porqué.')
            rid = f'cuenta-{emp or "todas"}-{cuenta}'
            nueva = {'id': rid, 'cuando': {'cuentas': [cuenta]},
                     'categoria': c['categoria'], 'confianza': 'confirmada',
                     'porque': str(c['porque']).strip()}
            if emp:
                nueva['cuando']['empresas'] = [emp]
            previa = next((x for x in reglas if x.get('id') == rid), None)
            reglas = [x for x in reglas if x.get('id') != rid] + [nueva]
            return reglas, ('cambio' if previa else 'captura', rid, previa, nueva)
        if op == 'quitar':
            r = next((x for x in reglas if x.get('id') == c.get('id')), None)
            if r is None:
                raise ErrorConfiguracion(f'No existe la regla {c.get("id")!r}.')
            return [x for x in reglas if x.get('id') != c.get('id')], \
                ('borrado', r['id'], r, None)
        raise ErrorConfiguracion(f'Operación desconocida {op!r}.')

    def transformar(datos):
        if not datos:
            raise ErrorConfiguracion(f'No existe la configuración del cliente {cliente_id}.')
        aplicados.clear()
        rechazados.clear()
        d = dict(datos)
        pol = dict(d.get('politica') or {})
        emps = {e.get('iniciales') for e in (d.get('empresas') or [])}
        reglas = list(pol.get('reglas_costos') or [])
        for c in cambios or []:
            try:
                nuevas, hecho = aplicar(reglas, c, emps)
                validar_reglas(nuevas)            # el juego completo sigue válido
            except (ErrorConfiguracion, ErrorRegla) as e:
                rechazados.append({'cambio': c, 'motivo': str(e)})
                continue
            reglas = nuevas
            if hecho:
                aplicados.append(hecho)
        pol['reglas_costos'] = reglas
        d['politica'] = pol
        Cliente.de_dict(d)          # que lo escrito siga siendo un cliente válido
        return d

    if cambios:
        actualizar_con_reintento(almacen, f'clientes/{cliente_id}/configuracion.json',
                                 transformar)
    cli = repo.cargar_cliente(almacen, cliente_id)
    return list(aplicados), list(rechazados), list(cli.politica.reglas_costos)


def mostrar_reglas_costos(cliente: Cliente) -> None:
    reglas = cliente.politica.reglas_costos
    if not reglas:
        print('El cliente no tiene reglas de costos: el detective usa solo las de '
              'fábrica, y lo que ellas no reconozcan sale "sin clasificar".')
        return
    for r in reglas:
        print(f"  [{r.get('confianza', '?'):<10}] {r.get('id')}: "
              f"{json.dumps(r.get('cuando'), ensure_ascii=False)} -> {r.get('categoria')}")


# ---------------------------------------------------------------------------
# METAS DEL SEMÁFORO — las reglas viven aquí y solo aquí
# ---------------------------------------------------------------------------
# Las usan la línea de comandos (fijar_politica) y la aplicación del tablero
# (servidor/app.py). Un servidor con su propia copia de las reglas es un
# servidor que un día acepta lo que la línea de comandos rechaza.

# Una meta en porcentaje se guarda como fracción (18% = 0.18). Pasado este
# tope en valor absoluto —1,000%— casi seguro es el error del factor 100:
# alguien escribió 18 donde iba 0.18, o 1800 donde iba 18.
TOPE_META_PCT = 10.0


def validar_meta(clave: str, valor) -> float:
    """El valor de la meta, ya como número, o ErrorConfiguracion con el motivo."""
    if clave not in rf_mod.CATALOGO_KPIS:
        raise ErrorConfiguracion(
            f'No existe el indicador {clave!r}. Una meta sobre un indicador '
            f'inexistente nunca se compara con nada y nadie lo nota.')
    try:
        v = float(valor)
    except (TypeError, ValueError):
        raise ErrorConfiguracion(f'La meta de {clave} no es un número: {valor!r}.')
    if v != v or v in (float('inf'), float('-inf')):
        raise ErrorConfiguracion(f'La meta de {clave} no es un número finito.')
    cat = rf_mod.CATALOGO_KPIS[clave]
    # Porcentajes y puntos porcentuales: los dos se guardan como fracción.
    if cat.get('unidad') in ('%', 'pp') and abs(v) > TOPE_META_PCT:
        raise ErrorConfiguracion(
            f'La meta de {cat.get("nombre", clave)} sería {v * 100:,.0f} '
            f'{cat.get("unidad")}. Las metas en porcentaje se guardan como fracción '
            f'(18% = 0.18); esto parece un error de captura.')
    return v


TODAS_LAS_EMPRESAS = '*'


def cambiar_metas(almacen, cliente_id: str, cambios):
    """Aplica una lista de {entidad, campo, valor | None} a las metas.

    `entidad` son las iniciales de una empresa activa, CLAVE_GRUPO para el
    consolidado, o '*' para TODAS LAS EMPRESAS (no el Grupo): "Todas" escribe
    la misma meta en cada una, y después cualquiera se cambia sola — gana la
    última modificación. `valor` None quita la meta. Por compatibilidad también
    acepta el dict {campo: valor} de antes, que equivale a '*'.

    Devuelve (aplicados, rechazados, metas_por_entidad resultantes). Cada
    cambio se valida por separado y se guardan los que pasan, igual que la hoja
    de captura: un renglón mal escrito no debe tirar el trabajo de los otros.

    SE ESCRIBE SOLO LO QUE CAMBIÓ, CON COMPARACIÓN DE VERSIÓN. No se carga el
    cliente, se modifica y se guarda entero —que es lo que hace guardar_cliente,
    y pisaría lo que otra persona cambió entre medias—: se lee la configuración
    en el momento de escribir, se le cambian estas metas y nada más, y si
    alguien escribió en medio se reintenta sobre lo nuevo.
    """
    from almacen import actualizar_con_reintento

    if isinstance(cambios, dict):
        cambios = [{'entidad': TODAS_LAS_EMPRESAS, 'campo': k, 'valor': v}
                   for k, v in cambios.items()]

    def entidades_validas(datos):
        emps = [e.get('iniciales') for e in (datos.get('empresas') or [])
                if e.get('activa', True)]
        return emps, set(emps) | {CLAVE_GRUPO}

    actual, _ = almacen.leer(f'clientes/{cliente_id}/configuracion.json')
    if not actual:
        raise ErrorConfiguracion(f'No existe la configuración del cliente {cliente_id}.')
    emps, validas = entidades_validas(actual)

    validos, rechazados = [], []
    for c in cambios or []:
        ent, clave, valor = c.get('entidad'), c.get('campo'), c.get('valor')
        try:
            if ent != TODAS_LAS_EMPRESAS and ent not in validas:
                raise ErrorConfiguracion(
                    f'No existe la empresa {ent!r}. Las metas se fijan para '
                    f'{", ".join(emps)}, para el Grupo o para todas.')
            v = None if valor is None else validar_meta(clave, valor)
            for e in (emps if ent == TODAS_LAS_EMPRESAS else [ent]):
                validos.append((e, clave, v))
        except ErrorConfiguracion as e:
            rechazados.append({'campo': clave, 'empresa': ent, 'motivo': str(e)})

    aplicados = []

    def transformar(datos):
        if not datos:
            raise ErrorConfiguracion(f'No existe la configuración del cliente {cliente_id}.')
        aplicados.clear()
        d = dict(datos)
        pol = dict(d.get('politica') or {})
        por_ent = {k: dict(v) for k, v in (pol.get('metas_por_entidad') or {}).items()}
        if not por_ent:
            # LA MIGRACIÓN, en la primera escritura por entidad: la meta común
            # de antes se copia a cada empresa y al Grupo, y se vacía. Hasta
            # aquí todos veían esa meta; desde aquí cada uno tiene la suya, y
            # no queda una regla escondida que alguien deba recordar.
            comun = dict(pol.get('metas') or {})
            emps_act, _ = entidades_validas(d)
            por_ent = {e: dict(comun) for e in emps_act + [CLAVE_GRUPO]}
            pol['metas'] = {}
        for ent, clave, v in validos:
            metas = por_ent.setdefault(ent, {})
            antes = metas.get(clave)
            if v is None:
                if clave in metas:
                    del metas[clave]
                    aplicados.append(('borrado', ent, clave, antes, None))
            elif antes != v:
                metas[clave] = v
                aplicados.append(('cambio' if antes is not None else 'captura',
                                  ent, clave, antes, v))
        pol['metas_por_entidad'] = por_ent
        d['politica'] = pol
        Cliente.de_dict(d)          # que lo escrito siga siendo un cliente válido
        return d

    if validos:
        actualizar_con_reintento(almacen, f'clientes/{cliente_id}/configuracion.json',
                                 transformar)
    cli = repo.cargar_cliente(almacen, cliente_id)
    ents = [e.iniciales for e in cli.empresas if e.activa] + [CLAVE_GRUPO]
    return list(aplicados), rechazados, cli.politica.todas_las_metas(ents)


def fijar_politica(cliente: Cliente, almacen, par: str = None) -> None:
    """Muestra o cambia un supuesto/meta. `par` con forma `metas.dso=50`.

    Sin argumento, solo muestra. Un cliente creado antes de que existiera la
    política queda sin metas, y entonces el tablero no pinta semáforos —
    deliberadamente, porque la alternativa es pintarle las metas de otro. Este
    comando es el que las llena.
    """
    pol = cliente.politica
    if par:
        try:
            ruta, valor = par.split('=', 1)
            grupo, clave = ruta.strip().split('.', 1)
        except ValueError:
            raise ErrorConfiguracion(
                f'Formato esperado: grupo.clave=valor — por ejemplo '
                f'"metas.dso=50" o "supuestos.beta=1.2". Recibido: {par!r}')
        if grupo not in ('metas', 'supuestos'):
            raise ErrorConfiguracion(
                f'Grupo desconocido: {grupo!r}. Solo hay "metas" y "supuestos".')
        if grupo == 'metas':
            # Por el mismo camino que la aplicación: mismas reglas, escritura
            # con comparación de versión y asiento en la bitácora.
            #   metas.dso=50         todas las empresas (no el Grupo)
            #   metas.dso@NCS=50     una empresa
            #   metas.dso@GRUPO=50   el grupo consolidado
            import bitacora_cambios as bc
            clave, _, ent = clave.partition('@')
            ent = ent.strip().upper()
            ent = (CLAVE_GRUPO if ent in ('GRUPO', 'GROUP', CLAVE_GRUPO)
                   else ent or TODAS_LAS_EMPRESAS)
            aplicados, rechazados, metas = cambiar_metas(
                almacen, cliente.id,
                [{'entidad': ent, 'campo': clave, 'valor': validar_meta(clave, valor)}])
            if rechazados:
                raise ErrorConfiguracion(rechazados[0]['motivo'])
            for acto, e, k, de, a in aplicados:
                bc.registrar(almacen, cliente, 'meta', getpass.getuser(),
                             {'campo': k, 'empresa': e, 'de': de, 'a': a,
                              'tipo': acto}, origen='cli')
            cliente.politica = repo.cargar_cliente(almacen, cliente.id).politica
            pol = cliente.politica
        else:
            getattr(pol, grupo)[clave] = float(valor)
            # replace() y no un PoliticaFinanciera(...) nuevo con tres campos:
            # así se construía, y cada cambio por esta vía BORRABA las
            # convenciones (la base de los días de pago) y el vocabulario de
            # rubros, sin aviso. replace() conserva todo y vuelve a validar.
            cliente.politica = dataclasses.replace(pol)
            repo.guardar_cliente(almacen, cliente)
        print(f'{grupo}.{clave} = {valor}')

    print('\n  Supuestos del costo de capital')
    if not pol.supuestos:
        print('    (ninguno — el WACC no se puede calcular sin ellos)')
    for k, v in sorted(pol.supuestos.items()):
        fuente = pol.fuentes.get(k, '')
        print(f'    {k:<18} {v:>10,.4f}   {fuente}')
    print('\n  Convenciones de cálculo')
    if not pol.convenciones:
        print('    (ninguna — se usan las clásicas)')
    for k, v in sorted(pol.convenciones.items()):
        print(f'    {k:<18} {v}')
    # Una columna por empresa y una para el Grupo: cada una tiene sus metas.
    ents = [e.iniciales for e in cliente.empresas if e.activa] + [CLAVE_GRUPO]
    metas = pol.todas_las_metas(ents)
    print('\n  Metas del semáforo' + ('' if pol.metas_por_entidad else
          '  (todavía una sola meta común para todos)'))
    claves = sorted({k for m in metas.values() for k in m})
    if not claves:
        print('    (ninguna — los indicadores se muestran sin color, que es '
              'correcto: no hay contra qué compararlos)')
    else:
        print('    ' + f'{"":<24}' + ''.join(
            f'{("GRUPO" if e == CLAVE_GRUPO else e):>10}' for e in ents))
    for k in claves:
        cat = rf_mod.CATALOGO_KPIS.get(k, {})
        direccion = 'mayor' if cat.get('mayor_mejor') else 'menor'
        celdas = ''.join(f'{metas[e][k]:>10,.4f}' if k in metas[e] else f'{"—":>10}'
                         for e in ents)
        print(f'    {k:<24}{celdas}   {cat.get("unidad","")} · {direccion} es mejor')


def publicar(cliente: Cliente, almacen) -> None:
    """Escribe la configuración sin secretos para que la lea el tablero."""
    datos = repo.configuracion_publicable(cliente)
    ruta = f'{cliente.prefijo_s3()}/configuracion_publica.json'
    _, version = almacen.leer(ruta)
    almacen.escribir(ruta, datos, version)
    print(f'Publicada en {ruta}')
    print(json.dumps(datos, ensure_ascii=False, indent=2)[:700])


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--semilla', action='store_true')
    ap.add_argument('--mostrar', action='store_true')
    ap.add_argument('--retencion', metavar='AÑOS|todo')
    ap.add_argument('--credenciales', metavar='INICIALES')
    ap.add_argument('--importar-renviron', action='store_true')
    ap.add_argument('--agregar-empresa', action='store_true')
    ap.add_argument('--detectar-interco', action='store_true')
    ap.add_argument('--politica', nargs='?', const='', metavar='grupo.clave=valor',
                    help='muestra la política financiera, o cambia un valor: '
                         '--politica metas.dso=50')
    ap.add_argument('--sembrar-politica', action='store_true',
                    help='llena supuestos y metas de arranque en un cliente '
                         'creado antes de que existiera la política')
    ap.add_argument('--reglas-costos', action='store_true',
                    help='muestra las reglas del Detective de costos del cliente')
    ap.add_argument('--sembrar-reglas-costos', action='store_true',
                    help='agrega las reglas semilla del Detective que falten. '
                         'Solo DESPUÉS de publicar el código que las conoce.')
    ap.add_argument('--codigo-ya-publicado', action='store_true',
                    help='confirma que el servidor ya corre código con reglas_costos')
    ap.add_argument('--financiadores', metavar='RUTA.json',
                    help='con --sembrar-reglas-costos: contrapartes de financiamiento '
                         'del cliente (archivo fuera del repositorio)')
    ap.add_argument('--publicar', action='store_true')
    args = ap.parse_args()

    almacen = _almacen()
    if args.semilla:
        sembrar(almacen)
        return

    cliente = repo.cliente_actual(almacen)

    if args.importar_renviron:
        importar_renviron(cliente, almacen)
    elif args.credenciales:
        capturar_credenciales(cliente, almacen, args.credenciales)
    elif args.agregar_empresa:
        agregar_empresa(cliente, almacen)
    elif args.detectar_interco:
        detectar_interco(cliente, almacen)
    elif args.sembrar_politica:
        sembrar_politica(cliente, almacen)
    elif args.reglas_costos:
        mostrar_reglas_costos(cliente)
    elif args.sembrar_reglas_costos:
        if not args.codigo_ya_publicado:
            print('Alto: un servidor con código anterior no conoce reglas_costos y '
                  'fallaría al leer la configuración. Publica primero el código y '
                  'repite con --codigo-ya-publicado.')
            return
        fin = None
        if args.financiadores:
            with open(args.financiadores, encoding='utf-8') as fh:
                fin = json.load(fh)
        sembrar_reglas_costos(cliente, almacen, fin)
    elif args.politica is not None:
        fijar_politica(cliente, almacen, args.politica or None)
    elif args.retencion:
        fijar_retencion(cliente, almacen, args.retencion)
    elif args.publicar:
        publicar(cliente, almacen)
    else:
        mostrar(cliente, almacen)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        main()
    except ErrorConfiguracion as e:
        print(f'\nConfiguración inválida: {e}')
        raise SystemExit(2)
