"""
Pruebas de la puerta de HDA (servidor/puerta.py y alta_usuario.py) — sin red,
sin S3: el almacén es uno local en una carpeta temporal.

Lo que se prueba, una regla por prueba:
  · contraseñas con scrypt; la llave se crea una vez y nunca se pisa;
  · la cookie: firma, 12 h desde el último uso, 24 h desde la contraseña,
    del futuro, otra llave;
  · cada uso revisa la cuenta: activa, candado, contraseña cambiada, revocada;
  · si el padrón o las revocadas no se pueden leer, NO entra (y una firma
    mala no lee S3);
  · el tope de intentos: 5 fallas, la escalera 30 s · 2 min · 10 min · 30 min,
    sin revisar la contraseña durante la espera, el olvido a las 24 h, el
    máximo de filas y el freno del proceso;
  · por la app REAL (ASGI): sin sesión, `/` es la página de entrada y
    `/datos` da 401 sin tocar S3; el websocket se cierra; Origin; la cookie
    y sus atributos; renovar; salir;
  · el script de cuentas;
  · nada sensible (contraseñas, llave, cookie, nombre tecleado) en el
    registro del servidor ni en la bitácora.

    python servidor/prueba_puerta.py
"""
import asyncio
import contextlib
import io
import os
import shutil
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.modules['boto3'] = None          # nada de S3 en una prueba
for _p in (AQUI, os.path.join(RAIZ, 'finanzas'),
           os.path.join(RAIZ, 'finanzas', 'configuracion'),
           os.path.join(RAIZ, 'finanzas', 'erp')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
sys.stdout.reconfigure(encoding='utf-8')
os.environ.pop('ANALITICA_TABLERO_LOCAL', None)

import puerta                                                   # noqa: E402
import alta_usuario                                             # noqa: E402
from almacen import AlmacenLocal                                # noqa: E402

puerta.SCRYPT_N = 2 ** 14            # el mínimo que acepta revisar_contrasena: pruebas rápidas

CLAVE_LUIS = 'clave-de-prueba-luis-123'
CLAVE_ANA = 'clave-de-prueba-ana-4567'
T0 = 1_900_000_000.0
_STDERR = io.StringIO()
_TEMPS = []


class Reloj:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


class Contador:
    """Un almacén que cuenta lecturas y puede fallar a voluntad."""

    def __init__(self, base):
        self.base = base
        self.lecturas = []
        self.falla = set()

    def leer(self, ruta):
        self.lecturas.append(ruta)
        if ruta in self.falla:
            raise OSError('almacén caído')
        return self.base.leer(ruta)

    def escribir(self, ruta, datos, version_esperada=None):
        if ruta in self.falla:
            raise OSError('almacén caído')
        return self.base.escribir(ruta, datos, version_esperada)

    def version(self, ruta):
        return self.base.version(ruta)

    def listar(self, prefijo):
        return self.base.listar(prefijo)


def _almacen():
    d = tempfile.mkdtemp(prefix='hda_puerta_')
    _TEMPS.append(d)
    return AlmacenLocal(d)


def _montar(reloj=None, cuentas=True):
    """Un almacén con llave y dos cuentas, y una Puerta encima."""
    base = _almacen()
    puerta.crear_llave(base)
    if cuentas:
        puerta.alta(base, 'luis', 'administrador', CLAVE_LUIS, 'c1', ahora=T0 - 100)
        puerta.alta(base, 'ana', 'operador', CLAVE_ANA, 'c1', ahora=T0 - 100)
    alm = Contador(base)
    notas = []
    p = puerta.Puerta(lambda: alm, reloj=reloj or Reloj(), ttl=0,
                      bitacora=lambda acto, autor, det: notas.append((acto, autor, det)))
    return p, alm, notas


# ---------------------------------------------------------------------------
def prueba_contrasenas_y_llave():
    h = puerta.hash_contrasena(CLAVE_LUIS)
    assert h.startswith('scrypt$') and CLAVE_LUIS not in h
    assert puerta.revisar_contrasena(CLAVE_LUIS, h)
    assert not puerta.revisar_contrasena(CLAVE_LUIS + 'x', h)
    assert h != puerta.hash_contrasena(CLAVE_LUIS), 'cada hash lleva su sal'
    for malo in (None, '', 'texto', 'md5$1$2$3$4$5', h.replace('scrypt', 'bcrypt'),
                 'scrypt$2$8$1$AAAA$AAAA'):
        assert not puerta.revisar_contrasena(CLAVE_LUIS, malo), malo
    assert puerta.problema_contrasena('corta')
    assert puerta.problema_contrasena('x' * 300)
    assert puerta.problema_contrasena(CLAVE_LUIS) is None
    alm = _almacen()
    assert puerta.crear_llave(alm) is True
    datos, _ = alm.leer(puerta.RUTA_LLAVE)
    assert puerta.llave_de_datos(datos) is not None
    assert puerta.crear_llave(alm) is False
    assert alm.leer(puerta.RUTA_LLAVE)[0] == datos, 'la llave no se pisa'
    alm2 = _almacen()
    alm2.escribir(puerta.RUTA_LLAVE, {'llave': 'corta'}, None)
    try:
        puerta.crear_llave(alm2)
        raise AssertionError('una llave inválida no se debe pisar en silencio')
    except RuntimeError:
        pass


def prueba_cookie():
    k = b'k' * 32
    t = int(T0)
    c = puerta.firmar(k, {'u': 'luis', 'j': 'a' * 32, 'p': t, 'e': t})
    assert puerta.abrir(k, c, T0)['u'] == 'luis'
    assert puerta.abrir(b'x' * 32, c, T0) is None, 'otra llave'
    cuerpo, firma = c.split('.')
    assert puerta.abrir(k, cuerpo + '.' + firma[:-2] + 'AA', T0) is None, 'firma alterada'
    otro = puerta.firmar(b'x' * 32, {'u': 'ana', 'j': 'a' * 32, 'p': t, 'e': t})
    assert puerta.abrir(k, otro.split('.')[0] + '.' + firma, T0) is None
    assert puerta.abrir(k, c, T0 + puerta.DESLIZANTE_S + 1) is None, 'deslizante'
    viejo = puerta.firmar(k, {'u': 'luis', 'j': 'a' * 32, 'p': t - puerta.ABSOLUTO_S - 1, 'e': t})
    assert puerta.abrir(k, viejo, T0) is None, 'absoluto'
    futuro = puerta.firmar(k, {'u': 'luis', 'j': 'a' * 32, 'p': t, 'e': t + 3600})
    assert puerta.abrir(k, futuro, T0) is None, 'emitida en el futuro'
    for raro in ('', None, 'a.b.c', 'x' * 2000, c + 'x'):
        assert puerta.abrir(k, raro, T0) is None
    raro = puerta.firmar(k, {'u': 'Luis Admin', 'j': 'a' * 32, 'p': t, 'e': t})
    assert puerta.abrir(k, raro, T0) is None, 'usuario con forma inválida'
    assert puerta.cookie_de(f'x=1; {puerta.COOKIE}={c}; y=2') == c
    assert puerta.cookie_de('x=1') == ''
    v = puerta.cookie_valor(c, 100)
    for parte in ('HttpOnly', 'Secure', 'SameSite=Lax', 'Path=/', 'Max-Age=100'):
        assert parte in v, parte


def _entrar(p, u='luis', c=CLAVE_LUIS):
    return p.entrar(u, c)


def prueba_verificar_cada_uso():
    reloj = Reloj()
    p, alm, _ = _montar(reloj)
    r = _entrar(p)
    assert r.ok and r.cookie
    s, m = p.verificar(r.cookie)
    assert s and s.usuario == 'luis' and s.rol == 'administrador' and m == ''
    # Desactivada, candado, contraseña cambiada: la misma cookie deja de valer.
    puerta.poner_campo(alm.base, 'luis', 'activo', False)
    assert p.verificar(r.cookie) == (None, 'cuenta')
    puerta.poner_campo(alm.base, 'luis', 'activo', True)
    puerta.poner_campo(alm.base, 'luis', 'candado', True)
    assert p.verificar(r.cookie) == (None, 'cuenta')
    puerta.poner_campo(alm.base, 'luis', 'candado', False)
    assert p.verificar(r.cookie)[0] is not None
    reloj.t += 5
    puerta.poner_contrasena(alm.base, 'luis', CLAVE_LUIS + '!', ahora=reloj.t)
    assert p.verificar(r.cookie) == (None, 'contrasena_cambiada')
    # Con la nueva contraseña entra otra vez.
    r2 = p.entrar('luis', CLAVE_LUIS + '!')
    assert r2.ok and p.verificar(r2.cookie)[0] is not None
    # Una cuenta que no existe con una cookie bien firmada (p. ej. borrada).
    ll = p._llaves()
    fantasma = puerta.firmar(ll[0], {'u': 'nadie', 'j': 'b' * 32, 'p': int(reloj.t), 'e': int(reloj.t)})
    assert p.verificar(fantasma) == (None, 'cuenta')


def prueba_lectura_fallida_no_entra():
    p, alm, _ = _montar()
    r = _entrar(p)
    # Firma mala: no se lee S3.
    antes = len(alm.lecturas)
    assert p.verificar('basura.firma')[0] is None
    assert p.verificar('')[0] is None
    assert len(alm.lecturas) == antes, 'una cookie sin firma buena no debe leer el almacén'
    for ruta in (puerta.RUTA_PADRON, puerta.RUTA_SESIONES):
        alm.falla = {ruta}
        assert p.verificar(r.cookie) == (None, 'no_disponible'), ruta
    alm.falla = {puerta.RUTA_PADRON}
    assert p.entrar('luis', CLAVE_LUIS).motivo == 'no_disponible'
    alm.falla = set()
    assert p.verificar(r.cookie)[0] is not None
    # Una falla de lectura no cuenta como intento fallido.
    alm.falla = {puerta.RUTA_PADRON}
    for _ in range(10):
        p.entrar('luis', CLAVE_LUIS)
    alm.falla = set()
    assert p.entrar('luis', CLAVE_LUIS).ok, 'las lecturas fallidas no deben llevar a la espera'
    # Padrón que no existe: no es «no hay usuarios», es no disponible.
    p2, alm2, _ = _montar(cuentas=False)
    assert p2.entrar('luis', CLAVE_LUIS).motivo == 'no_disponible'
    # Sin llave: no disponible (y la falla de lectura de la llave se reintenta).
    p3 = puerta.Puerta(lambda: _almacen(), reloj=Reloj())
    assert p3.entrar('luis', CLAVE_LUIS).motivo == 'no_disponible'
    assert p3.verificar('a.b') == (None, 'no_disponible')


def prueba_tope_de_intentos():
    reloj = Reloj()
    p, alm, _ = _montar(reloj)
    for i in range(puerta.FALLOS_N - 1):
        assert p.entrar('luis', 'mala').motivo == 'incorrecto', i
    assert p.entrar('luis', CLAVE_LUIS).ok, 'antes de 5 fallas un acierto entra y limpia'
    assert p.huella('luis') not in p.intentos.filas, 'el acierto borra la fila'
    for _ in range(puerta.FALLOS_N):
        p.entrar('luis', 'mala')
    r = p.entrar('luis', CLAVE_LUIS)
    assert r.motivo == 'espera' and r.espera_s == puerta.ESPERAS_S[0], r
    # Durante la espera, la contraseña no se revisa (ni se lee el padrón).
    antes = len(alm.lecturas)
    assert p.entrar('luis', CLAVE_LUIS).motivo == 'espera'
    assert len(alm.lecturas) == antes
    # La escalera: cada falla después de la quinta sube un escalón.
    for esperado in puerta.ESPERAS_S[1:] + (puerta.ESPERAS_S[-1],):
        reloj.t += 4000
        assert p.entrar('luis', 'mala').motivo == 'incorrecto'
        r = p.entrar('luis', 'mala')
        assert r.motivo == 'espera' and r.espera_s == esperado, (esperado, r)
    reloj.t += 4000
    assert p.entrar('luis', CLAVE_LUIS).ok
    assert p.intentos.espera(p.huella('luis'), reloj.t) == 0, 'el acierto limpia la fila'
    # Por nombre: las fallas de uno no frenan a otro.
    for _ in range(puerta.FALLOS_N):
        p.entrar('ana', 'mala')
    assert p.entrar('ana', CLAVE_ANA).motivo == 'espera'
    assert p.entrar('luis', CLAVE_LUIS).ok
    # Las mayúsculas y espacios del nombre son el mismo nombre.
    assert p.entrar('  LUIS ', CLAVE_LUIS).ok
    # Olvido: 24 h después de la última falla, la fila se va.
    reloj.t += puerta.OLVIDO_S + 10
    p.entrar('zz-otro', 'mala')
    assert p.huella('ana') not in p.intentos.filas


def prueba_tope_filas_y_freno_del_proceso():
    it = puerta.Intentos()
    for i in range(puerta.MAX_FILAS + 50):
        it.fallo(f'h{i}', T0 + i * 0.01 + 100)
    assert len(it.filas) == puerta.MAX_FILAS
    assert 'h0' not in it.filas and f'h{puerta.MAX_FILAS + 49}' in it.filas
    it = puerta.Intentos()
    for i in range(puerta.FALLOS_MINUTO):
        it.fallo(f'n{i}', T0 + i)
    assert it.espera('otro-limpio', T0 + 31) > 0, 'más de 30 fallas en un minuto frenan a todos'
    assert it.espera('otro-limpio', T0 + 61) == 0


def prueba_salir_revoca():
    reloj = Reloj()
    p, alm, notas = _montar(reloj)
    r = _entrar(p)
    otra = _entrar(p)
    assert p.salir(r.cookie) is True
    assert p.verificar(r.cookie) == (None, 'revocada')
    assert p.verificar(otra.cookie)[0] is not None, 'solo se revoca esa sesión'
    assert ('salida', 'luis', {}) in notas
    # Una cookie inválida no escribe nada.
    alm.falla = {puerta.RUTA_SESIONES}
    assert p.salir('basura') is True
    assert p.salir(otra.cookie) is False, 'si no se pudo revocar, se dice'
    alm.falla = set()
    # Las revocadas vencidas se limpian al escribir.
    reloj.t += puerta.ABSOLUTO_S + 100
    r3 = _entrar(p)
    p.salir(r3.cookie)
    rev = alm.base.leer(puerta.RUTA_SESIONES)[0]['revocadas']
    assert list(rev) == [puerta.abrir(p._llaves()[0], r3.cookie, reloj.t)['j']], 'las vencidas se van'


def prueba_bitacora_y_nada_sensible():
    reloj = Reloj()
    p, alm, notas = _montar(reloj)
    _STDERR.seek(0)
    _STDERR.truncate()
    with contextlib.redirect_stderr(_STDERR):
        r = _entrar(p)
        p.entrar('nombre-tecleado-secreto', 'contrasena-tecleada-mala')
        p.entrar('luis', 'otra-contrasena-mala-1')
        p.salir(r.cookie)
    registro = _STDERR.getvalue()
    todo = registro + repr(notas)
    llave = alm.base.leer(puerta.RUTA_LLAVE)[0]['llave']
    for secreto in (CLAVE_LUIS, 'contrasena-tecleada-mala', 'otra-contrasena-mala-1',
                    'nombre-tecleado-secreto', llave, r.cookie, r.cookie.split('.')[1]):
        assert secreto not in todo, f'apareció algo sensible: {secreto[:6]}…'
    actos = [n[0] for n in notas]
    assert actos.count('entrada') == 1 and actos.count('entrada_fallida') == 2 and 'salida' in actos
    assert all(n[1].startswith('(huella ') for n in notas if n[0] == 'entrada_fallida')
    assert '[HDA] entrada: luis' in registro
    # Tope de la bitácora para las fallidas; el registro las sigue diciendo.
    notas.clear()
    reloj.t += 3601
    with contextlib.redirect_stderr(_STDERR):
        for i in range(puerta.FALLIDAS_POR_HORA + 10):
            reloj.t += 1
            p.entrar(f'u{i}', 'mala')
    assert len([n for n in notas if n[0] == 'entrada_fallida']) == puerta.FALLIDAS_POR_HORA
    import bitacora_cambios as bc
    for acto in ('entrada', 'entrada_fallida', 'salida', 'alta_usuario', 'cambio_usuario'):
        assert acto in bc.ACTOS, acto


# ---------------------------------------------------------------------------
# Por ASGI
# ---------------------------------------------------------------------------
HOST = 'hda.ejemplo.test'


def _scope_http(ruta, metodo='GET', cabeceras=(), raiz=''):
    cab = [(b'host', HOST.encode())] + [(k.encode(), v.encode()) for k, v in cabeceras]
    return {'type': 'http', 'method': metodo, 'path': raiz + ruta, 'raw_path': (raiz + ruta).encode(),
            'query_string': b'', 'headers': cab, 'root_path': raiz, 'scheme': 'https',
            'server': (HOST, 443), 'client': ('c', 1), 'http_version': '1.1',
            'asgi': {'version': '3.0'}}


async def _http(asgi, ruta, metodo='GET', cabeceras=(), cuerpo=b'', raiz=''):
    mensajes = []

    async def recibir():
        return {'type': 'http.request', 'body': cuerpo, 'more_body': False}

    async def enviar(m):
        mensajes.append(m)
    await asgi(_scope_http(ruta, metodo, cabeceras, raiz), recibir, enviar)
    inicio = next(m for m in mensajes if m['type'] == 'http.response.start')
    cuerpo_r = b''.join(m.get('body', b'') for m in mensajes if m['type'] == 'http.response.body')
    cab = {}
    for k, v in inicio.get('headers') or []:
        cab.setdefault(k.decode().lower(), []).append(v.decode())
    return inicio['status'], cab, cuerpo_r


def H(asgi, *a, **k):
    return asyncio.run(_http(asgi, *a, **k))


class Interior:
    """Una app ASGI de juguete: dice qué scope le llegó."""

    def __init__(self):
        self.scopes = []

    async def __call__(self, scope, receive, send):
        self.scopes.append(scope)
        if scope['type'] == 'websocket':
            await receive()
            await send({'type': 'websocket.accept'})
            return
        await send({'type': 'http.response.start', 'status': 200,
                    'headers': [(b'content-type', b'text/plain')]})
        await send({'type': 'http.response.body', 'body': b'TABLERO'})


async def _ws(asgi, cabeceras):
    enviados = []
    entradas = [{'type': 'websocket.connect'}]

    async def recibir():
        return entradas.pop(0) if entradas else {'type': 'websocket.disconnect'}

    async def enviar(m):
        enviados.append(m)
    scope = dict(_scope_http('/websocket/', 'GET', cabeceras), type='websocket', scheme='wss')
    scope.pop('method')
    await asgi(scope, recibir, enviar)
    return enviados


def _cookie_de_respuesta(cab):
    for v in cab.get('set-cookie', []):
        if v.startswith(puerta.COOKIE + '='):
            return v.split(';')[0].split('=', 1)[1], v
    return None, None


def _form(u, c):
    from urllib.parse import urlencode
    return urlencode({'usuario': u, 'contrasena': c}).encode()


ORIGEN = ('origin', f'https://{HOST}')


def prueba_middleware():
    reloj = Reloj()
    p, alm, _ = _montar(reloj)
    interior = Interior()
    mw = puerta.Middleware(interior, p, lambda: False)
    # Sin sesión: / es la entrada, nada llega al interior.
    st, cab, cuerpo = H(mw, '/')
    assert st == 200 and b'name="contrasena"' in cuerpo and b'TABLERO' not in cuerpo
    assert cab['cache-control'] == ['no-store'] and not interior.scopes
    # Con «no-referrer» Chrome manda «Origin: null» en el POST de la entrada y
    # nadie entra (se vio en Chrome el 2026-12-25): la política debe conservar
    # el Origin en los POST del mismo sitio.
    assert cab['referrer-policy'] == ['same-origin'], cab.get('referrer-policy')
    for ruta in ('/datos/rows-2026.json', '/session/abc/upload/x', '/lib/shiny.js', '/otra'):
        st, _, cuerpo = H(mw, ruta)
        assert st == 401 and b'TABLERO' not in cuerpo, ruta
    assert not interior.scopes
    st, cab, _ = H(mw, '/entrar')
    assert st == 303 and cab['location'] == ['./'], 'recargar /entrar vuelve a la entrada'
    # Entrar: Origin obligatorio y propio.
    st, _, _ = H(mw, '/entrar', 'POST', [], _form('luis', CLAVE_LUIS))
    assert st == 403
    st, _, _ = H(mw, '/entrar', 'POST', [('origin', 'https://malo.test')], _form('luis', CLAVE_LUIS))
    assert st == 403
    st, cab, cuerpo = H(mw, '/entrar', 'POST', [ORIGEN], _form('luis', 'mala'))
    assert st == 401 and 'incorrectos'.encode() in cuerpo and not cab.get('set-cookie')
    assert CLAVE_LUIS.encode() not in cuerpo and b'mala' not in cuerpo
    st, _, _ = H(mw, '/entrar', 'POST', [ORIGEN], b'x' * (puerta.MAX_CUERPO + 1))
    assert st == 413
    st, cab, _ = H(mw, '/entrar', 'POST', [ORIGEN], _form('luis', CLAVE_LUIS))
    assert st == 303 and cab['location'] == ['./']
    galleta, crudo = _cookie_de_respuesta(cab)
    for parte in ('HttpOnly', 'Secure', 'SameSite=Lax', 'Path=/'):
        assert parte in crudo, parte
    # Con la cookie: pasa, y el interior ve la sesión en el scope.
    st, cab, cuerpo = H(mw, '/', cabeceras=[('cookie', f'{puerta.COOKIE}={galleta}')])
    assert st == 200 and cuerpo == b'TABLERO'
    assert puerta.sesion_de_scope(interior.scopes[-1]).usuario == 'luis'
    assert not cab.get('set-cookie'), 'recién emitida no se renueva'
    st, _, cuerpo = H(mw, '/datos/rows-2026.json', cabeceras=[('cookie', f'{puerta.COOKIE}={galleta}')])
    assert st == 200 and cuerpo == b'TABLERO'
    # Renovar: pasados RENOVAR_S se emite otra (mismo jti, emisión nueva).
    reloj.t += puerta.RENOVAR_S + 1
    st, cab, _ = H(mw, '/', cabeceras=[('cookie', f'{puerta.COOKIE}={galleta}')])
    nueva, crudo = _cookie_de_respuesta(cab)
    assert st == 200 and nueva and nueva != galleta
    k = p._llaves()[0]
    assert puerta.abrir(k, nueva, reloj.t)['j'] == puerta.abrir(k, galleta, reloj.t)['j']
    # 12 h sin uso: la vieja ya no vale, la renovada sí.
    reloj.t += puerta.DESLIZANTE_S - puerta.RENOVAR_S + 10
    assert H(mw, '/datos/x', cabeceras=[('cookie', f'{puerta.COOKIE}={galleta}')])[0] == 401
    assert H(mw, '/datos/x', cabeceras=[('cookie', f'{puerta.COOKIE}={nueva}')])[0] == 200
    # Una cookie inválida en / borra la del navegador.
    st, cab, _ = H(mw, '/', cabeceras=[('cookie', f'{puerta.COOKIE}=basura.x')])
    assert st == 200 and any('Max-Age=0' in v for v in cab.get('set-cookie', []))
    # root_path: la ruta se compara sin el prefijo.
    assert H(mw, '/datos/x', raiz='/hda')[0] == 401
    assert H(mw, '/', raiz='/hda')[0] == 200
    # Salir: Origin propio; borra la cookie y revoca.
    st, _, _ = H(mw, '/salir', 'POST', [('cookie', f'{puerta.COOKIE}={nueva}')])
    assert st == 403
    st, cab, _ = H(mw, '/salir', 'POST', [ORIGEN, ('cookie', f'{puerta.COOKIE}={nueva}')])
    assert st == 303 and any('Max-Age=0' in v for v in cab['set-cookie'])
    assert H(mw, '/datos/x', cabeceras=[('cookie', f'{puerta.COOKIE}={nueva}')])[0] == 401
    # Local: sin puerta.
    mw_local = puerta.Middleware(interior, p, lambda: True)
    assert H(mw_local, '/datos/x')[0] == 200


def prueba_websocket():
    p, alm, _ = _montar()
    interior = Interior()
    mw = puerta.Middleware(interior, p, lambda: False)
    r = _entrar(p)
    galleta = ('cookie', f'{puerta.COOKIE}={r.cookie}')
    for cab in ([], [ORIGEN], [galleta], [galleta, ('origin', 'https://malo.test')]):
        env = asyncio.run(_ws(mw, cab))
        assert env and env[0]['type'] == 'websocket.close' and env[0]['code'] == 4401, cab
    assert not interior.scopes
    env = asyncio.run(_ws(mw, [galleta, ORIGEN]))
    assert env[0]['type'] == 'websocket.accept'
    assert puerta.sesion_de_scope(interior.scopes[-1]).usuario == 'luis'
    # Detrás de un proxy que pone X-Forwarded-Host.
    scope_cab = [galleta, ('origin', 'https://publico.test'), ('x-forwarded-host', 'publico.test')]
    assert asyncio.run(_ws(mw, scope_cab))[0]['type'] == 'websocket.accept'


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


def prueba_app_real():
    """La app de verdad: la puerta va delante de todo y /datos no toca S3."""
    import datos
    app = _cargar_app()
    p, alm, _ = _montar()
    app.PUERTA = p
    app.app._con_puerta.puerta = p
    llamadas = []
    original = datos.FUENTE

    class F:
        def obtener(self, llave):
            llamadas.append(llave)
            return b'{"n":1}', 'e1'
    datos.FUENTE = F()
    app._html_actual = lambda: ('<html><head>' + app.MARCADOR + '</head><body>TABLERO</body></html>')
    try:
        st, _, cuerpo = H(app.app, '/')
        assert st == 200 and b'name="contrasena"' in cuerpo and b'TABLERO' not in cuerpo
        st, _, _ = H(app.app, '/datos/rows-2026.json')
        assert st == 401 and not llamadas, 'sin sesión /datos no debe leer S3'
        st, cab, _ = H(app.app, '/entrar', 'POST', [ORIGEN], _form('ana', CLAVE_ANA))
        galleta, _ = _cookie_de_respuesta(cab)
        c = [('cookie', f'{puerta.COOKIE}={galleta}')]
        st, _, cuerpo = H(app.app, '/', cabeceras=c)
        assert st == 200 and b'TABLERO' in cuerpo
        st, _, cuerpo = H(app.app, '/datos/rows-2026.json', cabeceras=c)
        assert st == 200 and cuerpo == b'{"n":1}' and llamadas == ['data/rows-2026.json']
    finally:
        datos.FUENTE = original


def prueba_boton_salir_y_datos_no_sirve_config():
    import datos
    app = _cargar_app()
    html = '<html><head>' + app.MARCADOR + '</head><body>x</body></html>'
    app._leer_tablero = lambda: (html, 'prueba')
    app._etiqueta_almacen = lambda: 'local'
    app._servido.update(crudo=None, texto=None)
    texto = app._html_actual()
    assert texto.count(app.MARCA_BARRA) == 1, 'el tablero guarda el lugar de la barra'

    class Pet:
        def __init__(self, sesion):
            self.scope = {'hda.sesion': sesion} if sesion else {}

    app.ui = type('U', (), {'page_html': staticmethod(lambda x: x)})   # el texto tal cual

    def pagina(sesion):
        return app.app_ui(Pet(sesion))
    admin = puerta.Sesion('luis', 'administrador', 'c1', '0' * 32, 0, 0)
    oper = puerta.Sesion('ana', 'operador', 'c1', '0' * 32, 0, 0)
    for s_, ve_usuarios in ((admin, True), (oper, False)):
        t = pagina(s_)
        assert t.count('id="hda-salir"') == 1 and 'action="salir"' in t and 'href="cuenta"' in t
        assert ('href="usuarios"' in t) == ve_usuarios, (s_.rol, ve_usuarios)
        assert app.MARCA_BARRA not in t
    for ruta in ('../config/acceso/llave.json', 'config/acceso/usuarios.json',
                 'acceso/llave.json', 'acceso/sesiones.json', 'rows-2026.json/../../x'):
        assert datos.llave_permitida(ruta) is None, ruta


# ---------------------------------------------------------------------------
# El script de cuentas
# ---------------------------------------------------------------------------
def _script(alm, argv, claves=()):
    pila = list(claves)
    args = alta_usuario.analizador().parse_args(argv)
    salida = io.StringIO()
    import repositorio as repo
    viejo = repo.cliente_actual
    repo.cliente_actual = lambda a: type('C', (), {'id': 'c1'})()
    try:
        with contextlib.redirect_stdout(salida):
            try:
                rc = alta_usuario.ejecutar(args, alm, leer=lambda _: pila.pop(0))
            except puerta.ErrorCuenta as e:
                print(f'No se cambió nada: {e}')
                rc = 1
    finally:
        repo.cliente_actual = viejo
    return rc, salida.getvalue()


def prueba_script_de_cuentas():
    alm = _almacen()
    rc, out = _script(alm, ['primer-admin', 'luis'], [CLAVE_LUIS, CLAVE_LUIS])
    assert rc == 0, out
    llave = alm.leer(puerta.RUTA_LLAVE)[0]['llave']
    padron = alm.leer(puerta.RUTA_PADRON)[0]
    assert padron['usuarios']['luis']['rol'] == 'administrador'
    assert CLAVE_LUIS not in out and llave not in out
    rc, out = _script(alm, ['primer-admin', 'otro'], [CLAVE_LUIS, CLAVE_LUIS])
    assert rc == 1 and 'otro' not in alm.leer(puerta.RUTA_PADRON)[0]['usuarios']
    assert alm.leer(puerta.RUTA_LLAVE)[0]['llave'] == llave, 'la llave no cambia'
    rc, _ = _script(alm, ['alta', 'otro.admin', 'administrador'], [CLAVE_ANA, CLAVE_ANA])
    assert rc == 1, 'el script no da de alta otro administrador'
    rc, out = _script(alm, ['alta', 'ana', 'operador'], ['corta', CLAVE_ANA, 'distinta-1234', CLAVE_ANA, CLAVE_ANA])
    assert rc == 0 and CLAVE_ANA not in out, out
    rc, _ = _script(alm, ['alta', 'ana', 'lector'], [CLAVE_ANA, CLAVE_ANA])
    assert rc == 1, 'una cuenta que ya existe no se pisa'
    rc, _ = _script(alm, ['rol', 'luis', 'lector'])
    assert rc == 1 and alm.leer(puerta.RUTA_PADRON)[0]['usuarios']['luis']['rol'] == 'administrador'
    rc, _ = _script(alm, ['alta', 'Ana Lopez', 'operador'], [CLAVE_ANA, CLAVE_ANA])
    assert rc == 1
    p = puerta.Puerta(lambda: alm, reloj=Reloj(), ttl=0)
    assert p.entrar('ana', CLAVE_ANA).ok
    _script(alm, ['candado', 'ana'])
    assert not p.entrar('ana', CLAVE_ANA).ok
    _script(alm, ['quitar-candado', 'ana'])
    r = p.entrar('ana', CLAVE_ANA)
    assert r.ok
    _script(alm, ['contrasena', 'ana'], [CLAVE_ANA + 'x', CLAVE_ANA + 'x'])
    p._reloj = Reloj(T0 + 10 ** 6)
    rc, out = _script(alm, ['lista'])
    assert 'ana' in out and 'scrypt' not in out and 'hash' not in out


def correr() -> bool:
    casos = [prueba_contrasenas_y_llave, prueba_cookie, prueba_verificar_cada_uso,
             prueba_lectura_fallida_no_entra, prueba_tope_de_intentos,
             prueba_tope_filas_y_freno_del_proceso, prueba_salir_revoca,
             prueba_bitacora_y_nada_sensible, prueba_middleware, prueba_websocket,
             prueba_app_real, prueba_boton_salir_y_datos_no_sirve_config,
             prueba_script_de_cuentas]
    fallos = 0
    try:
        for p in casos:
            try:
                with contextlib.redirect_stderr(_STDERR):
                    p()
                print(f'  ok     {p.__name__}')
            except Exception as e:   # noqa: BLE001 — se reporta y se sigue
                fallos += 1
                print(f'  FALLA  {p.__name__}: {type(e).__name__}: {e}')
    finally:
        for d in _TEMPS:
            shutil.rmtree(d, ignore_errors=True)
    print(f'\n{len(casos) - fallos} de {len(casos)}')
    return fallos == 0


if __name__ == '__main__':
    raise SystemExit(0 if correr() else 1)
