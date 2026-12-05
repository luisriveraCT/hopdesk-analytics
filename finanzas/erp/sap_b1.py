# -*- coding: utf-8 -*-
"""
===============================================================================
 CONECTOR SAP BUSINESS ONE — Service Layer
===============================================================================
Único conector implementado. Replica el patrón que ya usa HopDesk en
`R/sap_api.R`, con las mismas credenciales y el mismo servidor:

  · Resolución de credenciales en cascada: variables de entorno del proceso ->
    el .Renviron de HopDesk -> archivo .env local. Así no se duplican secretos:
    si ya están configurados para HopDesk, esto los reusa tal cual.
  · Login por sesión (POST /Login con CompanyDB/UserName/Password), sesión
    reutilizada mientras dure la extracción, Logout al final.
  · Paginación OData: el Service Layer corta en 20 filas por default y expone
    la siguiente página en @odata.nextLink. Ignorar eso es el error clásico
    que hace que un catálogo de 800 cuentas "traiga" 20 y nadie lo note.

LO QUE ESTE CONECTOR NO HACE, A PROPÓSITO:
  · No escribe nada en SAP. Todas las llamadas son GET salvo Login/Logout.
  · No inventa clasificaciones. Si una cuenta de SAP no cae en el mapeo de
    clases, se marca como OTRO y se reporta — nunca se acomoda "por parecido"
    para que el Balance cuadre visualmente.
===============================================================================
"""
import os
import sys
import json
import re
import time
from typing import Dict, List, Tuple, Optional

try:
    import requests
    import urllib3
    urllib3.disable_warnings()
except ImportError:
    requests = None

RENVIRON_HOPDESK = r'C:\Users\luisr\Antiguedad_App\.Renviron'

# Empresas del grupo. Ojo con las iniciales: HopDesk usa NRS para Networks
# Realtors, mientras que la base de facturación usa NR. Se mapea aquí para que
# los dos mundos se puedan cruzar sin que nadie tenga que acordarse.
# =============================================================================
# QUÉ EMPRESAS HAY: SALE DE LA CONFIGURACIÓN, NO DE AQUÍ
# =============================================================================
# Hasta el 2026-09-25 este archivo tenía escritas las cinco empresas de Networks
# y sus iniciales. Funcionaba, y era exactamente el tipo de atajo que impide que
# un segundo cliente use esto sin que alguien edite código.
#
# Ahora las empresas, su base de datos en el ERP y sus credenciales salen del
# cliente configurado. Lo único que queda aquí es cómo se habla con SAP.
def _repo():
    import importlib
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ruta = os.path.join(base, 'configuracion')
    if ruta not in sys.path:
        sys.path.insert(0, ruta)
    return importlib.import_module('repositorio')


def cliente_configurado():
    """El cliente sobre el que trabaja esta instalación."""
    repo = _repo()
    return repo.cliente_actual(repo.almacen_por_defecto())


def empresas_con_erp(cliente=None) -> List[str]:
    """Iniciales de las empresas que SÍ se pueden extraer.

    Antes era una lista literal. Ahora son las empresas activas del cliente que
    tienen conexión a un ERP y un identificador dentro de él.
    """
    c = cliente or cliente_configurado()
    return [e.iniciales for e in c.empresas_conectadas() if e.id_en_erp]


def empresas_sin_erp(cliente=None) -> List[str]:
    """Las dadas de alta que todavía no tienen ERP. Se reportan en vez de
    desaparecer del listado: una empresa pendiente que nadie ve es una empresa
    que se olvida."""
    c = cliente or cliente_configurado()
    return [e.iniciales for e in c.empresas_sin_conectar()]


# ---------------------------------------------------------------------------
# Credenciales
# ---------------------------------------------------------------------------
def _leer_renviron(path: str) -> Dict[str, str]:
    env = {}
    if not os.path.isfile(path):
        return env
    with open(path, encoding='utf-8-sig', errors='ignore') as f:
        for linea in f:
            linea = linea.strip()
            if not linea or linea.startswith('#') or '=' not in linea:
                continue
            k, v = linea.split('=', 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def credenciales(iniciales: str) -> Tuple[Dict, Dict, str]:
    """Regresa (config, secretos, fuente).

    PRIMERO LA CONFIGURACIÓN DEL CLIENTE. La empresa dice de qué conexión cuelga
    y cuál es su base de datos en el ERP; la conexión dice la URL y sus
    parámetros; el almacén cifrado da usuario y contraseña. Nada de esto se
    deduce de una convención de nombres.

    Después, y solo si la configuración no lo resuelve, la cascada de variables
    de entorno `SAP_<INICIALES>_*` que se usaba antes. Se conserva para poder
    arrancar en una máquina sin configurar todavía, y porque es de donde salió
    la carga inicial — pero es el respaldo, no la fuente.

    La fuente usada viaja en el tercer valor de retorno a propósito: cuando algo
    falla, la primera pregunta útil es de dónde salieron las credenciales.
    """
    ini = iniciales.upper()
    try:
        cliente = cliente_configurado()
        emp = cliente.empresa(ini)
        cx = cliente.conexion_de(ini) if emp else None
        if emp and cx and emp.id_en_erp:
            from secretos import AlmacenSecretos
            repo = _repo()
            sec = AlmacenSecretos(repo.almacen_por_defecto(), cliente.id)
            datos = sec.leer(f'{cx.id}/{ini}')
            return (
                {'url': str(cx.parametros.get('url', '')).rstrip('/'),
                 'company': emp.id_en_erp,
                 'ssl_verify': bool(cx.parametros.get('ssl_verify', True))},
                {'user': datos['usuario'], 'password': datos['contrasena']},
                'configuracion',
            )
    except Exception as e:
        # No se oculta: si la configuración existe pero está incompleta, hay que
        # enterarse. Se sigue al respaldo para no bloquear una máquina a medio
        # configurar, pero el motivo queda dicho.
        print(f'  aviso: la configuración no resolvió las credenciales de {ini} '
              f'({type(e).__name__}: {str(e)[:90]}); se intenta con el entorno.')

    pre = f'SAP_{ini}_'
    fuentes = [
        ('entorno', dict(os.environ)),
        ('renviron_hopdesk', _leer_renviron(RENVIRON_HOPDESK)),
        ('env_local', _leer_renviron(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))),
    ]
    for nombre, env in fuentes:
        url = env.get(pre + 'URL', '')
        company = env.get(pre + 'COMPANY', '')
        user = env.get(pre + 'USER', '')
        pwd = env.get(pre + 'PASSWORD', '')
        if all([url, company, user, pwd]):
            ssl_raw = str(env.get(pre + 'SSL_VERIFY', 'true')).strip().lower()
            return (
                {'url': url.rstrip('/'), 'company': company,
                 'ssl_verify': ssl_raw not in ('false', '0', 'no', 'f')},
                {'user': user, 'password': pwd},
                nombre,
            )
    raise RuntimeError(
        f'No hay credenciales SAP para {iniciales}. Se buscó SAP_{iniciales.upper()}_URL/'
        f'COMPANY/USER/PASSWORD en el entorno, en {RENVIRON_HOPDESK} y en erp/.env')


# ---------------------------------------------------------------------------
# Sesión
# ---------------------------------------------------------------------------
class SesionSAP:
    """Sesión viva contra una CompanyDB. Usar como context manager para que el
    Logout ocurra aunque truene algo a media extracción."""

    def __init__(self, iniciales: str, timeout: int = 120):
        if requests is None:
            raise RuntimeError('Falta la librería requests: pip install requests')
        self.iniciales = iniciales.upper()
        self.config, self._secretos, self.fuente_credenciales = credenciales(self.iniciales)
        self.timeout = timeout
        self.s = requests.Session()
        self.s.verify = self.config['ssl_verify']
        self.conectado = False

    def __enter__(self):
        self.login()
        return self

    def __exit__(self, *exc):
        self.logout()
        return False

    def login(self):
        r = self.s.post(f'{self.config["url"]}/Login', timeout=self.timeout, json={
            'CompanyDB': self.config['company'],
            'UserName': self._secretos['user'],
            'Password': self._secretos['password'],
        })
        if r.status_code != 200:
            raise RuntimeError(f'Login SAP falló para {self.iniciales}: HTTP {r.status_code} — '
                               f'{_mensaje_error(r)}')
        self.conectado = True

    def logout(self):
        if self.conectado:
            try:
                self.s.post(f'{self.config["url"]}/Logout', timeout=30)
            except Exception:
                pass
            self.conectado = False

    # ────────────────────────────────────────────────────────────────────
    # REINTENTO ANTE CORTES DE RED
    # El servidor corta conexiones a media descarga ("RemoteDisconnected"), y
    # cae en una empresa distinta cada vez. Sin reintento, un solo corte
    # tumbaba el refresco completo. Se reintenta SOLO lo que es de red
    # (conexión, lectura cortada, tiempo de espera): un HTTP de error es una
    # respuesta del servidor —un -3000 es permiso— y reintentarlo esconde el
    # problema. La excepción es 401 (sesión vencida): se vuelve a hacer login.
    # Un GET con $skip es idempotente, así que repetir la página es seguro.
    # ────────────────────────────────────────────────────────────────────
    ESPERAS_REINTENTO = (2, 5, 10)      # segundos antes del 2.º, 3.º y 4.º intento

    def _dormir(self, segundos):
        time.sleep(segundos)

    def _get(self, url: str, params=None, headers=None):
        """GET con reintento ante errores de red y relogin ante 401. El último
        fallo se propaga tal cual: un error final sigue siendo excepción."""
        de_red = (requests.exceptions.ConnectionError, requests.exceptions.Timeout,
                  requests.exceptions.ChunkedEncodingError)
        intentos = len(self.ESPERAS_REINTENTO) + 1
        for n in range(intentos):
            ultimo = n == intentos - 1
            try:
                r = self.s.get(url, params=params, headers=headers, timeout=self.timeout)
            except de_red as e:
                if ultimo:
                    raise
                espera = self.ESPERAS_REINTENTO[n]
                print(f'  [{self.iniciales}] corte de red ({type(e).__name__}); '
                      f'reintento {n + 2}/{intentos} en {espera} s', flush=True)
                self._dormir(espera)
                continue
            if r.status_code == 401 and not ultimo:
                print(f'  [{self.iniciales}] sesión vencida (401); nuevo login y '
                      f'reintento {n + 2}/{intentos}', flush=True)
                self.conectado = False
                try:
                    self.login()
                except de_red:
                    self._dormir(self.ESPERAS_REINTENTO[n])
                continue
            return r

    def contar(self, endpoint: str, filtro: Optional[str] = None) -> Optional[int]:
        """Total autoritativo de filas vía /$count. Se usa para comprobar que
        la descarga trajo TODO — ver la advertencia en get_todo()."""
        try:
            params = {'$filter': filtro} if filtro else None
            r = self._get(f'{self.config["url"]}/{endpoint}/$count', params=params)
            if r.status_code != 200:
                return None
            return int(re.sub(r'[^0-9]', '', r.text.split()[-1]))
        except Exception:
            return None

    def get_por_llave(self, endpoint: str, llave: str, select: List[str],
                      desde: Optional[int] = None, pagina: int = 500) -> List[Dict]:
        """Todas las filas con `llave` > `desde`, pidiendo de a una página
        por LLAVE (`llave gt <último>`, en orden) hasta que una venga VACÍA.

        No depende de /$count —que en JournalEntries de este Service Layer no
        da el total— ni de $skip: una página que llegue corta no detiene la
        descarga, solo la vacía. El control de que llegó al final lo hace quien
        llama, contra `maximo()`."""
        url = f'{self.config["url"]}/{endpoint}'
        headers = {'Prefer': f'odata.maxpagesize={pagina}'}
        filas: List[Dict] = []
        ultimo = -1 if desde is None else int(desde)
        while True:
            r = self._get(url, params={'$select': ','.join(select),
                                       '$filter': f'{llave} gt {ultimo}',
                                       '$orderby': llave, '$top': pagina}, headers=headers)
            if r.status_code != 200:
                raise PermissionError(f'{endpoint}: HTTP {r.status_code} — {_mensaje_error(r)}')
            lote = r.json().get('value', [])
            if not lote:
                return filas
            nums = [int(x[llave]) for x in lote]
            if min(nums) <= ultimo:
                raise RuntimeError(f'{endpoint}: la página después de {ultimo} trajo números '
                                   f'que no son mayores; no se puede seguir por llave.')
            filas.extend(lote)
            ultimo = max(nums)
            if len(filas) > 5_000_000:
                raise RuntimeError(f'{endpoint}: demasiadas filas, posible bucle')

    def maximo(self, endpoint: str, llave: str) -> Optional[int]:
        """El valor más alto de `llave` ($orderby desc, $top 1), o None."""
        r = self._get(f'{self.config["url"]}/{endpoint}',
                      params={'$select': llave, '$orderby': f'{llave} desc', '$top': 1})
        if r.status_code != 200:
            raise PermissionError(f'{endpoint}: HTTP {r.status_code} — {_mensaje_error(r)}')
        v = r.json().get('value', [])
        return int(v[0][llave]) if v else None

    def get_todo(self, endpoint: str, select: Optional[List[str]] = None,
                 filtro: Optional[str] = None, orderby: Optional[str] = None,
                 pagina: int = 500, max_filas: Optional[int] = None,
                 verificar_total: bool = True) -> List[Dict]:
        """GET paginado con $skip explícito, y comprobación contra /$count.

        ────────────────────────────────────────────────────────────────────
        CUIDADO — ESTE SERVIDOR TRUNCA EN SILENCIO
        Comprobado el 2026-09-24 contra el SAP de Networks: este Service Layer
        NO devuelve `@odata.nextLink`. Con `odata.maxpagesize=200` regresa 200
        filas y nada más — sin señal alguna de que faltan datos — cuando
        /$count reporta 337. Un paginador que confíe en nextLink (que es lo
        que dice la documentación de OData) se queda con la primera página y
        entrega un catálogo incompleto sin un solo error.

        Por eso aquí se pagina con $skip a ciegas hasta que una página regrese
        menos filas que el tamaño pedido, y al final se contrasta contra
        /$count. Si no coinciden, se levanta la mano: mejor una excepción que
        un Estado de Resultados al que le faltan pólizas.
        ────────────────────────────────────────────────────────────────────
        """
        base = {}
        if select:
            base['$select'] = ','.join(select)
        if filtro:
            base['$filter'] = filtro
        if orderby:
            base['$orderby'] = orderby

        url = f'{self.config["url"]}/{endpoint}'
        headers = {'Prefer': f'odata.maxpagesize={pagina}'}
        filas: List[Dict] = []
        skip = 0
        while True:
            params = dict(base)
            if skip:
                params['$skip'] = skip
            r = self._get(url, params=params, headers=headers)
            if r.status_code != 200:
                raise PermissionError(f'{endpoint}: HTTP {r.status_code} — {_mensaje_error(r)}')
            lote = r.json().get('value', [])
            filas.extend(lote)
            if max_filas and len(filas) >= max_filas:
                return filas[:max_filas]
            if len(lote) < pagina:
                break                      # última página
            skip += len(lote)
            if skip > 2_000_000:
                raise RuntimeError(f'{endpoint}: demasiadas filas, posible bucle')

        # Comprobación de integridad SOLO en descargas sin filtro, y no en
        # pólizas. Se midió contra este servidor: /$count es correcto sin
        # filtro en el catálogo (ChartOfAccounts -> 337, exacto) y en las
        # facturas, pero con $filter devuelve basura (un mes con 138 pólizas
        # reportó 2), y en JournalEntries TAMPOCO sin filtro: el 4-dic-2026
        # reportó 387 pólizas en una empresa que tiene 221,998. Las pólizas se
        # bajan por llave y se controlan contra el número máximo (ver
        # indice_polizas), no con este conteo.
        if verificar_total and not max_filas and not filtro and endpoint not in SIN_CONTEO:
            total = self.contar(endpoint)
            if total and total > 0 and total != len(filas):
                raise RuntimeError(
                    f'{endpoint}: descarga incompleta — se bajaron {len(filas):,} filas pero '
                    f'el servidor reporta {total:,}. No se continúa con datos parciales.')
        return filas


# Endpoints cuyo /$count NO da el total en este Service Layer (medido).
SIN_CONTEO = {'JournalEntries'}


def _mensaje_error(r) -> str:
    try:
        j = r.json()
        err = j.get('error', {})
        msg = err.get('message')
        if isinstance(msg, dict):
            msg = msg.get('value')
        return f'SAP code={err.get("code")} · {msg}'
    except Exception:
        return (r.text or '')[:200].replace('\n', ' ')


# ---------------------------------------------------------------------------
# Prueba de conexión y permisos (la que usa el registro)
# ---------------------------------------------------------------------------
ENDPOINTS_REQUERIDOS = {
    'ChartOfAccounts': 'catálogo de cuentas — sin esto no hay Balance ni Estado de Resultados',
    'JournalEntries': 'pólizas — de aquí se derivan los saldos por mes',
}
ENDPOINTS_OPCIONALES = {
    'FinancialYears': 'ejercicios fiscales (ayuda a validar periodos)',
    'Invoices': 'facturas AR (control: HopDesk ya las lee)',
    'PurchaseInvoices': 'facturas AP (control)',
    'CashFlowLineItems': 'taxonomía nativa de flujo de efectivo de SAP',
}


def probar_conexion(iniciales: str = 'NG') -> Tuple[bool, str]:
    """Prueba rápida: ¿hay red, login y permisos de lectura contable?"""
    try:
        with SesionSAP(iniciales, timeout=40) as ses:
            faltan = []
            for ep in ENDPOINTS_REQUERIDOS:
                try:
                    ses.get_todo(ep, max_filas=1, pagina=1)
                except PermissionError as e:
                    faltan.append(f'{ep} ({e})')
            if faltan:
                return False, 'Login OK pero sin permiso de lectura en: ' + '; '.join(faltan)
            return True, f'Conexión y permisos contables OK ({iniciales})'
    except Exception as e:
        return False, f'{type(e).__name__}: {e}'


def diagnostico(iniciales: str = 'NG') -> Dict:
    """Radiografía completa de qué se puede leer. Es lo primero que hay que
    correr cuando algo no jala, y lo que hay que mandarle al equipo de SAP
    cuando falte un permiso: dice exactamente qué endpoint y con qué error."""
    salida = {'empresa': iniciales, 'red': None, 'login': None, 'endpoints': {}}
    try:
        ses = SesionSAP(iniciales, timeout=40)
    except Exception as e:
        salida['red'] = f'sin credenciales: {e}'
        return salida
    salida['servidor'] = ses.config['url']
    salida['company_db'] = ses.config['company']
    salida['fuente_credenciales'] = ses.fuente_credenciales
    try:
        ses.login()
        salida['red'] = 'ok'
        salida['login'] = 'ok'
    except Exception as e:
        txt = str(e)
        salida['red'] = 'sin alcance de red (¿falta VPN?)' if 'imeout' in txt or 'Max retries' in txt else 'ok'
        salida['login'] = txt[:300]
        return salida
    try:
        for ep, desc in {**ENDPOINTS_REQUERIDOS, **ENDPOINTS_OPCIONALES}.items():
            try:
                filas = ses.get_todo(ep, max_filas=1, pagina=1)
                salida['endpoints'][ep] = {'ok': True, 'desc': desc,
                                           'campos': list(filas[0].keys())[:8] if filas else []}
            except Exception as e:
                salida['endpoints'][ep] = {'ok': False, 'desc': desc, 'error': str(e)[:220]}
    finally:
        ses.logout()
    return salida


# ---------------------------------------------------------------------------
# Extracción + homologación
# ---------------------------------------------------------------------------
# SAP B1 no guarda "Activo/Pasivo/Capital" como tal: guarda AccountType
# (at_Revenues / at_Expenses / at_Other), que en este servidor sale `at_Other`
# en el 85% de las cuentas, y organiza el Balance por "cajones" (drawers) — que
# son, literalmente, las cuentas raíz del árbol.
#
# La clasificación NO vive aquí: vive en `clasificador_cuentas.py`, que lee el
# árbol del propio ERP y el nombre de cada raíz en español o inglés. Se sacó de
# este archivo a propósito, porque clasificar es contabilidad y no protocolo:
# sap_b1.py debe saber de OData y de nombres de campo, nada más.
#
# El mapeo por prefijo (1→ACTIVO … 6→GASTO) que vivía aquí se ELIMINÓ. Daba los
# resultados correctos en Networks por una coincidencia de numeración, no por
# leer el plan de cuentas: en el árbol real las cuentas 81*/82* (financieras)
# cuelgan del cajón 7 y las 91* (extraordinarias) del cajón 8. Ver el
# encabezado de `clasificador_cuentas.py` para el detalle verificado.
try:
    from . import clasificador_cuentas as clasif
except ImportError:                       # corriendo como script suelto
    import clasificador_cuentas as clasif

# Último informe de clasificación, para que el orquestador lo reporte sin tener
# que reclasificar. Se sobrescribe en cada homologar() de cuentas.
ULTIMO_INFORME_CLASIFICACION = None

# Nombres reales del esquema de ESTE servidor. Ojo: aquí el campo es
# `AccountType` (no `AcctType`, que es como se llama en otras versiones y
# devuelve error -1000), y NO existe `Postable`.
CAMPOS_CUENTAS = ['Code', 'Name', 'ForeignName', 'AccountType', 'FatherAccountKey',
                  'AccountLevel', 'ActiveAccount', 'AcctCurrency',
                  'CashFlowRelevant', 'CashAccount', 'U_Natur']


def homologar(crudo: List[Dict], que: str, empresa: str = '') -> List[Dict]:
    """Traduce la respuesta cruda de SAP a la forma canónica del registro.
    Es la ÚNICA función que conoce los nombres de campo de SAP."""
    if que == 'cuentas':
        # Este servidor no expone `Postable`. Una cuenta es acumulativa (de
        # título) si alguien la tiene como padre — se deduce del árbol, que es
        # más fiable que confiar en un campo que puede no venir.
        padres = {str(c.get('FatherAccountKey') or '').strip()
                  for c in crudo if c.get('FatherAccountKey')}
        salida = []
        for c in crudo:
            codigo = str(c.get('Code', '')).strip()
            natur = (c.get('U_Natur') or '').strip().upper()
            salida.append({
                'codigo': codigo,
                'nombre': (c.get('Name') or '').strip(),
                'nombre_en': (c.get('ForeignName') or '').strip(),
                'clase': 'OTRO',   # la asigna clasificar_catalogo(), abajo:
                                   # necesita el árbol completo, no una cuenta suelta
                'nivel': c.get('AccountLevel'),
                'cuenta_padre': str(c.get('FatherAccountKey') or '').strip(),
                'es_acumulativa': codigo in padres,
                'naturaleza': {'D': 'deudora', 'A': 'acreedora'}.get(natur, ''),
                'moneda': c.get('AcctCurrency') or '',
                'activa': str(c.get('ActiveAccount', '')).lower() in ('tyes', 'y', 'true'),
                'flujo_relevante': str(c.get('CashFlowRelevant', '')).lower() == 'tyes',
                'es_cuenta_efectivo': str(c.get('CashAccount', '')).lower() == 'tyes',
                'empresa': empresa,
                'account_type_sap': c.get('AccountType'),   # se conserva para auditar el mapeo
            })
        # La clasificación necesita el catálogo entero (se resuelve por árbol),
        # así que va aquí y no dentro del bucle.
        global ULTIMO_INFORME_CLASIFICACION
        salida, ULTIMO_INFORME_CLASIFICACION = clasif.clasificar_catalogo(salida, empresa)
        return salida
    raise ValueError(f'homologar(): no sé traducir {que!r}')


# ---------------------------------------------------------------------------
# Facturas (ventas y compras)
# ---------------------------------------------------------------------------
# Campos de CABECERA únicamente. `Invoices` expone 331 campos escalares más las
# líneas anidadas; pedirlo completo para las ~219,000 facturas del grupo sería
# descargar cientos de megabytes para usar doce columnas. Las líneas
# (concepto, flete, servicios) se agregarán como una extracción aparte si se
# necesitan, porque multiplican el volumen por el número de renglones.
CAMPOS_FACTURA = ['DocEntry', 'DocNum', 'DocDate', 'CardCode', 'CardName',
                  'FederalTaxID', 'DocTotal', 'VatSum', 'DocCurrency', 'DocRate',
                  'DocTotalFc', 'VatSumFc', 'DocTotalSys', 'WTAmount', 'WTAmountFC',
                  'CancelStatus', 'Cancelled', 'DocumentStatus',
                  'CreationDate', 'NumAtCard', 'Series']

# CADA IMPORTE EXISTE TRES VECES, UNA POR MONEDA. Así lo define la tabla de
# documentos del SDK (OINV/OPCH, idéntica en todos los documentos de marketing):
#     DocTotal     "Document Total"        en MONEDA LOCAL  (LC)
#     DocTotalFC   "Document Total (FC)"   en MONEDA DEL DOCUMENTO, si no es la local
#     DocTotalSy   "Document Total (SC)"   en MONEDA DE SISTEMA
# y lo mismo VatSum / VatSumFC / VatSumSy. DocRate es cuántas unidades de
# moneda local vale una de la moneda del documento.
#
# Durante un tiempo se extrajo solo DocTotal y DocTotalSys, y el tablero sumaba
# DocTotal de las facturas en USD llamándolo "Total USD": eran pesos. El error
# era de 19 veces y nada lo delataba, porque un monto en la columna equivocada
# se ve idéntico a uno bueno. Lo que lo destapó fue dividir DocTotal entre
# DocRate: salían 775.00, 1,106.00, 2,212.00 — así se ve una tarifa en dólares.
#
# DOCTOTAL ES NETO DE RETENCIONES. Es lo que de verdad se paga o se cobra: el
# subtotal, más el IVA, MENOS el ISR y el IVA retenidos (WTAmount). Por eso la
# base antes de impuestos NO es DocTotal − VatSum: así salía corta justo por lo
# retenido, en 87,697 compras y 8,463 ventas de NCS. Verificado contra la suma
# de las líneas del documento: una compra con líneas por 64,000 trae DocTotal
# 71,680, VatSum 10,240 y WTAmount 2,560 → 71,680 − 10,240 + 2,560 = 64,000.
# La cabecera no tiene un campo de subtotal; se arma con estos tres, que sí
# vienen del ERP, y descontando ya cualquier descuento global del documento.
#
# En este SAP la moneda local y la de sistema son la misma (lo declara
# CompanyService_GetAdminInfo: LocalCurrency = SystemCurrency = MXP, y en los
# 390,983 documentos vigentes DocTotal == DocTotalSys), así que DocTotalSys no aporta
# un tercer dato; se conserva para detectar el día que dejen de coincidir.

# LA CANCELACIÓN TIENE TRES ESTADOS, NO DOS. Verificado en NCS (29,630 ventas):
#     csNo           27,008   factura normal
#     csYes           1,311   factura cancelada
#     csCancellation  1,311   el DOCUMENTO DE CANCELACIÓN que anula a la anterior
# Los dos últimos coinciden en número porque SAP emite un documento de
# cancelación por cada factura cancelada. Y —esto es lo que hace daño— el
# documento de cancelación trae el importe en POSITIVO (se vio uno de
# $1,497,119). Sumar "todas las facturas" cuenta tres veces la misma operación:
# la original, su cancelación y el documento que la cancela.
#
# El campo heredado `Cancelled` solo tiene dos valores y deja el documento de
# cancelación en nulo, que es como se ve "dato faltante" cuando en realidad es
# una tercera categoría perfectamente definida. Se conservan ambos campos: el
# nuevo para decidir, el viejo para poder auditar contra extracciones previas.
CANCEL_STATUS = {'csNo': 'normal', 'csYes': 'cancelada',
                 'csCancellation': 'documento_de_cancelacion'}

ENDPOINT_FACTURA = {'venta': 'Invoices', 'compra': 'PurchaseInvoices'}


def _num(v):
    try:
        return float(v) if v is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def homologar_facturas(crudo: List[Dict], tipo: str, empresa: str = '') -> List[Dict]:
    """Traduce cabeceras de factura a la forma canónica FACTURAS_CANONICO."""
    salida = []
    for d in crudo:
        fecha = (d.get('DocDate') or '')[:10]
        total = _num(d.get('DocTotal'))
        iva = _num(d.get('VatSum'))
        retenido = _num(d.get('WTAmount'))   # ver "DOCTOTAL ES NETO DE RETENCIONES"
        # En un documento en moneda local (DocRate 1), DocTotalFc viene en cero:
        # su importe en la moneda del documento ES el local. Fuera de ese caso
        # se toma DocTotalFc tal cual, aunque venga en cero: caer al importe
        # local sería volver, sin avisar, al error que esto corrige.
        local = _num(d.get('DocRate')) in (0.0, 1.0)
        total_fc = total if local else _num(d.get('DocTotalFc'))
        iva_fc = iva if local else _num(d.get('VatSumFc'))
        salida.append({
            'empresa': empresa,
            'tipo': tipo,
            'folio': d.get('DocNum'),
            'fecha': fecha,
            'anio': int(fecha[:4]) if len(fecha) >= 4 and fecha[:4].isdigit() else None,
            'mes': int(fecha[5:7]) if len(fecha) >= 7 and fecha[5:7].isdigit() else None,
            'contraparte': (d.get('CardName') or '').strip(),
            'contraparte_id': (d.get('CardCode') or '').strip(),
            'rfc': (d.get('FederalTaxID') or '').strip(),
            'subtotal': round(total - iva + retenido, 2),
            'impuestos': round(iva, 2),
            'retenciones': round(retenido, 2),
            'total': round(total, 2),
            'moneda': d.get('DocCurrency') or '',
            'tipo_cambio': _num(d.get('DocRate')) or None,
            'total_moneda': round(total_fc, 2),
            'impuestos_moneda': round(iva_fc, 2),
            'total_sistema': round(_num(d.get('DocTotalSys')), 2),
            # `clase_documento` es el campo con el que se debe filtrar. Solo
            # 'normal' cuenta como venta o compra realizada. Se deriva de
            # `Cancelled` cuando falta `CancelStatus`, para que los archivos
            # extraídos antes de descubrir el campo sigan siendo legibles.
            'clase_documento': CANCEL_STATUS.get(
                d.get('CancelStatus'),
                {'tNO': 'normal', 'tYES': 'cancelada'}.get(
                    d.get('Cancelled'), 'documento_de_cancelacion')),
            'cancelada': d.get('CancelStatus') == 'csYes' or d.get('Cancelled') == 'tYES',
            'serie': d.get('Series'),
            'estatus': d.get('DocumentStatus') or '',
            'referencia': (d.get('NumAtCard') or '').strip(),
            'fecha_registro': (d.get('CreationDate') or '')[:10],
        })
    return salida


def extraer_facturas(ses: SesionSAP, tipo: str = 'venta',
                     desde_anio: Optional[int] = None) -> List[Dict]:
    """Todas las facturas de cabecera de un tipo, en forma canónica.

    Se descarga SIN filtro de fecha aunque se pida `desde_anio`, y se filtra
    después en memoria. No es descuido: en este Service Layer el filtrado por
    fecha combinado con paginación es justo donde ya aparecieron truncamientos
    silenciosos, y el volumen por empresa (la mayor tiene 181,000 cabeceras)
    es perfectamente manejable. Se prefiere bajar de más y verificar contra
    `/$count`, que sin filtro sí es fiable, a bajar de menos sin enterarse.
    """
    endpoint = ENDPOINT_FACTURA.get(tipo)
    if not endpoint:
        raise ValueError(f'tipo de factura desconocido: {tipo!r}')
    crudo = ses.get_todo(endpoint, select=CAMPOS_FACTURA)
    filas = homologar_facturas(crudo, tipo, ses.iniciales)
    if desde_anio:
        filas = [f for f in filas if f['anio'] and f['anio'] >= desde_anio]
    return filas


def extraer_catalogo_cuentas(ses: SesionSAP) -> List[Dict]:
    crudo = ses.get_todo('ChartOfAccounts', select=CAMPOS_CUENTAS, orderby='Code')
    return homologar(crudo, 'cuentas', empresa=ses.iniciales)


# =============================================================================
# EL CIERRE Y LA REAPERTURA SE EXCLUYEN, Y ES LO QUE HACE QUE EL BALANCE EXISTA
# =============================================================================
# SAP no cierra solo las cuentas de resultados contra el capital: hace un cierre
# TOTAL que deja en cero **también las cuentas de balance**, y las reabre en
# enero. Verificado en NG: la cuenta de banco cierra noviembre en 259,756.93, en
# diciembre recibe un haber de 289,023.16 que la deja exactamente en cero, y
# enero la reabre.
#
# Si esas pólizas se suman como cualquier otra, el Balance de diciembre da CERO
# en todas las cuentas — y lo peor es que cuadra: 0 = 0 + 0 + 0 cumple la
# identidad contable a la perfección, así que ninguna verificación protesta.
# Durante un tiempo esto pasó desapercibido en todos los diciembres de las cinco
# empresas.
#
# SAP las marca con `OriginalJournal`, así que no hay que adivinar por fecha ni
# por memo:
#     ttClosingBalance  → el asiento de cierre (diciembre)
#     ttOpeningBalance  → el de reapertura (enero; 40 asientos en NG 2026)
#
# Se excluyen LAS DOS, no solo la de cierre. Son un par que se anula: la primera
# pone en cero y la segunda restaura. Quitando ambas, el libro queda continuo y
# los saldos cruzan el fin de año como debe ser. Quitar solo una descuadraría
# el ejercicio siguiente por el monto completo del balance.
#
# Un mes normal no trae ninguna de las dos (noviembre 2025: 94 asientos, cero
# de cierre), así que el filtro no le quita nada a los meses ordinarios.
ASIENTOS_DE_CIERRE = {'ttClosingBalance', 'ttOpeningBalance'}


def _acumular_polizas(pol) -> Tuple[Dict[str, Dict], List[int]]:
    """(movimientos por cuenta, números de póliza) de una lista de pólizas.
    Los números incluyen las de cierre y reapertura —están en SAP y en el
    índice—; sus importes no se suman (ver ASIENTOS_DE_CIERRE)."""
    from collections import defaultdict
    acum = defaultdict(lambda: {'debe': 0.0, 'haber': 0.0, 'n_asientos': 0})
    numeros = []
    for p in pol:
        if p.get('JdtNum') is not None:
            numeros.append(int(p['JdtNum']))
        if p.get('OriginalJournal') in ASIENTOS_DE_CIERRE:
            continue
        for l in (p.get('JournalEntryLines') or []):
            cta = str(l.get('AccountCode', '')).strip()
            if not cta:
                continue
            acum[cta]['debe'] += float(l.get('Debit') or 0)
            acum[cta]['haber'] += float(l.get('Credit') or 0)
            acum[cta]['n_asientos'] += 1
    return dict(acum), sorted(numeros)


def polizas_mes(ses: SesionSAP, anio: int, mes: int) -> Tuple[Dict[str, Dict], List[int]]:
    """(movimientos por cuenta, números de póliza) de UN mes.

    Unidad mínima de trabajo de la extracción. Se hace mes por mes a
    propósito: son seis años por cinco empresas, y bajar un año entero de
    pólizas con sus líneas anidadas en una sola llamada es justo la forma de
    provocar un timeout a media descarga y perder todo el avance.
    """
    ultimo_dia = [31, 29 if (anio % 4 == 0 and (anio % 100 != 0 or anio % 400 == 0)) else 28,
                  31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mes - 1]
    filtro = (f"ReferenceDate ge '{anio}-{mes:02d}-01' and "
              f"ReferenceDate le '{anio}-{mes:02d}-{ultimo_dia}'")
    pol = ses.get_todo('JournalEntries', filtro=filtro,
                       select=['ReferenceDate', 'JdtNum', 'OriginalJournal',
                               'JournalEntryLines'])
    return _acumular_polizas(pol)


def extraer_movimientos_mes(ses: SesionSAP, anio: int, mes: int) -> Dict[str, Dict]:
    """Movimientos (debe/haber) por cuenta de UN mes (ver polizas_mes)."""
    return polizas_mes(ses, anio, mes)[0]


# =============================================================================
# CUALQUIER MES PUEDE CAMBIAR: EL ÍNDICE DE PÓLIZAS
# =============================================================================
# Contabilidad registra y corrige meses pasados todo el tiempo (se midió en
# diciembre de 2026: facturas capturadas el día 3 con fecha de enero a agosto).
# Antes cada mes se bajaba UNA vez y se reusaba para siempre, así que lo que
# llegaba después nunca entraba, y ningún cuadre lo veía: el balance y los
# resultados salen de las mismas pólizas.
#
# En cada corrida se baja el ÍNDICE de todas las pólizas —solo número y
# fecha, sin importes—, que es barato. Se baja POR LLAVE (número mayor al
# último visto) hasta una página vacía, y se controla sin /$count —que en
# pólizas no da el total en este Service Layer—: el último número tiene que
# ser el máximo que reporta SAP, sin repetidos, y ningún número que ya estaba
# puede faltar. Un mes cuyo conjunto de pólizas no sea el que tiene la caché
# se vuelve a bajar.
# Una póliza contabilizada no cambia de importe en SAP: se cancela con otra.
# Por eso el conjunto de números basta para saber si el mes cambió.
#
# Y lo que se baja se verifica contra el índice: si el mes trae menos pólizas
# de las que el índice dice, una página se truncó y no se sigue.
def _controlar(ses: SesionSAP, nums: List[int], piso: int = 0) -> int:
    """Que lo bajado por llave llegue hasta el número máximo de SAP y no traiga
    repetidos. Devuelve el máximo."""
    if len(set(nums)) != len(nums):
        raise RuntimeError('índice de pólizas: vinieron números repetidos; no se sigue.')
    maximo = ses.maximo('JournalEntries', 'JdtNum')
    tope = max(nums) if nums else piso
    if maximo is not None and tope != maximo:
        raise RuntimeError(f'índice de pólizas: se llegó al número {tope:,} pero el último de '
                           f'SAP es {maximo:,}; la descarga se cortó. No se sigue.')
    return tope


def indice_polizas(ses: SesionSAP, previo: Optional[Dict[str, List[int]]] = None
                   ) -> Dict[str, List[int]]:
    """{'AAAA-MM': [números de póliza]} de TODAS las pólizas de la empresa.

    Por llave hasta una página vacía, con dos controles independientes del
    conteo: el último número es el máximo de SAP, y ningún número del índice
    anterior falta (una póliza contabilizada no se borra en SAP: si falta, la
    página vino incompleta). Ante un faltante se intenta una vez más."""
    from collections import defaultdict
    vistos_antes = {n for v in (previo or {}).values() for n in v}
    for intento in (1, 2):
        filas = ses.get_por_llave('JournalEntries', 'JdtNum', ['JdtNum', 'ReferenceDate'])
        nums = [int(p['JdtNum']) for p in filas]
        _controlar(ses, nums)
        faltan = sorted(vistos_antes - set(nums))
        if not faltan:
            break
        if intento == 2:
            raise RuntimeError(
                f'índice de pólizas: {len(faltan):,} número(s) que ya estaban ya no aparecen '
                f'(p. ej. {", ".join(str(x) for x in faltan[:5])}). En SAP una póliza no se '
                f'borra: o la descarga vino incompleta o algo cambió en SAP. No se sigue.')
    idx = defaultdict(list)
    for p in filas:
        idx[(p.get('ReferenceDate') or '')[:7]].append(int(p['JdtNum']))
    return {k: sorted(v) for k, v in idx.items()}


# EL ÍNDICE COMPLETO ES CARO; LO NUEVO ES BARATO. Una empresa grande tiene
# cientos de miles de pólizas. Pero en SAP una póliza contabilizada no cambia
# ni se borra: cualquier cambio, aunque sea de un mes de hace años, entra como
# una póliza NUEVA con número (JdtNum) mayor que todas las anteriores. Así que
# basta pedir las pólizas con número mayor al último visto. Y para no confiar
# a ciegas en eso, lo nuevo se controla contra el número máximo de SAP, y una
# vez por semana se baja el índice completo, que además comprueba que no falte
# ningún número de los ya vistos.
DIAS_INDICE_COMPLETO = 7


def indice_actualizado(ses: SesionSAP, estado: Optional[Dict], hoy_fecha=None,
                       dias_completo: int = DIAS_INDICE_COMPLETO) -> Tuple[Dict, str]:
    """(estado nuevo del índice, cómo se obtuvo).

    estado = {'por_mes': {'AAAA-MM': [JdtNum]}, 'max_jdt', 'total', 'completo_en'}.
    Cómo: 'completo (primera vez)' | 'completo (semanal)' | 'incremental'."""
    import datetime as _dt
    hoy_fecha = hoy_fecha or _dt.date.today()

    def completo(motivo):
        por_mes = indice_polizas(ses, (estado or {}).get('por_mes'))
        todos = [n for v in por_mes.values() for n in v]
        return ({'por_mes': por_mes, 'max_jdt': max(todos) if todos else 0,
                 'total': len(todos), 'completo_en': hoy_fecha.isoformat()},
                f'completo ({motivo})')

    if not estado or 'por_mes' not in estado:
        return completo('primera vez')
    if (hoy_fecha - _dt.date.fromisoformat(estado['completo_en'])).days >= dias_completo:
        return completo('semanal')
    nuevas = ses.get_por_llave('JournalEntries', 'JdtNum', ['JdtNum', 'ReferenceDate'],
                               desde=int(estado['max_jdt']))
    _controlar(ses, [int(p['JdtNum']) for p in nuevas], int(estado['max_jdt']))
    total = estado['total'] + len(nuevas)
    por_mes = {k: list(v) for k, v in estado['por_mes'].items()}
    for p in nuevas:
        por_mes.setdefault((p.get('ReferenceDate') or '')[:7], []).append(int(p['JdtNum']))
    por_mes = {k: sorted(v) for k, v in por_mes.items()}
    maximo = max([estado['max_jdt']] + [int(p['JdtNum']) for p in nuevas])
    return ({'por_mes': por_mes, 'max_jdt': maximo, 'total': total,
             'completo_en': estado['completo_en']}, 'incremental')


def _cambios_por_cuenta(antes: Dict[str, Dict], despues: Dict[str, Dict]) -> List[List]:
    """[[cuenta, Δdebe, Δhaber]] de las cuentas que cambiaron, la mayor primero."""
    out = []
    for cta in set(antes) | set(despues):
        a, d = antes.get(cta, {}), despues.get(cta, {})
        dd = round((d.get('debe') or 0) - (a.get('debe') or 0), 2)
        dh = round((d.get('haber') or 0) - (a.get('haber') or 0), 2)
        if abs(dd) >= 0.01 or abs(dh) >= 0.01:
            out.append([cta, dd, dh])
    return sorted(out, key=lambda x: -(abs(x[1]) + abs(x[2])))


def extraer_saldo_apertura(ses: SesionSAP, hasta_anio: int) -> Dict[str, Dict]:
    """Saldo acumulado de cada cuenta ANTES del 1-ene-<hasta_anio>.

    POR QUÉ ES INDISPENSABLE: un Balance General es una posición acumulada
    desde que nació la empresa, no desde la fecha en que se nos ocurrió
    empezar a extraer. Si se arranca en 2020 sin traer lo anterior, el
    Capital Contable sale en cero (el capital social se registró años antes),
    el Activo solo refleja el movimiento del periodo, y el Balance no cuadra
    por exactamente el monto que falta. El Estado de Resultados no sufre esto
    porque es un flujo del mes, pero el Balance sí.
    """
    return polizas_apertura(ses, hasta_anio)[0]


def polizas_apertura(ses: SesionSAP, hasta_anio: int) -> Tuple[Dict[str, Dict], List[int]]:
    """(saldo acumulado por cuenta antes del 1-ene-<hasta_anio>, números de
    póliza). Mismo criterio que los meses, y aquí importa más: el rango corta
    justo en un 1 de enero, o sea entre un asiento de cierre y su reapertura.
    Incluirlos dejaría el saldo de apertura en cero —el cierre ya ocurrió, la
    reapertura todavía no— y el Balance arrancaría sin capital ni activo fijo."""
    filtro = f"ReferenceDate lt '{hasta_anio}-01-01'"
    pol = ses.get_todo('JournalEntries', filtro=filtro,
                       select=['ReferenceDate', 'JdtNum', 'OriginalJournal', 'JournalEntryLines'])
    return _acumular_polizas(pol)


def comparar_con_saldo_actual(ses: SesionSAP, cuentas: List[Dict],
                              saldos: List[Dict]) -> Dict:
    """COMPLETITUD CON UNA FUENTE QUE NO SON NUESTRAS PÓLIZAS.

    El balance y los resultados se arman sumando las mismas pólizas, así que
    sus cuadres no ven una póliza que falte. `ChartOfAccounts.CurrentBalance`
    lo calcula SAP por su cuenta: es el saldo de HOY de cada cuenta. Se compara
    contra nuestro último saldo acumulado, solo en cuentas de ACTIVO y PASIVO
    (las de resultados y capital no sirven: el cierre anual de SAP las lleva al
    capital y aquí no se cierran).

    El signo de SAP no se supone: se prueba con las dos convenciones y se usa
    la que coincide en más cuentas. Las pólizas con fecha futura (después del
    mes en curso) están en el saldo de SAP y no en el nuestro: si hay
    diferencias, el informe dice cuántas pólizas futuras hay.
    """
    try:
        crudo = ses.get_todo('ChartOfAccounts', select=['Code', 'CurrentBalance'])
    except Exception as e:                                   # noqa: BLE001
        return {'disponible': False, 'error': str(e)[:200]}
    sap = {str(c.get('Code')).strip(): float(c.get('CurrentBalance') or 0) for c in crudo}
    clase = {c['codigo']: c.get('clase') for c in cuentas}
    ultimo = {}
    for s in saldos:
        k = s['codigo']
        if k not in ultimo or (s['anio'], s['mes']) > (ultimo[k]['anio'], ultimo[k]['mes']):
            ultimo[k] = s
    pares = [(k, round(ultimo[k]['saldo_final'], 2) if k in ultimo else 0.0, round(v, 2))
             for k, v in sap.items() if clase.get(k) in ('ACTIVO', 'PASIVO')]
    igual = sum(1 for _, n, v in pares if abs(n - v) <= 1)
    contrario = sum(1 for _, n, v in pares if abs(n + v) <= 1)
    signo = -1 if contrario > igual else 1
    difieren = [[k, n, v] for k, n, v in pares if abs(n - signo * v) > 1]
    return {'disponible': True, 'cuentas_revisadas': len(pares), 'signo_sap': signo,
            'difieren': sorted(difieren, key=lambda x: -abs(x[1] - signo * x[2]))}


def extraer_saldos_por_mes(ses: SesionSAP, desde_anio: int = 2020,
                           cache_dir: Optional[str] = None,
                           progreso=None, con_apertura: bool = True,
                           meses_siempre: int = 2, informe: Optional[Dict] = None,
                           hoy: Optional[Tuple[int, int]] = None,
                           hoy_fecha=None) -> List[Dict]:
    """Saldos mensuales por cuenta, desde 'desde_anio' hasta hoy.

    POR QUÉ SE DERIVAN Y NO SE PIDEN: el Service Layer no expone balanza de
    comprobación. El único saldo disponible, `ChartOfAccounts.CurrentBalance`,
    es el de HOY — inútil para una serie histórica. Sumar las líneas de las
    pólizas es la única fuente fiel, y además queda auditable: cada saldo se
    puede rastrear hasta sus asientos.

    CACHÉ QUE SE VERIFICA, NO QUE SE CREE: cada mes ya bajado se guarda en
    disco junto con los números de sus pólizas. En cada corrida se baja el
    índice de pólizas de SAP (ver indice_polizas) y solo se reusa el mes cuyo
    conjunto de pólizas no cambió; los `meses_siempre` más recientes se bajan
    siempre. Sigue siendo reanudable: si se cae la red en el mes 40 de 70, lo
    ya bajado y verificado se reusa.

    `informe` (opcional) se llena con lo que pasó: meses reusados, bajados y
    por qué, y los que cambiaron en SAP con sus cuentas y montos.
    El índice se actualiza con lo nuevo (ver indice_actualizado); el completo
    se baja la primera vez, cada semana o si el conteo no cuadra.

    `hoy` = (año, mes) y `hoy_fecha` = fecha, solo para pruebas.
    """
    import json
    from collections import defaultdict

    a_hoy, m_hoy = hoy or (time.localtime().tm_year, time.localtime().tm_mon)
    meses = [(a, m) for a in range(desde_anio, a_hoy + 1)
             for m in range(1, 13)
             if not (a == a_hoy and m > m_hoy)]
    recientes = set(meses[-meses_siempre:]) if meses_siempre else set()
    inf = informe if informe is not None else {}
    inf.update({'reusados': 0, 'bajados': [], 'cambios': [], 'polizas_futuras': 0,
                'polizas_indice': 0, 'indice': ''})

    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
    ruta_estado = (os.path.join(cache_dir, f'indice_{ses.iniciales}.json')
                   if cache_dir else None)
    estado_previo = None
    if ruta_estado and os.path.isfile(ruta_estado):
        with open(ruta_estado, encoding='utf-8') as f:
            estado_previo = json.load(f)
    estado, inf['indice'] = indice_actualizado(ses, estado_previo, hoy_fecha)
    indice = estado['por_mes']
    inf['polizas_indice'] = sum(len(v) for v in indice.values())
    inf['polizas_futuras'] = sum(len(v) for k, v in indice.items()
                                 if k > f'{a_hoy:04d}-{m_hoy:02d}')

    def _leer(ruta):
        if ruta and os.path.isfile(ruta):
            with open(ruta, encoding='utf-8') as f:
                return json.load(f)
        return None

    def _escribir(ruta, datos):
        if ruta:
            with open(ruta, 'w', encoding='utf-8') as f:
                json.dump(datos, f)

    def _traer(etiqueta, esperado, bajar, previo, previo_idx, es_reciente):
        """Baja, verifica contra el índice (un reintento) y anota el cambio."""
        datos, numeros = bajar()
        if numeros != esperado:
            datos, numeros = bajar()
        if numeros != esperado:
            raise RuntimeError(
                f'{ses.iniciales} {etiqueta}: se bajaron {len(numeros):,} pólizas y el índice '
                f'de SAP dice {len(esperado):,}. Una página se truncó; no se continúa con '
                f'datos parciales.')
        motivo = ('nuevo' if previo is None else
                  'sin índice en caché' if previo_idx is None else
                  'cambió en SAP' if previo_idx != esperado else 'reciente')
        inf['bajados'].append([etiqueta, motivo])
        if previo is not None:
            cuentas = _cambios_por_cuenta(previo, datos)
            if cuentas:
                inf['cambios'].append({
                    'periodo': etiqueta, 'motivo': motivo,
                    'polizas_nuevas': len(set(esperado) - set(previo_idx or [])),
                    'polizas_quitadas': len(set(previo_idx or []) - set(esperado)),
                    'delta_debe': round(sum(c[1] for c in cuentas), 2),
                    'delta_haber': round(sum(c[2] for c in cuentas), 2),
                    'cuentas': cuentas})
        return datos, numeros

    movimientos = {}    # (anio, mes) -> {cuenta: {debe, haber}}
    for i, (a, m) in enumerate(meses, start=1):
        etiqueta = f'{a:04d}-{m:02d}'
        ruta = os.path.join(cache_dir, f'mov_{ses.iniciales}_{a}{m:02d}.json') if cache_dir else None
        ruta_idx = os.path.join(cache_dir, f'idx_{ses.iniciales}_{a}{m:02d}.json') if cache_dir else None
        previo, previo_idx = _leer(ruta), _leer(ruta_idx)
        esperado = indice.get(etiqueta, [])
        reciente = (a, m) in recientes
        if previo is not None and previo_idx == esperado and not reciente:
            movimientos[(a, m)] = previo
            inf['reusados'] += 1
            if progreso:
                progreso(i, len(meses), a, m, len(previo), True)
            continue
        datos, numeros = _traer(etiqueta, esperado, lambda: polizas_mes(ses, a, m),
                                previo, previo_idx, reciente)
        movimientos[(a, m)] = datos
        _escribir(ruta, datos)
        _escribir(ruta_idx, numeros)
        if progreso:
            progreso(i, len(meses), a, m, len(datos), False)

    # Saldo de apertura: todo lo registrado ANTES del periodo extraído.
    # También se verifica: una corrección a un año viejo cambia la apertura.
    apertura = {}
    if con_apertura:
        ruta_ap = (os.path.join(cache_dir, f'apertura_{ses.iniciales}_{desde_anio}.json')
                   if cache_dir else None)
        ruta_ap_idx = (os.path.join(cache_dir, f'apertura_idx_{ses.iniciales}_{desde_anio}.json')
                       if cache_dir else None)
        esperado_ap = sorted(n for k, v in indice.items() if k < f'{desde_anio:04d}-01'
                             for n in v)
        previo, previo_idx = _leer(ruta_ap), _leer(ruta_ap_idx)
        if previo is not None and previo_idx == esperado_ap:
            apertura = previo
        else:
            apertura, numeros = _traer(f'apertura<{desde_anio}', esperado_ap,
                                       lambda: polizas_apertura(ses, desde_anio),
                                       previo, previo_idx, False)
            _escribir(ruta_ap, apertura)
            _escribir(ruta_ap_idx, numeros)

    # El estado del índice se guarda AL FINAL: si la corrida se cae a la
    # mitad, la siguiente vuelve a partir del índice anterior y no se salta
    # los meses que no alcanzó a bajar.
    if ruta_estado:
        with open(ruta_estado, 'w', encoding='utf-8') as f:
            json.dump(estado, f)

    # Saldo acumulado por cuenta a lo largo del tiempo.
    # Se recorre en orden cronológico ESTRICTO y arrastrando el saldo, porque
    # el saldo final de un mes es el inicial del siguiente — si se calculara
    # cada mes por separado, el Balance solo reflejaría el movimiento del mes
    # y no la posición acumulada, que es justo lo que un Balance debe mostrar.
    por_cuenta = defaultdict(dict)
    for (a, m), datos in movimientos.items():
        for cta, v in datos.items():
            por_cuenta[cta][(a, m)] = v

    # Las cuentas que solo tienen saldo de apertura (capital social, activos
    # fijos viejos) no aparecen en ningún mes del periodo, pero SÍ van en el
    # Balance. Si no se agregan aquí, se pierden.
    for cta in apertura:
        por_cuenta.setdefault(cta, {})

    filas = []
    for cta, meses_cta in por_cuenta.items():
        ap = apertura.get(cta)
        saldo = (ap['debe'] - ap['haber']) if ap else 0.0
        if ap:
            filas.append({
                'codigo': cta, 'anio': desde_anio - 1, 'mes': 12,
                'saldo_inicial': 0.0,
                'debe': round(ap['debe'], 2), 'haber': round(ap['haber'], 2),
                'saldo_final': round(saldo, 2),
                'n_asientos': ap.get('n_asientos', 0),
                'empresa': ses.iniciales,
                'es_apertura': True,
            })
        for (a, m) in sorted(meses_cta.keys()):
            v = meses_cta[(a, m)]
            inicial = saldo
            saldo = saldo + v['debe'] - v['haber']
            filas.append({
                'codigo': cta, 'anio': a, 'mes': m,
                'saldo_inicial': round(inicial, 2),
                'debe': round(v['debe'], 2), 'haber': round(v['haber'], 2),
                'saldo_final': round(saldo, 2),
                'n_asientos': v.get('n_asientos', 0),
                'empresa': ses.iniciales,
            })
    filas.sort(key=lambda f: (f['codigo'], f['anio'], f['mes']))
    return filas
