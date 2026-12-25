"""
Pruebas del paso 1B (invitaciones.py, correo.py, usuarios_web.py) — sin red,
sin S3: almacén local en una carpeta temporal y un Resend de juguete.

  · Invitaciones: solo se guarda el hash, 72 h, un solo uso, la nueva anula la
    anterior, desactivar o candado la anulan, una contraseña corta no gasta el
    enlace; la cuenta pendiente no entra hasta usarlo.
  · Correo: `to` es una lista plana, sin llave no se manda nada, «sandbox»
    no manda, un error se dice; la llave nunca sale.
  · Usuarios: solo el administrador; solo lector u operador; las cuentas de
    administrador y la propia no se tocan; sin correo, el enlace se muestra.
  · Mi cuenta: la actual equivocada cuenta en el tope; al cambiarla, la
    sesión vieja deja de valer y la nueva sí.
  · Por ASGI: permisos, Origin, 410 de un enlace usado, la cookie al aceptar.
  · Nada sensible (enlaces, contraseñas, llave) en la bitácora ni en stderr.

    python servidor/prueba_usuarios.py
"""
import asyncio
import contextlib
import io
import os
import shutil
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import prueba_puerta as pp                                      # noqa: E402  (rutas y boto3)
import puerta                                                   # noqa: E402
import invitaciones                                             # noqa: E402
import correo                                                   # noqa: E402
import usuarios_web as uw                                       # noqa: E402
import repositorio as repo                                      # noqa: E402

CLAVE_NUEVA = 'clave-nueva-de-prueba-99'
BASE = 'https://hda.ejemplo.test'
_ERR = io.StringIO()


class ResendFalso:
    def __init__(self, estado=200):
        self.estado = estado
        self.envios = []

    def __call__(self, url, cuerpo, llave):
        self.envios.append((url, cuerpo, llave))
        return self.estado


def _montar(con_correo=None, estado=200):
    reloj = pp.Reloj()
    p, alm, notas = pp._montar(reloj)
    repo.cliente_actual = lambda a: type('C', (), {'id': 'c1'})()
    falso = ResendFalso(estado)
    if con_correo:
        correo.guardar_llave(alm.base, con_correo)
    c = uw.Cuentas(p, enviar=lambda aj, d, a, h, t: correo.enviar(aj, d, a, h, t, post=falso))
    return p, alm, notas, c, reloj, falso


ADMIN = puerta.Sesion('luis', 'administrador', 'c1', '0' * 32, 0, 0)
OPER = puerta.Sesion('ana', 'operador', 'c1', '0' * 32, 0, 0)


def _token_de(enlace):
    return enlace.split('t=', 1)[1]


# ---------------------------------------------------------------------------
def prueba_invitaciones():
    p, alm, _, _, reloj, _ = _montar()
    puerta.crear_pendiente(alm.base, 'beto', 'operador', 'c1', 'Beto', 'beto@ejemplo.test', ahora=reloj.t)
    assert not p.entrar('beto', '').ok and not p.entrar('beto', 'cualquier-cosa-1').ok, 'pendiente no entra'
    tok = invitaciones.emitir(alm.base, 'beto', 'invitacion', 'luis', ahora=reloj.t)
    crudo = open(os.path.join(alm.base.raiz, 'acceso', 'invitaciones.json'), encoding='utf-8').read()
    assert tok not in crudo, 'solo el hash se guarda'
    assert invitaciones.consultar(alm.base, tok, reloj.t)['usuario'] == 'beto'
    assert invitaciones.consultar(alm.base, tok, reloj.t + invitaciones.VIGENCIA_S + 1) is None, '72 h'
    for malo in ('', 'x', tok + '!', None, 'a' * 300):
        assert invitaciones.consultar(alm.base, malo, reloj.t) is None
    # Una contraseña corta no gasta el enlace.
    try:
        invitaciones.usar(alm.base, tok, 'corta', reloj.t)
        raise AssertionError('una contraseña corta debió rechazarse')
    except puerta.ErrorCuenta:
        pass
    assert invitaciones.consultar(alm.base, tok, reloj.t) is not None
    # La nueva anula la anterior.
    tok2 = invitaciones.emitir(alm.base, 'beto', 'invitacion', 'luis', ahora=reloj.t)
    assert invitaciones.consultar(alm.base, tok, reloj.t) is None
    # Un solo uso.
    assert invitaciones.usar(alm.base, tok2, CLAVE_NUEVA, reloj.t + 5) == 'beto'
    try:
        invitaciones.usar(alm.base, tok2, CLAVE_NUEVA + 'x', reloj.t + 6)
        raise AssertionError('el enlace sirvió dos veces')
    except puerta.ErrorCuenta as e:
        assert str(e) == 'vencida'
    reloj.t += 10
    assert p.entrar('beto', CLAVE_NUEVA).ok
    # Desactivar o candado: el enlace pendiente no sirve.
    for campo, valor in (('activo', False), ('candado', True)):
        t3 = invitaciones.emitir(alm.base, 'beto', 'restablecer', 'luis', ahora=reloj.t)
        puerta.poner_campo(alm.base, 'beto', campo, valor)
        assert invitaciones.consultar(alm.base, t3, reloj.t) is None, campo
        try:
            invitaciones.usar(alm.base, t3, CLAVE_NUEVA, reloj.t)
            raise AssertionError(f'{campo}: el enlace no debió servir')
        except puerta.ErrorCuenta:
            pass
        puerta.poner_campo(alm.base, 'beto', campo, not valor)
    # Las vencidas se limpian al emitir.
    invitaciones.emitir(alm.base, 'ana', 'restablecer', 'luis', ahora=reloj.t + 10 ** 6)
    inv = alm.base.leer(invitaciones.RUTA)[0]['invitaciones']
    assert len(inv) == 1


def prueba_correo():
    cuerpo = correo.cuerpo_resend('HDA <noreply@mail.hopdesk.app>', 'a@b.test', 'S', '<p>h</p>', 't')
    import json
    d = json.loads(cuerpo)
    assert d['to'] == ['a@b.test'], 'to es una lista de textos, no una lista dentro de otra'
    assert 'reply_to' not in d and 'headers' not in d
    assert correo.modo({}) == 'sin_llave' and correo.modo({'resend_api_key': 'x'}) == 'sin_llave'
    assert correo.modo({'resend_api_key': 'sandbox'}) == 'sandbox'
    assert correo.modo({'resend_api_key': 're_abcdefgh12'}) == 'live'
    f = ResendFalso()
    assert correo.enviar({}, 'a@b.test', 's', 'h', 't', post=f) == correo.Envio(False, 'sin_llave')
    assert correo.enviar({'resend_api_key': 'sandbox'}, 'a@b.test', 's', 'h', 't', post=f).ok
    assert not f.envios, 'sin llave o en sandbox no se manda nada'
    r = correo.enviar({'resend_api_key': 're_abcdefgh12'}, 'a@b.test', 's', 'h', 't', post=f)
    assert r.ok and f.envios[0][0] == correo.ENDPOINT and f.envios[0][2] == 're_abcdefgh12'
    with contextlib.redirect_stderr(_ERR):
        r = correo.enviar({'resend_api_key': 're_abcdefgh12'}, 'a@b.test', 's', 'h', 't',
                          post=ResendFalso(422))
    assert not r.ok and r.modo == 'error' and r.detalle == '422'
    assert 're_abcdefgh12' not in _ERR.getvalue()
    a, h, t = correo.mensaje_invitacion('invitacion', 'beto', 'Beto <script>', 'luis', BASE + '/invitacion?t=XYZ')
    assert 'XYZ' in t and 'beto' in t and '<script>' not in h and '&lt;script&gt;' in h
    alm = pp._almacen()
    try:
        correo.guardar_llave(alm, 'no-es-llave')
        raise AssertionError('una llave mal formada no se guarda')
    except ValueError:
        pass
    correo.guardar_llave(alm, 're_abcdefgh12')
    assert correo.modo(correo.ajustes(alm)) == 'live'


def prueba_usuarios_permisos_y_reglas():
    p, alm, notas, c, reloj, falso = _montar()
    assert repo.puede('administrador', uw.PERMISO) and not repo.puede('operador', uw.PERMISO)
    try:
        c.accion(OPER, {'accion': 'invitar', 'usuario': 'x', 'rol': 'lector'}, BASE)
        raise AssertionError('un operador no administra usuarios')
    except PermissionError:
        pass
    try:
        c.accion(None, {'accion': 'invitar'}, BASE)
        raise AssertionError('sin sesión no')
    except PermissionError:
        pass
    m, cl, enlace = c.accion(ADMIN, {'accion': 'invitar', 'usuario': 'otro', 'rol': 'administrador'}, BASE)
    assert cl == 'aviso' and not enlace and 'otro' not in c.padron()['usuarios']
    # Sin correo configurado: se crea pendiente y el enlace se muestra.
    m, cl, enlace = c.accion(ADMIN, {'accion': 'invitar', 'usuario': 'Beto', 'rol': 'lector',
                                     'nombre': 'Beto', 'correo': 'beto@ejemplo.test'}, BASE)
    assert cl == 'bien' and enlace.startswith(BASE + '/invitacion?t='), (m, enlace)
    assert uw.estado_de(c.padron()['usuarios']['beto']) == 'pendiente'
    assert invitaciones.consultar(alm.base, _token_de(enlace), reloj.t)['usuario'] == 'beto'
    # Las de administrador y la propia no se tocan.
    for acc in ('rol', 'desactivar', 'candado', 'restablecer'):
        m, cl, _ = c.accion(ADMIN, {'accion': acc, 'usuario': 'luis', 'rol': 'lector'}, BASE)
        assert cl == 'aviso', acc
    assert c.padron()['usuarios']['luis']['rol'] == 'administrador'
    assert c.padron()['usuarios']['luis']['activo'] is True
    # Rol, desactivar (anula el enlace), activar, candado.
    m, cl, _ = c.accion(ADMIN, {'accion': 'rol', 'usuario': 'ana', 'rol': 'administrador'}, BASE)
    assert cl == 'aviso' and c.padron()['usuarios']['ana']['rol'] == 'operador'
    c.accion(ADMIN, {'accion': 'rol', 'usuario': 'ana', 'rol': 'lector'}, BASE)
    assert c.padron()['usuarios']['ana']['rol'] == 'lector'
    c.accion(ADMIN, {'accion': 'desactivar', 'usuario': 'beto'}, BASE)
    assert invitaciones.consultar(alm.base, _token_de(enlace), reloj.t) is None
    m, cl, e2 = c.accion(ADMIN, {'accion': 'reenviar', 'usuario': 'beto'}, BASE)
    assert cl == 'aviso' and not e2, 'desactivada: no se reenvía'
    c.accion(ADMIN, {'accion': 'activar', 'usuario': 'beto'}, BASE)
    assert invitaciones.consultar(alm.base, _token_de(enlace), reloj.t) is None, \
        'reactivar no revive el enlace anterior'
    m, cl, e3 = c.accion(ADMIN, {'accion': 'reenviar', 'usuario': 'beto'}, BASE)
    assert cl == 'bien' and e3
    c.accion(ADMIN, {'accion': 'candado', 'usuario': 'ana'}, BASE)
    assert not p.entrar('ana', pp.CLAVE_ANA).ok
    c.accion(ADMIN, {'accion': 'quitar_candado', 'usuario': 'ana'}, BASE)
    assert p.entrar('ana', pp.CLAVE_ANA).ok
    m, cl, e4 = c.accion(ADMIN, {'accion': 'restablecer', 'usuario': 'ana'}, BASE)
    assert e4 and invitaciones.consultar(alm.base, _token_de(e4), reloj.t)['tipo'] == 'restablecer'
    assert c.accion(ADMIN, {'accion': 'borrar', 'usuario': 'ana'}, BASE)[1] == 'aviso'
    assert c.accion(ADMIN, {'accion': 'rol', 'usuario': 'nadie', 'rol': 'lector'}, BASE)[1] == 'aviso'
    # La bitácora: quién, qué; nunca el enlace.
    actos = [n[0] for n in notas]
    assert 'alta_usuario' in actos and 'invitacion' in actos and 'cambio_usuario' in actos
    for e in (enlace, e3, e4):
        assert _token_de(e) not in repr(notas)
    assert all(n[1] == 'luis' for n in notas if n[0] in ('alta_usuario', 'invitacion', 'cambio_usuario'))


def prueba_usuarios_con_correo():
    p, alm, notas, c, reloj, falso = _montar(con_correo='re_abcdefgh12')
    m, cl, enlace = c.accion(ADMIN, {'accion': 'invitar', 'usuario': 'carla', 'rol': 'operador',
                                     'nombre': 'Carla', 'correo': 'carla@ejemplo.test'}, BASE)
    assert cl == 'bien' and not enlace and 'carla@ejemplo.test' in m, (m, enlace)
    import json
    d = json.loads(falso.envios[0][1])
    assert d['to'] == ['carla@ejemplo.test'] and BASE + '/invitacion?t=' in d['text']
    # Sin correo en la cuenta: el enlace se muestra aunque haya llave.
    m, cl, enlace = c.accion(ADMIN, {'accion': 'invitar', 'usuario': 'dani', 'rol': 'lector'}, BASE)
    assert enlace and len(falso.envios) == 1
    # Resend falla: se dice y se muestra el enlace.
    p2, alm2, _, c2, _, f2 = _montar(con_correo='re_abcdefgh12', estado=500)
    with contextlib.redirect_stderr(_ERR):
        m, cl, enlace = c2.accion(ADMIN, {'accion': 'invitar', 'usuario': 'eva', 'rol': 'lector',
                                          'correo': 'eva@ejemplo.test'}, BASE)
    assert enlace and 'no se pudo' in m


def prueba_mi_cuenta():
    p, alm, notas, c, reloj, _ = _montar()
    vieja = p.entrar('ana', pp.CLAVE_ANA).cookie
    ses = p.verificar(vieja)[0]
    ok, m, _ = c.cambiar_propia(ses, {'actual': 'mala', 'nueva': CLAVE_NUEVA, 'repetir': CLAVE_NUEVA})
    assert not ok
    ok, m, _ = c.cambiar_propia(ses, {'actual': pp.CLAVE_ANA, 'nueva': CLAVE_NUEVA, 'repetir': 'otra-distinta-1'})
    assert not ok and 'coinciden' in m
    ok, m, _ = c.cambiar_propia(ses, {'actual': pp.CLAVE_ANA, 'nueva': 'corta', 'repetir': 'corta'})
    assert not ok
    reloj.t += 5
    ok, m, nueva = c.cambiar_propia(ses, {'actual': pp.CLAVE_ANA, 'nueva': CLAVE_NUEVA, 'repetir': CLAVE_NUEVA})
    assert ok and nueva
    assert p.verificar(vieja) == (None, 'contrasena_cambiada')
    assert p.verificar(nueva)[0].usuario == 'ana'
    assert p.entrar('ana', CLAVE_NUEVA).ok and not p.entrar('ana', pp.CLAVE_ANA).ok
    # La actual equivocada cuenta en el tope de intentos.
    ses = p.verificar(nueva)[0]
    for _ in range(puerta.FALLOS_N):
        c.cambiar_propia(ses, {'actual': 'mala', 'nueva': CLAVE_NUEVA + 'x', 'repetir': CLAVE_NUEVA + 'x'})
    ok, m, _ = c.cambiar_propia(ses, {'actual': CLAVE_NUEVA, 'nueva': CLAVE_NUEVA + 'x',
                                      'repetir': CLAVE_NUEVA + 'x'})
    assert not ok and 'Espera' in m, m
    assert CLAVE_NUEVA not in repr(notas) and pp.CLAVE_ANA not in repr(notas)


# ---------------------------------------------------------------------------
H = pp.H
ORIGEN = pp.ORIGEN


def _galleta(p, u, c):
    return ('cookie', f'{puerta.COOKIE}={p.entrar(u, c).cookie}')


def prueba_paginas_asgi():
    p, alm, notas, c, reloj, _ = _montar()
    mw = puerta.Middleware(pp.Interior(), p, lambda: False, cuentas=c)
    # Sin sesión: /usuarios y /cuenta dan la entrada; su POST, 401 o 403.
    for ruta in ('/usuarios', '/cuenta'):
        st, _, cuerpo = H(mw, ruta)
        assert st == 200 and b'name="contrasena"' in cuerpo, ruta
    assert H(mw, '/usuarios', 'POST', [ORIGEN], b'accion=invitar')[0] == 401
    admin = _galleta(p, 'luis', pp.CLAVE_LUIS)
    oper = _galleta(p, 'ana', pp.CLAVE_ANA)
    st, _, cuerpo = H(mw, '/usuarios', cabeceras=[oper])
    assert st == 403 and b'<table>' not in cuerpo, 'operador: 403 sin la lista'
    st, _, cuerpo = H(mw, '/usuarios', cabeceras=[admin])
    assert st == 200 and b'<table>' in cuerpo and b'ana' in cuerpo and b'scrypt' not in cuerpo
    # POST sin Origin propio: 403 y nada cambia.
    from urllib.parse import urlencode
    form = urlencode({'accion': 'invitar', 'usuario': 'fer', 'rol': 'lector'}).encode()
    assert H(mw, '/usuarios', 'POST', [admin], form)[0] == 403
    assert H(mw, '/usuarios', 'POST', [admin, ('origin', 'https://malo.test')], form)[0] == 403
    assert 'fer' not in c.padron()['usuarios']
    st, _, cuerpo = H(mw, '/usuarios', 'POST', [admin, ORIGEN], form)
    assert st == 200 and b'/invitacion?t=' in cuerpo
    enlace = cuerpo.split(b'<p class="enlace">')[1].split(b'</p>')[0].decode().replace('&amp;', '&')
    assert enlace.startswith(f'https://{pp.HOST}/invitacion?t=')
    token = enlace.split('t=', 1)[1]
    st, _, _ = H(mw, '/usuarios', 'POST', [oper, ORIGEN], form)
    assert st == 403
    # La invitación: GET muestra el formulario; POST pone la contraseña y entra.
    import prueba_puerta as _pp

    async def _get(ruta, qs):
        sc = _pp._scope_http(ruta)
        sc['query_string'] = qs.encode()
        msgs = []

        async def rec():
            return {'type': 'http.request', 'body': b'', 'more_body': False}

        async def env(m):
            msgs.append(m)
        await mw(sc, rec, env)
        return next(m for m in msgs if m['type'] == 'http.response.start')['status'], \
            b''.join(m.get('body', b'') for m in msgs if m['type'] == 'http.response.body')
    st, cuerpo = asyncio.run(_get('/invitacion', 't=' + token))
    assert st == 200 and b'name="nueva"' in cuerpo and b'fer' in cuerpo
    assert asyncio.run(_get('/invitacion', 't=malo'))[0] == 410
    f = urlencode({'t': token, 'nueva': CLAVE_NUEVA, 'repetir': 'otra-distinta-1'}).encode()
    st, _, cuerpo = H(mw, '/invitacion', 'POST', [ORIGEN], f)
    assert st == 400 and b'coinciden' in cuerpo
    f = urlencode({'t': token, 'nueva': CLAVE_NUEVA, 'repetir': CLAVE_NUEVA}).encode()
    assert H(mw, '/invitacion', 'POST', [], f)[0] == 403, 'sin Origin no'
    st, cab, _ = H(mw, '/invitacion', 'POST', [ORIGEN], f)
    assert st == 303 and cab['location'] == ['./']
    galleta, crudo = pp._cookie_de_respuesta(cab)
    assert 'HttpOnly' in crudo and p.verificar(galleta)[0].usuario == 'fer'
    assert H(mw, '/invitacion', 'POST', [ORIGEN], f)[0] == 410, 'un solo uso'
    # Mi cuenta por ASGI.
    st, _, cuerpo = H(mw, '/cuenta', cabeceras=[('cookie', f'{puerta.COOKIE}={galleta}')])
    assert st == 200 and b'name="actual"' in cuerpo
    reloj.t += 5
    f = urlencode({'actual': CLAVE_NUEVA, 'nueva': CLAVE_NUEVA + 'z', 'repetir': CLAVE_NUEVA + 'z'}).encode()
    st, cab, _ = H(mw, '/cuenta', 'POST', [ORIGEN, ('cookie', f'{puerta.COOKIE}={galleta}')], f)
    nueva, _ = pp._cookie_de_respuesta(cab)
    assert st == 200 and nueva and p.verificar(nueva)[0].usuario == 'fer'
    assert p.verificar(galleta)[0] is None
    for secreto in (token, CLAVE_NUEVA):
        assert secreto not in repr(notas), 'algo sensible en la bitácora'


def prueba_script_correo():
    alm = pp._almacen()
    rc, out = pp._script(alm, ['correo'], ['re_llave-secreta-123'])
    assert rc == 0 and 're_llave-secreta-123' not in out
    assert correo.modo(correo.ajustes(alm)) == 'live'
    rc, out = pp._script(alm, ['correo'], ['mala'])
    assert rc == 1 and correo.ajustes(alm)['resend_api_key'] == 're_llave-secreta-123'


def correr() -> bool:
    casos = [prueba_invitaciones, prueba_correo, prueba_usuarios_permisos_y_reglas,
             prueba_usuarios_con_correo, prueba_mi_cuenta, prueba_paginas_asgi,
             prueba_script_correo]
    fallos = 0
    viejo = repo.cliente_actual
    try:
        for p in casos:
            try:
                with contextlib.redirect_stderr(_ERR):
                    p()
                print(f'  ok     {p.__name__}')
            except Exception as e:   # noqa: BLE001 — se reporta y se sigue
                fallos += 1
                print(f'  FALLA  {p.__name__}: {type(e).__name__}: {e}')
    finally:
        repo.cliente_actual = viejo
        for d in pp._TEMPS:
            shutil.rmtree(d, ignore_errors=True)
    print(f'\n{len(casos) - fallos} de {len(casos)}')
    return fallos == 0


if __name__ == '__main__':
    raise SystemExit(0 if correr() else 1)
