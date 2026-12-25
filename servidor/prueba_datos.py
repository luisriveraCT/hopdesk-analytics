"""
Pruebas de los datos entregados por la app (servidor/datos.py) — sin red ni S3 real.

  1. La lista permitida: acepta exactamente lo que el tablero pide y rechaza
     cualquier otra llave (otro prefijo, `..`, rutas absolutas, extensiones
     ajenas). Una llave fuera de data/ nunca llega a S3.
  2. La respuesta: contenido, tipo, ETag y Cache-Control; 304 si el navegador
     ya la tiene; 404 si no existe; 503 si S3 falla.
  3. La caché en memoria: dentro del TTL no pregunta a S3; después, un HEAD
     y solo baja de nuevo si cambió.
  4. La ruta está montada en la app REAL, antes que las de Shiny, y por la
     app completa una llave fuera de data/ da 404 sin tocar S3.

    python servidor/prueba_datos.py
"""
import asyncio
import io
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.modules.setdefault('boto3', None)
for _p in (AQUI, os.path.join(RAIZ, 'finanzas'), os.path.join(RAIZ, 'finanzas', 'configuracion'),
           os.path.join(RAIZ, 'finanzas', 'erp')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
sys.stdout.reconfigure(encoding='utf-8')

import datos                                                    # noqa: E402


class S3Falso:
    def __init__(self, objetos):
        self.objetos = dict(objetos)          # llave -> (bytes, etag)
        self.llamadas = []
        self.falla = False

    def _no_existe(self):
        from botocore.exceptions import ClientError
        return ClientError({'Error': {'Code': 'NoSuchKey'}}, 'GetObject')

    def get_object(self, Bucket, Key):
        self.llamadas.append(('get', Key))
        if self.falla:
            raise RuntimeError('S3 caído')
        if Key not in self.objetos:
            raise self._no_existe()
        b, e = self.objetos[Key]
        return {'Body': io.BytesIO(b), 'ETag': f'"{e}"'}

    def head_object(self, Bucket, Key):
        self.llamadas.append(('head', Key))
        if Key not in self.objetos:
            raise self._no_existe()
        return {'ETag': f'"{self.objetos[Key][1]}"'}


class Reloj:
    t = 0.0

    def __call__(self):
        return self.t


def _peticion(ruta, metodo='GET', etag=None):
    from starlette.requests import Request
    cab = [(b'if-none-match', etag.encode())] if etag else []
    return Request({'type': 'http', 'method': metodo, 'path': f'/datos/{ruta}',
                    'path_params': {'ruta': ruta}, 'headers': cab, 'query_string': b''})


def _fuente(s3, reloj=None):
    return datos.Fuente(lambda: (s3, 'cubeta'), ttl=60.0, reloj=reloj or Reloj())


OBJ = {'data/rows-2026.json': (b'{"n":1}', 'e1'),
       'data/estaticos/fuentes/IBMPlexSans-400-latin.woff2': (b'\x00woff', 'f1')}


# ---------------------------------------------------------------------------
def prueba_lista_permitida():
    bien = ['rows-2026.json', 'compra/rows-2013.json', 'estaticos/lib/exceljs.min.js',
            'estaticos/lib/jspdf.plugin.autotable.min.js',
            'estaticos/fuentes/IBMPlexSans-400-latin.woff2']
    for r in bien:
        assert datos.llave_permitida(r) == 'data/' + r, r
    mal = ['../config/clientes/x/configuracion.json', 'config/clientes/x.json',
           'rows-2026.json/../../config/x', '/rows-2026.json', 'estaticos/../rows-2026.json',
           'estaticos/lib/x.php', 'estaticos/lib/../../config/a.js', 'compra/../rows-2026.json',
           'rows-20266.json', 'data/rows-2026.json', 'tablero/index.html', '', None,
           'estaticos\\lib\\a.js', 'rows-2026.json ', 'venta/rows-2026.json',
           'estaticos/fuentes/.woff2', 'compra/compra/rows-2026.json',
           'estaticos/lib/otro/x.js', 'estaticos/fuentes/sub/a.woff2',
           # La regla es «nada con ..», aunque sin diagonal no pueda salirse.
           'estaticos/lib/jspdf..min.js']
    for r in mal:
        assert datos.llave_permitida(r) is None, r


def prueba_respuestas():
    s3 = S3Falso(OBJ)
    f = _fuente(s3)
    r = asyncio.run(datos.entregar(_peticion('rows-2026.json'), f))
    assert r.status_code == 200 and r.body == b'{"n":1}'
    assert r.headers['content-type'].startswith('application/json')
    assert r.headers['etag'] == '"e1"' and 'max-age=300' in r.headers['cache-control']
    assert r.headers['x-content-type-options'] == 'nosniff'
    r = asyncio.run(datos.entregar(_peticion('estaticos/fuentes/IBMPlexSans-400-latin.woff2'), f))
    assert r.status_code == 200 and r.headers['content-type'] == 'font/woff2'
    assert 'max-age=86400' in r.headers['cache-control']
    # el navegador ya lo tiene
    r = asyncio.run(datos.entregar(_peticion('rows-2026.json', etag='"e1"'), f))
    assert r.status_code == 304 and r.body == b''
    # no permitido: 404 y S3 ni se entera
    antes = len(s3.llamadas)
    for ruta in ('../config/clientes/x/configuracion.json', 'tablero/index.html'):
        r = asyncio.run(datos.entregar(_peticion(ruta), f))
        assert r.status_code == 404, ruta
    assert len(s3.llamadas) == antes, 'una llave no permitida llegó a S3'
    # permitido pero no existe → 404; S3 caído → 503
    assert asyncio.run(datos.entregar(_peticion('rows-1999.json'), f)).status_code == 404
    s3.falla = True
    assert asyncio.run(datos.entregar(_peticion('compra/rows-2014.json'), f)).status_code == 503
    # HEAD: cabeceras sin cuerpo
    s3.falla = False
    r = asyncio.run(datos.entregar(_peticion('rows-2026.json', 'HEAD'), f))
    assert r.status_code == 200 and r.body == b'' and r.headers['content-length'] == '7'


def prueba_cache():
    s3, reloj = S3Falso(OBJ), Reloj()
    f = _fuente(s3, reloj)
    f.obtener('data/rows-2026.json')
    f.obtener('data/rows-2026.json')
    assert s3.llamadas == [('get', 'data/rows-2026.json')], 'dentro del TTL no se pregunta'
    reloj.t = 61
    f.obtener('data/rows-2026.json')
    assert s3.llamadas[-1] == ('head', 'data/rows-2026.json') and len(s3.llamadas) == 2
    s3.objetos['data/rows-2026.json'] = (b'{"n":2}', 'e2')
    reloj.t = 130
    assert f.obtener('data/rows-2026.json') == (b'{"n":2}', 'e2'), 'no vio el cambio'
    assert s3.llamadas[-2:] == [('head', 'data/rows-2026.json'), ('get', 'data/rows-2026.json')]


def _cargar_app():
    import types
    ruta = os.path.join(AQUI, 'app.py')
    fuente = open(ruta, encoding='utf-8').read()
    linea = '_html_actual()      # falla pronto si lo que hay publicado no sirve'
    assert fuente.count(linea) == 1
    mod = types.ModuleType('app')
    mod.__file__ = ruta
    sys.modules['app'] = mod
    exec(compile(fuente.replace(linea, 'pass'), ruta, 'exec'), mod.__dict__)
    return mod


async def _llamar(asgi, ruta):
    mensajes = []

    async def recibir():
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def enviar(m):
        mensajes.append(m)
    await asgi({'type': 'http', 'method': 'GET', 'path': ruta, 'raw_path': ruta.encode(),
                'query_string': b'', 'headers': [], 'root_path': '', 'scheme': 'http',
                'server': ('prueba', 80), 'client': ('c', 1), 'http_version': '1.1',
                'asgi': {'version': '3.0'}}, recibir, enviar)
    inicio = next(m for m in mensajes if m['type'] == 'http.response.start')
    cuerpo = b''.join(m.get('body', b'') for m in mensajes if m['type'] == 'http.response.body')
    return inicio['status'], cuerpo


def prueba_ruta_en_la_app_real():
    app = _cargar_app()
    rutas = app.app.starlette_app.router.routes
    assert getattr(rutas[0], 'path', '') == '/datos/{ruta:path}', 'la ruta no va primero'
    s3 = S3Falso(OBJ)
    original = datos.FUENTE
    datos.FUENTE = _fuente(s3)
    # Aquí se prueba la ruta; la puerta que va delante (sin sesión, 401 sin
    # tocar S3) se prueba en prueba_puerta.py. Se abre como en local.
    st, _ = asyncio.run(_llamar(app.app, '/datos/rows-2026.json'))
    assert st == 401 and not s3.llamadas, 'sin sesión, la puerta debe contestar antes'
    app.app._con_puerta.local = lambda: True
    try:
        st, cuerpo = asyncio.run(_llamar(app.app, '/datos/rows-2026.json'))
        assert st == 200 and cuerpo == b'{"n":1}', (st, cuerpo)
        antes = len(s3.llamadas)
        st, _ = asyncio.run(_llamar(app.app, '/datos/config/clientes/x/configuracion.json'))
        assert st == 404 and len(s3.llamadas) == antes
    finally:
        datos.FUENTE = original


def correr() -> bool:
    casos = [prueba_lista_permitida, prueba_respuestas, prueba_cache, prueba_ruta_en_la_app_real]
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
