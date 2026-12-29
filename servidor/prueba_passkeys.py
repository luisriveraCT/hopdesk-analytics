"""
Pruebas de las passkeys de HDA (servidor/passkeys.py) — sin red, sin S3 y sin
navegador: el almacén es uno local en una carpeta temporal y el «aparato» es
un autenticador en software (una llave EC P-256, atestación «none»).

Una regla por prueba (las de R/passkeys.R de HopDesk):
  · apagado sin RP, con un RP inválido (IP, origen de otro dominio) o sin llave;
  · alta: queda la llave pública con la huella del usuario, nunca su nombre;
    el reto de alta es de esa persona; no se repite; tope por usuario;
  · entrar: la cookie es de esa persona y la puerta la acepta;
  · el reto: una sola vez, vence, propósito, firma; si no se puede gastar, no;
  · otra persona: su passkey con el nombre de otro, no;
  · la cuenta: candado, inactiva, contraseña cambiada después del alta;
  · la firma: origen, RP, UV y contador que tiene que subir (0 siempre vale);
  · si la tabla o el padrón no se pueden leer, no entra;
  · el tope de intentos;
  · quitar una o todas;
  · nada sensible en el registro del servidor ni en la bitácora.

    python servidor/prueba_passkeys.py
"""
import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import struct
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

import cbor2                                                    # noqa: E402
from cryptography.hazmat.primitives import hashes                # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec        # noqa: E402

import puerta                                                   # noqa: E402
import passkeys                                                 # noqa: E402
from almacen import AlmacenLocal                                # noqa: E402

puerta.SCRYPT_N = 2 ** 14
CLAVE_LUIS = 'clave-de-prueba-luis-123'
CLAVE_ANA = 'clave-de-prueba-ana-4567'
RP = 'analytics.hopdesk.app'
ORIGEN = 'https://analytics.hopdesk.app'
T0 = 1_900_000_000.0
_STDERR = io.StringIO()
_TEMPS = []


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode('ascii')


class Reloj:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


class Contador:
    """Un almacén que puede fallar a voluntad, en lectura o en escritura."""

    def __init__(self, base):
        self.base = base
        self.falla_leer = set()
        self.falla_escribir = set()

    def leer(self, ruta):
        if ruta in self.falla_leer:
            raise OSError('almacén caído')
        return self.base.leer(ruta)

    def escribir(self, ruta, datos, version_esperada=None):
        if ruta in self.falla_escribir:
            raise OSError('almacén caído')
        return self.base.escribir(ruta, datos, version_esperada)

    def version(self, ruta):
        return self.base.version(ruta)

    def listar(self, prefijo):
        return self.base.listar(prefijo)


def _montar(rp=True, reloj=None):
    d = tempfile.mkdtemp(prefix='hda_pk_')
    _TEMPS.append(d)
    base = AlmacenLocal(d)
    puerta.crear_llave(base)
    puerta.alta(base, 'luis', 'administrador', CLAVE_LUIS, 'c1', ahora=T0 - 100)
    puerta.alta(base, 'ana', 'operador', CLAVE_ANA, 'c1', ahora=T0 - 100)
    if rp:
        base.escribir(passkeys.RUTA_RP, {'rp_id': RP})
    alm = Contador(base)
    notas = []
    reloj = reloj or Reloj()
    p = puerta.Puerta(lambda: alm, reloj=reloj, ttl=0,
                      bitacora=lambda acto, autor, det: notas.append((acto, autor, det)))
    return passkeys.Passkeys(p), p, alm, notas, reloj, d


class Aparato:
    """Un autenticador en software. contador=None: sube en cada firma;
    contador=0: siempre 0 (passkey sincronizada)."""

    def __init__(self, contador=None):
        self.llave = ec.generate_private_key(ec.SECP256R1())
        self.id = os.urandom(16)
        self.contador = 0
        self.fijo = contador

    def _cose(self) -> bytes:
        n = self.llave.public_key().public_numbers()
        return cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, 'big'), -3: n.y.to_bytes(32, 'big')})

    def crear(self, opciones, origen=ORIGEN, rp=RP, uv=True):
        o = json.loads(opciones)
        cdj = json.dumps({'type': 'webauthn.create', 'challenge': o['challenge'], 'origin': origen,
                          'crossOrigin': False}).encode()
        banderas = 0x41 | (0x04 if uv else 0)
        datos = (hashlib.sha256(rp.encode()).digest() + bytes([banderas]) + struct.pack('>I', 0)
                 + bytes(16) + struct.pack('>H', len(self.id)) + self.id + self._cose())
        att = cbor2.dumps({'fmt': 'none', 'attStmt': {}, 'authData': datos})
        return json.dumps({'id': b64u(self.id), 'rawId': b64u(self.id), 'type': 'public-key',
                           'response': {'clientDataJSON': b64u(cdj), 'attestationObject': b64u(att),
                                        'transports': ['internal']},
                           'clientExtensionResults': {}})

    def firmar(self, opciones, usuario, origen=ORIGEN, rp=RP, uv=True, contador=None):
        o = json.loads(opciones)
        cdj = json.dumps({'type': 'webauthn.get', 'challenge': o['challenge'], 'origin': origen,
                          'crossOrigin': False}).encode()
        if contador is None:
            if self.fijo is None:
                self.contador += 1
            contador = self.contador if self.fijo is None else self.fijo
        datos = hashlib.sha256(rp.encode()).digest() + bytes([0x01 | (0x04 if uv else 0)]) + struct.pack('>I', contador)
        firma = self.llave.sign(datos + hashlib.sha256(cdj).digest(), ec.ECDSA(hashes.SHA256()))
        return json.dumps({'id': b64u(self.id), 'rawId': b64u(self.id), 'type': 'public-key',
                           'response': {'clientDataJSON': b64u(cdj), 'authenticatorData': b64u(datos),
                                        'signature': b64u(firma), 'userHandle': b64u(usuario.encode())},
                           'clientExtensionResults': {}})


def _con_alta(usuario='luis', contador=None, **kw):
    pk, p, alm, notas, reloj, d = _montar(**kw)
    a = Aparato(contador)
    assert pk.alta(usuario, a.crear(pk.opciones_alta(usuario)), 'Teléfono') == '', 'el alta no quedó'
    return pk, p, alm, notas, reloj, a


def _entrar(pk, a, usuario='luis', **kw):
    return pk.entrar(a.firmar(pk.opciones_entrada(), usuario, **kw))


# ---------------------------------------------------------------------------
def prueba_apagado():
    pk, *_ = _montar(rp=False)
    assert pk.cfg() is None and pk.opciones_entrada() is None
    assert pk.entrar('{}').motivo == 'no_disponible'
    assert passkeys.rp_de({'rp_id': '10.0.0.1'}) is None, 'una IP no es un RP'
    assert passkeys.rp_de({'rp_id': RP, 'origen': 'https://otro.com'}) is None, 'origen de otro dominio'
    assert passkeys.rp_de({'rp_id': RP, 'origen': 'http://analytics.hopdesk.app'}) is None, 'http solo para localhost'
    assert passkeys.rp_de({'rp_id': 'localhost', 'origen': 'http://localhost:8765'}) == \
        {'rp_id': 'localhost', 'origen': 'http://localhost:8765'}
    assert passkeys.rp_de({'rp_id': RP}) == {'rp_id': RP, 'origen': ORIGEN}
    pk2, p2, alm2, *_ = _montar()
    alm2.falla_leer.add(puerta.RUTA_LLAVE)
    assert pk2.cfg() is None, 'sin llave, apagado'


def prueba_boton_solo_en_el_host_del_rp():
    pk, *_ = _montar()
    assert pk.activo_en('analytics.hopdesk.app') and pk.activo_en('analytics.hopdesk.app:443')
    assert not pk.activo_en('01a0f415.share.connect.posit.cloud') and not pk.activo_en('')


def prueba_alta_guarda_huella_y_no_nombre():
    pk, p, alm, notas, reloj, a = _con_alta()
    tabla, _ = alm.base.leer(passkeys.RUTA_TABLA)
    fila = tabla['llaves'][0]
    assert fila['huella'] == p.huella('luis') and fila['id'] == b64u(a.id)
    assert 'luis' not in json.dumps(tabla), 'la tabla no guarda nombres'
    assert fila['nombre'] == 'Teléfono' and fila['alta_en'] == int(T0)
    assert [x['id'] for x in pk.de_usuario('luis')] == [b64u(a.id)] and pk.de_usuario('ana') == []
    assert ('passkey_alta', 'luis', {'nombre': 'Teléfono'}) in notas


def prueba_alta_reto_de_otra_persona_y_repetida():
    pk, p, alm, notas, reloj, a = _con_alta()
    b = Aparato()
    assert pk.alta('ana', b.crear(pk.opciones_alta('luis'))) == 'reto', 'el reto de alta es de esa persona'
    assert pk.alta('luis', a.crear(pk.opciones_alta('luis'))) == 'repetida'
    assert pk.alta('luis', Aparato().crear(pk.opciones_alta('luis'), uv=False)) == 'firma', 'alta sin verificación del usuario'
    assert pk.alta('luis', Aparato().crear(pk.opciones_alta('luis'), origen='https://otro.com')) == 'firma', 'alta desde otro origen'
    assert len(alm.base.leer(passkeys.RUTA_TABLA)[0]['llaves']) == 1


def prueba_alta_tope_por_usuario():
    pk, p, alm, *_ = _montar()
    for _ in range(passkeys.MAX_POR_USUARIO):
        assert pk.alta('luis', Aparato().crear(pk.opciones_alta('luis'))) == ''
    assert pk.alta('luis', Aparato().crear(pk.opciones_alta('luis'))) == 'tope'


def prueba_entrar_da_la_cookie_de_esa_persona():
    pk, p, alm, notas, reloj, a = _con_alta()
    r = _entrar(pk, a)
    assert r.ok and r.usuario == 'luis' and r.cookie
    s, motivo = p.verificar(r.cookie)
    assert s is not None and s.usuario == 'luis' and motivo == ''
    assert ('entrada', 'luis', {'rol': 'administrador', 'con': 'passkey'}) in notas


def prueba_reto_una_sola_vez():
    pk, p, alm, notas, reloj, a = _con_alta(contador=0)
    resp = a.firmar(pk.opciones_entrada(), 'luis')
    assert pk.entrar(resp).ok
    assert not pk.entrar(resp).ok, 'la misma respuesta otra vez: el reto ya se gastó'


def prueba_reto_vence_proposito_y_firma():
    pk, p, alm, notas, reloj, a = _con_alta(contador=0)
    op = pk.opciones_entrada()
    reloj.t += passkeys.RETO_S + 1
    assert not pk.entrar(a.firmar(op, 'luis')).ok, 'reto vencido'
    alta = pk.opciones_alta('luis')
    assert not pk.entrar(a.firmar(alta, 'luis')).ok, 'un reto de alta no sirve para entrar'
    # Mismo reto pero con otro propósito (alta sin persona): solo el propósito lo distingue.
    o = json.loads(pk.opciones_entrada())
    o['challenge'] = b64u(pk._reto('alta', ''))
    assert not pk.entrar(a.firmar(json.dumps(o), 'luis')).ok, 'el propósito del reto cuenta'
    o = json.loads(pk.opciones_entrada())
    reto = bytearray(base64.urlsafe_b64decode(o['challenge'] + '=='))
    reto[0] ^= 1
    o['challenge'] = b64u(bytes(reto))
    assert not pk.entrar(a.firmar(json.dumps(o), 'luis')).ok, 'reto con la firma rota'
    assert pk.entrar(a.firmar(pk.opciones_entrada(), 'luis')).ok


def prueba_si_no_se_puede_gastar_el_reto_no_entra():
    pk, p, alm, notas, reloj, a = _con_alta(contador=0)
    op = pk.opciones_entrada()
    alm.falla_escribir.add(passkeys.RUTA_TABLA)
    assert not pk.entrar(a.firmar(op, 'luis')).ok


def prueba_otra_persona_no():
    pk, p, alm, notas, reloj, a = _con_alta(usuario='ana')
    r = _entrar(pk, a, usuario='luis')
    assert not r.ok, 'la passkey de ana con el nombre de luis'
    assert any(n[2].get('motivo') == 'passkey_otra_persona' for n in notas)


def prueba_cuenta_candado_inactiva_y_contrasena_cambiada():
    pk, p, alm, notas, reloj, a = _con_alta(contador=0)
    puerta.poner_campo(alm.base, 'luis', 'candado', True)
    assert not _entrar(pk, a).ok, 'con candado'
    puerta.poner_campo(alm.base, 'luis', 'candado', False)
    puerta.poner_campo(alm.base, 'luis', 'activo', False)
    assert not _entrar(pk, a).ok, 'inactiva'
    puerta.poner_campo(alm.base, 'luis', 'activo', True)
    assert _entrar(pk, a).ok
    puerta.poner_contrasena(alm.base, 'luis', 'otra-clave-de-luis-999', ahora=T0 + 10)
    assert not _entrar(pk, a).ok, 'la passkey es anterior al cambio de contraseña'


def prueba_firma_origen_rp_uv_y_contador():
    pk, p, alm, notas, reloj, a = _con_alta()
    assert not _entrar(pk, a, origen='https://otro.com').ok, 'otro origen'
    assert not _entrar(pk, a, rp='otro.com').ok, 'otro RP'
    assert not _entrar(pk, a, uv=False).ok, 'sin verificación del usuario'
    assert _entrar(pk, a, contador=5).ok
    assert not _entrar(pk, a, contador=5).ok, 'el contador no subió'
    assert _entrar(pk, a, contador=6).ok


def prueba_lectura_fallida_no_entra():
    pk, p, alm, notas, reloj, a = _con_alta(contador=0)
    for ruta in (passkeys.RUTA_TABLA, puerta.RUTA_PADRON):
        alm.falla_leer.add(ruta)
        r = _entrar(pk, a)
        alm.falla_leer.discard(ruta)
        assert not r.ok and r.motivo == 'no_disponible', ruta
    alm.falla_leer.add(passkeys.RUTA_RP)
    assert pk.cfg() is None and pk.entrar('{}').motivo == 'no_disponible'


def prueba_tope_de_intentos():
    pk, p, alm, notas, reloj, a = _con_alta(usuario='ana')
    for _ in range(puerta.FALLOS_N):
        assert not _entrar(pk, a, usuario='luis').ok
    r = _entrar(pk, a, usuario='ana')
    assert not r.ok and r.motivo == 'espera', 'en espera ni la buena entra'
    reloj.t += puerta.ESPERAS_S[0] + 1
    assert _entrar(pk, a, usuario='ana').ok


def prueba_respuesta_rara_no():
    pk, *_ = _con_alta()
    for t in ('', 'x' * (passkeys.MAX_RESPUESTA + 1), 'no-json', '[]', '{"id": 5}', json.dumps({'id': 'x', 'response': {}})):
        assert not pk.entrar(t).ok


def prueba_quitar():
    pk, p, alm, notas, reloj, a = _con_alta(contador=0)
    b = Aparato(0)
    assert pk.alta('luis', b.crear(pk.opciones_alta('luis'))) == ''
    assert pk.quitar('luis', 'luis', b64u(a.id)) == 1
    assert not _entrar(pk, a).ok and _entrar(pk, b).ok
    assert pk.quitar('luis', 'admin') == 1 and pk.de_usuario('luis') == []
    assert not _entrar(pk, b).ok
    assert ('passkeys_quitadas', 'admin', {'usuario': 'luis', 'cuantas': 1}) in notas


def prueba_nada_sensible():
    pk, p, alm, notas, reloj, a = _con_alta()
    antes = _STDERR.tell()
    resp = a.firmar(pk.opciones_entrada(), 'luis')
    r = pk.entrar(resp)
    pk.entrar(resp)
    salida = _STDERR.getvalue()[antes:] + json.dumps(notas, ensure_ascii=False)
    llave = alm.base.leer(passkeys.RUTA_TABLA)[0]['llaves'][0]['llave']
    for secreto in (r.cookie, llave, json.loads(resp)['response']['signature'],
                    json.loads(resp)['response']['clientDataJSON']):
        assert secreto and secreto not in salida


# ---------------------------------------------------------------------------
# Por la app REAL (ASGI): rutas, Origin, CSP, cookie, Mi cuenta, Usuarios
# ---------------------------------------------------------------------------
import asyncio                                                  # noqa: E402
from urllib.parse import urlencode                              # noqa: E402

import passkeys_web                                             # noqa: E402


def _scope(ruta, metodo='GET', cab=(), host=RP, qs=b''):
    h = [(b'host', host.encode())] + [(k.encode(), v.encode()) for k, v in cab]
    return {'type': 'http', 'method': metodo, 'path': ruta, 'raw_path': ruta.encode(), 'query_string': qs,
            'headers': h, 'root_path': '', 'scheme': 'https', 'server': (host, 443), 'client': ('c', 1),
            'http_version': '1.1', 'asgi': {'version': '3.0'}}


def A(asgi, ruta, metodo='GET', cab=(), cuerpo=b'', host=RP, qs=b''):
    mensajes = []

    async def recibir():
        return {'type': 'http.request', 'body': cuerpo, 'more_body': False}

    async def enviar(m):
        mensajes.append(m)
    asyncio.run(asgi(_scope(ruta, metodo, cab, host, qs), recibir, enviar))
    ini = next(m for m in mensajes if m['type'] == 'http.response.start')
    c = {}
    for k, v in ini.get('headers') or []:
        c.setdefault(k.decode().lower(), []).append(v.decode())
    return ini['status'], c, b''.join(m.get('body', b'') for m in mensajes if m['type'] == 'http.response.body')


class Interior:
    async def __call__(self, scope, receive, send):
        await send({'type': 'http.response.start', 'status': 200, 'headers': [(b'content-type', b'text/plain')]})
        await send({'type': 'http.response.body', 'body': b'TABLERO'})


ORIG = ('origin', ORIGEN)


def _mw():
    pk, p, alm, notas, reloj, d = _montar()
    return puerta.Middleware(Interior(), p, lambda: False), pk, p, alm, notas


def _galleta(c):
    for v in c.get('set-cookie', []):
        if v.startswith(puerta.COOKIE + '='):
            return v.split(';')[0]
    return None


def _sesion_de(mw, u='luis', clave=CLAVE_LUIS):
    st, c, _ = A(mw, '/entrar', 'POST', [ORIG], urlencode({'usuario': u, 'contrasena': clave}).encode())
    assert st == 303
    return ('cookie', _galleta(c))


def prueba_web_entrada_con_y_sin_passkeys():
    mw, *_ = _mw()
    st, c, cuerpo = A(mw, '/')
    csp = c['content-security-policy'][0]
    assert st == 200 and b'data-passkey="si"' in cuerpo and b'id="hda-passkey-entrar"' in cuerpo
    assert b'<script src="passkeys.js"></script>' in cuerpo and "script-src 'self'" in csp and "connect-src 'self'" in csp
    st, c, cuerpo = A(mw, '/', host='01a0f415.share.connect.posit.cloud')
    assert b'data-passkey' not in cuerpo and b'<script' not in cuerpo, 'en otro host, sin botón ni script'
    assert 'script-src' not in c['content-security-policy'][0]
    mw2, pk2, p2, alm2, _ = _mw()
    alm2.base.escribir(passkeys.RUTA_RP, None, alm2.base.version(passkeys.RUTA_RP))
    st, c, cuerpo = A(mw2, '/')
    assert b'<script' not in cuerpo and 'script-src' not in c['content-security-policy'][0], 'apagadas: sin script'
    st, c, cuerpo = A(mw, '/entrar', 'POST', [ORIG], urlencode({'usuario': 'luis', 'contrasena': 'mala'}).encode())
    assert st == 401 and b'hda-passkey-entrar' in cuerpo, 'la entrada fallida también ofrece la huella'


def prueba_web_script_y_opciones():
    mw, *_ = _mw()
    st, c, cuerpo = A(mw, '/passkeys.js')
    assert st == 200 and c['content-type'][0].startswith('application/javascript') and b'navigator.credentials' in cuerpo
    st, c, cuerpo = A(mw, '/passkey/opciones')
    assert st == 200 and 'challenge' in json.loads(cuerpo) and json.loads(cuerpo)['rpId'] == RP
    st, _, cuerpo = A(mw, '/passkey/opciones', host='otro.example')
    assert st == 204 and cuerpo == b''


def prueba_web_entrar_y_alta():
    mw, pk, p, alm, notas = _mw()
    a = Aparato()
    # Sin sesión no hay alta.
    st, _, _ = A(mw, '/passkey/opciones_alta', 'POST', [ORIG])
    assert st == 401
    ses = _sesion_de(mw)
    st, _, _ = A(mw, '/passkey/opciones_alta', 'POST', [ses])
    assert st == 403, 'sin Origin'
    st, _, op = A(mw, '/passkey/opciones_alta', 'POST', [ORIG, ses])
    assert st == 200 and json.loads(op)['user']['name'] == 'luis'
    alta = json.dumps({'respuesta': json.loads(a.crear(op.decode())), 'nombre': 'Laptop'}).encode()
    st, _, cuerpo = A(mw, '/passkey/alta', 'POST', [ORIG, ses], alta)
    assert st == 200 and json.loads(cuerpo)['ok'] is True
    assert [x['nombre'] for x in pk.de_usuario('luis')] == ['Laptop']
    # Entrar con ella, por la puerta.
    st, _, op = A(mw, '/passkey/opciones')
    resp = a.firmar(op.decode(), 'luis').encode()
    st, _, _ = A(mw, '/passkey/entrar', 'POST', [], resp)
    assert st == 403, 'sin Origin no entra'
    st, _, op = A(mw, '/passkey/opciones')
    st, c, cuerpo = A(mw, '/passkey/entrar', 'POST', [ORIG], a.firmar(op.decode(), 'luis').encode())
    galleta = _galleta(c)
    assert st == 200 and json.loads(cuerpo) == {'ok': True} and galleta
    assert 'HttpOnly' in c['set-cookie'][0] and 'Secure' in c['set-cookie'][0] and 'SameSite=Lax' in c['set-cookie'][0]
    st, _, cuerpo = A(mw, '/', cab=[('cookie', galleta)])
    assert st == 200 and cuerpo == b'TABLERO'
    st, c, cuerpo = A(mw, '/passkey/entrar', 'POST', [ORIG], b'{"id": "x", "response": {}}')
    assert st == 401 and not c.get('set-cookie')
    st, _, _ = A(mw, '/passkey/entrar', 'POST', [ORIG], b'x' * (passkeys.MAX_RESPUESTA + 1000))
    assert st == 413


def prueba_web_cuenta_y_usuarios():
    mw, pk, p, alm, notas = _mw()
    a, b = Aparato(), Aparato()
    assert pk.alta('luis', a.crear(pk.opciones_alta('luis')), 'Teléfono') == ''
    assert pk.alta('ana', b.crear(pk.opciones_alta('ana')), 'Tableta') == ''
    ses = _sesion_de(mw)
    st, c, cuerpo = A(mw, '/cuenta', cab=[ses])
    assert st == 200 and 'Teléfono'.encode() in cuerpo and b'Tableta' not in cuerpo, 'solo las propias'
    assert b'hda-passkey-agregar' in cuerpo and "script-src 'self'" in c['content-security-policy'][0]
    st, _, cuerpo = A(mw, '/cuenta', 'POST', [ORIG, ses],
                      urlencode({'accion': 'quitar_passkey', 'id': b64u(b.id)}).encode())
    assert st == 200 and len(pk.de_usuario('ana')) == 1, 'no se quita la passkey de otra persona'
    st, _, cuerpo = A(mw, '/cuenta', 'POST', [ORIG, ses],
                      urlencode({'accion': 'quitar_passkey', 'id': b64u(a.id)}).encode())
    assert st == 200 and pk.de_usuario('luis') == [] and 'Se quitó'.encode() in cuerpo
    st, c, cuerpo = A(mw, '/usuarios', cab=[ses])
    assert st == 200 and b'Quitar huellas' in cuerpo and 'script-src' not in c['content-security-policy'][0]
    st, _, cuerpo = A(mw, '/usuarios', 'POST', [ORIG, ses], urlencode({'accion': 'quitar_huellas', 'usuario': 'ana'}).encode())
    assert st == 200 and pk.de_usuario('ana') == [] and 'Se quitaron 1'.encode() in cuerpo
    ses_ana = _sesion_de(mw, 'ana', CLAVE_ANA)
    assert pk.alta('luis', Aparato().crear(pk.opciones_alta('luis'))) == ''
    st, _, _ = A(mw, '/usuarios', 'POST', [ORIG, ses_ana], urlencode({'accion': 'quitar_huellas', 'usuario': 'luis'}).encode())
    assert st == 403 and len(pk.de_usuario('luis')) == 1, 'solo el administrador quita huellas de otros'



def prueba_script_passkeys():
    """alta_usuario.py passkeys <dominio> | apagar: escribe acceso/passkeys_rp.json."""
    import prueba_puerta as pp
    alm = pp._almacen()
    rc, out = pp._script(alm, ['passkeys', '10.0.0.1'], [])
    assert rc == 1 and alm.leer(passkeys.RUTA_RP)[0] is None, 'IP: no se escribe nada'
    rc, out = pp._script(alm, ['passkeys', 'analytics.hopdesk.app'], [])
    assert rc == 0 and alm.leer(passkeys.RUTA_RP)[0] == {'rp_id': 'analytics.hopdesk.app',
                                                          'origen': 'https://analytics.hopdesk.app'}
    rc, out = pp._script(alm, ['passkeys', 'hopdesk.app', '--origen', 'https://otro.example'], [])
    assert rc == 1 and alm.leer(passkeys.RUTA_RP)[0]['rp_id'] == 'analytics.hopdesk.app', 'origen ajeno'
    rc, out = pp._script(alm, ['passkeys', 'apagar'], [])
    assert rc == 0 and passkeys.rp_de(alm.leer(passkeys.RUTA_RP)[0]) is None
    rc, out = pp._script(alm, ['passkeys', 'apagar'], [])
    assert rc == 0 and 'ya estaban' in out



def prueba_actos_declarados():
    """Todo acto que el servidor anota existe en bitacora_cambios.ACTOS: uno sin
    declarar no se guarda (ActoDesconocido) y la puerta solo lo deja en el
    registro del servidor. Revisa el código: las llamadas a *_anotar(...) y
    a registrar(...) con el acto escrito como texto."""
    import ast
    import glob
    import bitacora_cambios as bc
    usados = {}
    for ruta in glob.glob(os.path.join(AQUI, '*.py')):
        if os.path.basename(ruta).startswith('prueba_'):
            continue
        arbol = ast.parse(open(ruta, encoding='utf-8').read())
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.Call):
                continue
            f = nodo.func
            nombre = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else '')
            textos = [a.value for a in nodo.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if nombre.endswith('_anotar') or nombre == 'registrar':
                for t in textos[:1]:
                    usados.setdefault(t, os.path.basename(ruta))
    for esperado in ('passkey_alta', 'passkeys_quitadas', 'passkeys_config', 'entrada', 'alta_usuario'):
        assert esperado in usados, f'la revisión no encontró {esperado}: {sorted(usados)}'
    faltan = {a: r for a, r in usados.items() if a not in bc.ACTOS}
    assert not faltan, f'actos sin declarar en ACTOS: {faltan}'


def correr():
    casos = [v for k, v in globals().items() if k.startswith('prueba_') and callable(v)]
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
