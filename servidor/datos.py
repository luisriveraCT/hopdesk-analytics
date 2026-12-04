# -*- coding: utf-8 -*-
"""
===============================================================================
 LOS DATOS DEL TABLERO, ENTREGADOS POR LA APP (no por un bucket público)
===============================================================================
El tablero pide sus archivos pesados —las facturas por año, y las fuentes y
librerías— con rutas RELATIVAS (`datos/rows-2026.json`). Antes los pedía
directo al prefijo `data/` del bucket, que por eso tenía que ser de lectura
pública: con las URLs, cualquiera podía bajar la facturación completa.

Ahora la app los lee de S3 con SUS credenciales y los entrega. El bucket puede
ser privado y el enlace de la app sigue funcionando igual para quien lo tenga
(el equipo de Contabilidad lo usa sin cuentas). Sirve igual detrás de Connect
Cloud que detrás del proxy de un servidor propio: la app solo ve rutas
relativas.

QUÉ SE PUEDE PEDIR
------------------
Solo lo que el tablero usa, con una lista permitida que no admite rutas
arbitrarias: `rows-AAAA.json`, `compra/rows-AAAA.json` y los estáticos
`estaticos/lib/*.js` y `estaticos/fuentes/*.woff2`. Nada con `..`, nada de
otro prefijo del bucket (la configuración, las entradas manuales y los
secretos viven en el mismo bucket, bajo `config/`). Lo demás es 404 y queda
en el registro.

RÁPIDO
------
Cada archivo se guarda en memoria con su ETag y se vuelve a preguntar a S3
(un HEAD) como mucho cada TTL segundos. El navegador recibe ETag y
Cache-Control: las facturas se revalidan cada 5 minutos (304 si no cambiaron)
y los estáticos, que no cambian, se guardan un día.
===============================================================================
"""
import re
import sys
import threading
import time
from typing import Dict, Optional, Tuple

PREFIJO = 'data/'
_PERMITIDAS = re.compile(
    r'(?:compra/)?rows-\d{4}\.json'
    r'|estaticos/lib/[A-Za-z0-9][A-Za-z0-9._-]*\.js'
    r'|estaticos/fuentes/[A-Za-z0-9][A-Za-z0-9._-]*\.woff2')
TIPOS = {'.json': 'application/json', '.js': 'application/javascript',
         '.woff2': 'font/woff2'}
CACHE_CONTROL = {'.json': 'private, max-age=300',
                 '.js': 'private, max-age=86400',
                 '.woff2': 'private, max-age=86400'}
TTL = 60.0


def llave_permitida(ruta) -> Optional[str]:
    """La llave de S3 para `ruta`, o None si no está permitida."""
    if not isinstance(ruta, str) or '..' in ruta or '\\' in ruta:
        return None
    if not _PERMITIDAS.fullmatch(ruta):
        return None
    return PREFIJO + ruta


def _extension(llave: str) -> str:
    return llave[llave.rfind('.'):]


class Fuente:
    """Lee de S3 y guarda en memoria con su ETag. `cliente()` devuelve
    (cliente boto3, bucket) o (None, None) si no hay almacén en S3."""

    def __init__(self, cliente, ttl: float = TTL, reloj=time.monotonic):
        self._cliente = cliente
        self._ttl = ttl
        self._reloj = reloj
        self._cache: Dict[str, dict] = {}
        self._candado = threading.Lock()

    def obtener(self, llave: str) -> Optional[Tuple[bytes, str]]:
        """(contenido, etag) o None si la llave no existe."""
        from botocore.exceptions import ClientError
        ahora = self._reloj()
        with self._candado:
            ent = self._cache.get(llave)
            if ent and ahora - ent['revisado'] < self._ttl:
                return ent['datos'], ent['etag']
        s3, bucket = self._cliente()
        if s3 is None:
            return None
        try:
            if ent:
                etag = s3.head_object(Bucket=bucket, Key=llave)['ETag'].strip('"')
                if etag == ent['etag']:
                    with self._candado:
                        ent['revisado'] = ahora
                    return ent['datos'], ent['etag']
            r = s3.get_object(Bucket=bucket, Key=llave)
        except ClientError as e:
            if e.response.get('Error', {}).get('Code') in ('NoSuchKey', '404'):
                return None
            raise
        datos, etag = r['Body'].read(), r['ETag'].strip('"')
        with self._candado:
            self._cache[llave] = {'datos': datos, 'etag': etag, 'revisado': ahora}
        return datos, etag


def _cliente_del_almacen():
    """El cliente de S3 y el bucket del almacén de la app (sus credenciales)."""
    import repositorio as repo
    alm = repo.almacen_por_defecto()
    return getattr(alm, 's3', None), getattr(alm, 'bucket', None)


FUENTE = Fuente(_cliente_del_almacen)


async def entregar(request, fuente: Optional[Fuente] = None):
    """La ruta `/datos/{ruta}` de la app."""
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import Response
    fuente = fuente or FUENTE
    ruta = request.path_params.get('ruta', '')
    llave = llave_permitida(ruta)
    if llave is None:
        print(f'datos: ruta no permitida {ruta[:120]!r}', file=sys.stderr, flush=True)
        return Response('No encontrado', status_code=404, media_type='text/plain')
    try:
        r = await run_in_threadpool(fuente.obtener, llave)
    except Exception as e:                                   # noqa: BLE001
        print(f'datos: no se pudo leer {llave} ({type(e).__name__})', file=sys.stderr, flush=True)
        return Response('No disponible', status_code=503, media_type='text/plain')
    if r is None:
        return Response('No encontrado', status_code=404, media_type='text/plain')
    datos, etag = r
    ext = _extension(llave)
    cab = {'ETag': f'"{etag}"', 'Cache-Control': CACHE_CONTROL[ext],
           'X-Content-Type-Options': 'nosniff'}
    if request.headers.get('if-none-match', '').strip() in (f'"{etag}"', etag, f'W/"{etag}"'):
        return Response(status_code=304, headers=cab)
    if request.method == 'HEAD':
        return Response(status_code=200, headers=dict(cab, **{'Content-Length': str(len(datos))}),
                        media_type=TIPOS[ext])
    return Response(datos, status_code=200, headers=cab, media_type=TIPOS[ext])
