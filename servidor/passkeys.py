# -*- coding: utf-8 -*-
"""
===============================================================================
 PASSKEYS DE HDA — entrar con huella o Face ID (WebAuthn)
===============================================================================
El mismo diseño que las passkeys de HopDesk (R/passkeys.R), con el RP propio
del dominio de HDA. La contraseña sigue igual; una passkey solo ahorra
teclearla. El teléfono o la laptop guardan una llave privada detrás de su
biometría; el servidor guarda solo la llave pública.

LAS REGLAS
----------
  · APAGADO salvo que exista config/acceso/passkeys_rp.json con un RP válido
    (el dominio en el que se sirve HDA: analytics.hopdesk.app). El RP es
    configuración, nunca se lee de la petición. El origen esperado es
    https://<RP>; el archivo puede fijar otro solo para la máquina de pruebas
    (http://localhost:<puerto>; una IP nunca es un RP válido).
  · El reto es texto firmado con una subllave de la llave maestra:
    azar | momento | propósito | huella del usuario. Vale RETO_S segundos y
    se usa UNA vez: se marca gastado en la tabla con escritura condicional
    ANTES de dar nada. Si ya estaba gastado, o si la escritura falla, es no.
  · Quién entra: el userHandle lleva el nombre de usuario; su huella HMAC
    tiene que ser la de la fila de la passkey, así que la passkey válida de
    otra persona se rechaza. La tabla nunca guarda nombres en texto.
  · Cada uso vuelve a leer la cuenta (activa, sin candado), y una passkey dada
    de alta antes del último cambio de contraseña se rechaza: cambiar la
    contraseña tira todas las passkeys.
  · El contador de firmas tiene que subir, salvo que el aparato mande siempre
    0 (las passkeys sincronizadas de Apple y Google).
  · Tope de intentos: el de la puerta (Intentos), con la huella de la passkey
    como llave, más el freno de todo el proceso.
  · Nada sensible sale: ni la respuesta, ni la llave, ni la cookie en el
    registro del servidor o en la bitácora. Los mensajes dicen el motivo.

DÓNDE VIVE (en el almacén privado, bajo config/)
------------------------------------------------
  acceso/passkeys_rp.json  {"rp_id": "...", "origen": "..." (opcional)}
  acceso/passkeys.json     {"llaves": [...], "usados": {reto: vence}}
===============================================================================
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import struct
from typing import Dict, List, Optional, Tuple

import puerta as pt

RUTA_RP = 'acceso/passkeys_rp.json'
RUTA_TABLA = 'acceso/passkeys.json'
RETO_S = 120
USADOS_S = 2 * 3600
MAX_RESPUESTA = 16384
USUARIO_MAX = 64
MAX_POR_USUARIO = 10
NOMBRE_MAX = 60
PROPOSITOS = {'entrar': 1, 'alta': 2}
_RP_RE = re.compile(r'[a-z0-9]([a-z0-9.-]*[a-z0-9])?')
_IP_RE = re.compile(r'[0-9.]+')
_ORIGEN_RE = re.compile(r'https://[a-z0-9.-]+(:[0-9]{1,5})?|http://localhost(:[0-9]{1,5})?')


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode('ascii')


def _de_b64u(s) -> bytes:
    if not isinstance(s, str):
        raise ValueError('no es texto')
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def rp_de(datos) -> Optional[Dict[str, str]]:
    """{'rp_id', 'origen'} de passkeys_rp.json, o None (apagado)."""
    if not isinstance(datos, dict):
        return None
    rp = str(datos.get('rp_id') or '').strip().lower()
    if not rp or not _RP_RE.fullmatch(rp) or _IP_RE.fullmatch(rp):
        return None
    origen = str(datos.get('origen') or '').strip().lower() or f'https://{rp}'
    if not _ORIGEN_RE.fullmatch(origen):
        return None
    host = origen.split('://', 1)[1].split(':', 1)[0]
    if host != rp and not host.endswith('.' + rp):
        return None
    return {'rp_id': rp, 'origen': origen}


def _tabla_vacia() -> dict:
    return {'llaves': [], 'usados': {}}


def _forma_tabla(actual) -> dict:
    if actual is None:
        return _tabla_vacia()
    if not isinstance(actual, dict) or not isinstance(actual.get('llaves', []), list):
        raise pt.ErrorCuenta(f'{RUTA_TABLA} no tiene la forma esperada; no se toca.')
    return {'llaves': [dict(x) for x in actual.get('llaves') or [] if isinstance(x, dict)],
            'usados': dict(actual.get('usados') or {})}


class Passkeys:
    """Las passkeys encima de una Puerta (su almacén, su llave, su reloj,
    sus intentos y su bitácora)."""

    def __init__(self, p: 'pt.Puerta'):
        self.p = p

    # -- configuración --------------------------------------------------------
    def cfg(self) -> Optional[Dict[str, str]]:
        """El RP, o None: apagado (también si no se puede leer la llave)."""
        try:
            datos = self.p._leer(RUTA_RP)
        except Exception as e:                                # noqa: BLE001
            pt._registro(f'passkeys apagadas: no se pudo leer el RP ({type(e).__name__})')
            return None
        c = rp_de(datos)
        if c is None or self._subllave() is None:
            return None
        return c

    def activo_en(self, host: str) -> bool:
        """El botón solo se muestra en el host del RP."""
        c = self.cfg()
        if c is None:
            return False
        h = (host or '').strip().lower().split(':', 1)[0]
        return bool(h) and h == c['origen'].split('://', 1)[1].split(':', 1)[0]

    def _subllave(self) -> Optional[bytes]:
        if self.p._llaves() is None or self.p._llave is None:
            return None
        return pt._subllave(self.p._llave, b'passkey')

    def huella(self, usuario: str) -> Optional[str]:
        return self.p.huella(usuario)

    # -- el reto ----------------------------------------------------------------
    def _reto(self, proposito: str, usuario: str = '') -> bytes:
        llave = self._subllave()
        h = (self.huella(usuario) or '') if usuario else ''
        carga = (secrets.token_bytes(16) + struct.pack('>Q', int(self.p._reloj()))
                 + bytes([PROPOSITOS[proposito]]) + bytes.fromhex(h.ljust(16, '0')[:16]))
        return carga + hmac.new(llave, carga, hashlib.sha256).digest()[:16]

    def _abrir_reto(self, reto: bytes, proposito: str, usuario: str = '') -> Optional[str]:
        """La llave del reto para la tabla de usados, o None si no sirve."""
        llave = self._subllave()
        if llave is None or not isinstance(reto, bytes) or len(reto) != 49:
            return None
        carga, firma = reto[:33], reto[33:]
        if not hmac.compare_digest(firma, hmac.new(llave, carga, hashlib.sha256).digest()[:16]):
            return None
        t = struct.unpack('>Q', carga[16:24])[0]
        ahora = self.p._reloj()
        if not (ahora - RETO_S <= t <= ahora + pt.FUTURO_S):
            return None
        if carga[24] != PROPOSITOS[proposito]:
            return None
        h = (self.huella(usuario) or '') if usuario else ''
        if carga[25:33] != bytes.fromhex(h.ljust(16, '0')[:16]):
            return None
        return hashlib.sha256(reto).hexdigest()[:32]

    def _gastar(self, llave_reto: str) -> bool:
        """Marca el reto como usado con escritura condicional. False si ya
        estaba usado o si no se pudo escribir."""
        from almacen import actualizar_con_reintento
        ahora = self.p._reloj()
        estado = {'nuevo': False}

        def marcar(actual):
            t = _forma_tabla(actual)
            usados = {k: v for k, v in t['usados'].items() if isinstance(v, (int, float)) and v > ahora}
            estado['nuevo'] = llave_reto not in usados
            usados[llave_reto] = int(ahora + USADOS_S)
            t['usados'] = usados
            return t
        try:
            actualizar_con_reintento(self.p._almacen_fn(), RUTA_TABLA, marcar)
        except Exception as e:                                # noqa: BLE001
            pt._registro(f'passkey: no se pudo gastar el reto ({type(e).__name__})')
            return False
        return estado['nuevo']

    @staticmethod
    def _reto_de_respuesta(respuesta: dict) -> Optional[bytes]:
        try:
            cd = json.loads(_de_b64u(respuesta['response']['clientDataJSON']).decode('utf-8'))
            return _de_b64u(cd['challenge'])
        except Exception:                                    # noqa: BLE001
            return None

    @staticmethod
    def _leer_respuesta(texto) -> Optional[dict]:
        if not isinstance(texto, str) or not texto or len(texto) > MAX_RESPUESTA:
            return None
        try:
            r = json.loads(texto)
        except Exception:                                    # noqa: BLE001
            return None
        return r if isinstance(r, dict) and isinstance(r.get('response'), dict) else None

    # -- la tabla -----------------------------------------------------------------
    def _llaves_tabla(self) -> List[dict]:
        t = self.p._leer(RUTA_TABLA, forzar=True)
        return _forma_tabla(t)['llaves']

    def de_usuario(self, usuario: str) -> List[dict]:
        """Las passkeys de `usuario` para mostrarlas (sin la llave pública).
        Si la tabla no se puede leer, la excepción sube."""
        h = self.huella(usuario)
        return [{'id': x.get('id'), 'nombre': x.get('nombre') or '', 'alta_en': x.get('alta_en'),
                 'ultimo_uso': x.get('ultimo_uso')}
                for x in self._llaves_tabla() if h and x.get('huella') == h]

    # -- entrar -------------------------------------------------------------------
    def opciones_entrada(self) -> Optional[str]:
        """El JSON de navigator.credentials.get(), o None si está apagado."""
        from webauthn import generate_authentication_options, options_to_json
        from webauthn.helpers.structs import UserVerificationRequirement
        c = self.cfg()
        if c is None:
            return None
        o = generate_authentication_options(rp_id=c['rp_id'], challenge=self._reto('entrar'),
                                            timeout=RETO_S * 1000,
                                            user_verification=UserVerificationRequirement.REQUIRED)
        return options_to_json(o)

    def entrar(self, texto) -> 'pt.Resultado':
        """Una respuesta de navigator.credentials.get() -> Resultado con cookie."""
        from webauthn import verify_authentication_response
        c = self.cfg()
        if c is None:
            return pt.Resultado(False, 'no_disponible')
        r = self._leer_respuesta(texto)
        cred_id = r.get('id') if r else None
        if not isinstance(cred_id, str) or not cred_id:
            return pt.Resultado(False, 'incorrecto')
        ahora = self.p._reloj()
        hp = 'pk:' + hashlib.sha256(cred_id.encode('utf-8')).hexdigest()[:16]
        espera = self.p.intentos.espera(hp, ahora)
        if espera > 0:
            pt._registro('passkey en espera')
            return pt.Resultado(False, 'espera', int(espera + 0.999))

        def no(motivo: str) -> 'pt.Resultado':
            self.p.intentos.fallo(hp, ahora)
            pt._registro(f'passkey rechazada: {motivo}')
            self.p._anotar('entrada_fallida', '(passkey)', {'motivo': f'passkey_{motivo}'})
            return pt.Resultado(False, 'incorrecto')

        try:
            usuario = _de_b64u(r['response'].get('userHandle') or '').decode('utf-8')
        except Exception:                                    # noqa: BLE001
            return no('usuario')
        usuario = pt.normalizar_usuario(usuario)
        if not usuario or len(usuario.encode('utf-8')) > USUARIO_MAX or not pt.usuario_valido(usuario):
            return no('usuario')
        reto = self._reto_de_respuesta(r)
        llave_reto = self._abrir_reto(reto, 'entrar') if reto else None
        if llave_reto is None:
            return no('reto')
        try:
            llaves = self._llaves_tabla()
            padron = self.p._leer(pt.RUTA_PADRON, forzar=True)
        except Exception as e:                                # noqa: BLE001
            pt._registro(f'passkey negada: no se pudo leer la tabla o el padrón ({type(e).__name__})')
            return pt.Resultado(False, 'no_disponible')
        fila = next((x for x in llaves if x.get('id') == cred_id), None)
        if fila is None:
            return no('desconocida')
        if fila.get('huella') != self.huella(usuario):
            return no('otra_persona')
        cuenta = pt._cuenta_vigente(padron, usuario) if padron is not None else None
        if cuenta is None:
            return no('cuenta')
        if int(fila.get('alta_en') or 0) < int(cuenta.get('contrasena_en') or 0):
            return no('contrasena_cambiada')
        try:
            v = verify_authentication_response(
                credential=r, expected_challenge=reto, expected_rp_id=c['rp_id'],
                expected_origin=c['origen'], credential_public_key=_de_b64u(fila.get('llave') or ''),
                credential_current_sign_count=int(fila.get('contador') or 0),
                require_user_verification=True)
        except Exception as e:                                # noqa: BLE001
            return no(f'firma ({type(e).__name__})')
        if not self._gastar(llave_reto):
            return no('reto_usado')
        self._anotar_uso(cred_id, int(v.new_sign_count), int(ahora))
        self.p.intentos.acierto(hp)
        ll = self.p._llaves()
        t = int(ahora)
        cookie = pt.firmar(ll[0], {'u': usuario, 'j': secrets.token_hex(16), 'p': t, 'e': t})
        pt._registro(f'entrada con passkey: {usuario}')
        self.p._anotar('entrada', usuario, {'rol': cuenta.get('rol'), 'con': 'passkey'})
        return pt.Resultado(True, 'ok', cookie=cookie, usuario=usuario)

    def _anotar_uso(self, cred_id: str, contador: int, t: int) -> None:
        from almacen import actualizar_con_reintento

        def poner(actual):
            tb = _forma_tabla(actual)
            for x in tb['llaves']:
                if x.get('id') == cred_id:
                    x['contador'] = max(int(x.get('contador') or 0), contador)
                    x['ultimo_uso'] = t
            return tb
        try:
            actualizar_con_reintento(self.p._almacen_fn(), RUTA_TABLA, poner)
        except Exception as e:                                # noqa: BLE001
            pt._registro(f'passkey: no se pudo anotar el uso ({type(e).__name__})')

    # -- dar de alta (con sesión) ---------------------------------------------------
    def opciones_alta(self, usuario: str) -> Optional[str]:
        from webauthn import generate_registration_options, options_to_json
        from webauthn.helpers.cose import COSEAlgorithmIdentifier
        from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
                                              ResidentKeyRequirement, UserVerificationRequirement)
        c = self.cfg()
        if c is None or not pt.usuario_valido(usuario):
            return None
        ya = self.de_usuario(usuario)
        o = generate_registration_options(
            rp_id=c['rp_id'], rp_name='HDA', user_id=usuario.encode('utf-8'), user_name=usuario,
            user_display_name=usuario, challenge=self._reto('alta', usuario), timeout=RETO_S * 1000,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED,
                user_verification=UserVerificationRequirement.REQUIRED),
            exclude_credentials=[PublicKeyCredentialDescriptor(id=_de_b64u(x['id'])) for x in ya if x.get('id')],
            supported_pub_key_algs=[COSEAlgorithmIdentifier.ECDSA_SHA_256,
                                    COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256])
        return options_to_json(o)

    def alta(self, usuario: str, texto, nombre: str = '') -> str:
        """Guarda la passkey de una respuesta de navigator.credentials.create().
        '' si quedó, o el motivo del no."""
        from almacen import actualizar_con_reintento
        from webauthn import verify_registration_response
        from webauthn.helpers.cose import COSEAlgorithmIdentifier
        c = self.cfg()
        if c is None:
            return 'apagado'
        r = self._leer_respuesta(texto)
        if r is None:
            return 'respuesta'
        reto = self._reto_de_respuesta(r)
        llave_reto = self._abrir_reto(reto, 'alta', usuario) if reto else None
        if llave_reto is None:
            return 'reto'
        try:
            v = verify_registration_response(
                credential=r, expected_challenge=reto, expected_rp_id=c['rp_id'], expected_origin=c['origen'],
                require_user_verification=True,
                supported_pub_key_algs=[COSEAlgorithmIdentifier.ECDSA_SHA_256,
                                        COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256])
        except Exception as e:                                # noqa: BLE001
            pt._registro(f'alta de passkey rechazada: {type(e).__name__}')
            return 'firma'
        if not self._gastar(llave_reto):
            return 'reto_usado'
        h = self.huella(usuario)
        t = int(self.p._reloj())
        fila = {'id': _b64u(v.credential_id), 'huella': h, 'llave': _b64u(v.credential_public_key),
                'contador': int(v.sign_count), 'alta_en': t, 'ultimo_uso': None,
                'nombre': re.sub(r'\s+', ' ', str(nombre or '')).strip()[:NOMBRE_MAX]}
        estado = {'motivo': ''}

        def agregar(actual):
            tb = _forma_tabla(actual)
            if any(x.get('id') == fila['id'] for x in tb['llaves']):
                estado['motivo'] = 'repetida'
                return tb
            if sum(1 for x in tb['llaves'] if x.get('huella') == h) >= MAX_POR_USUARIO:
                estado['motivo'] = 'tope'
                return tb
            estado['motivo'] = ''
            tb['llaves'].append(fila)
            return tb
        try:
            actualizar_con_reintento(self.p._almacen_fn(), RUTA_TABLA, agregar)
        except Exception as e:                                # noqa: BLE001
            pt._registro(f'alta de passkey: no se pudo guardar ({type(e).__name__})')
            return 'no_disponible'
        if estado['motivo']:
            return estado['motivo']
        pt._registro(f'alta de passkey: {usuario}')
        self.p._anotar('passkey_alta', usuario, {'nombre': fila['nombre']})
        return ''

    # -- quitar -------------------------------------------------------------------
    def quitar(self, usuario: str, autor: str, cred_id: Optional[str] = None) -> int:
        """Quita una passkey de `usuario` (o todas si cred_id es None). Devuelve
        cuántas quitó; la excepción sube si no se pudo escribir."""
        from almacen import actualizar_con_reintento
        h = self.huella(usuario)
        estado = {'n': 0}

        def filtrar(actual):
            tb = _forma_tabla(actual)
            antes = len(tb['llaves'])
            tb['llaves'] = [x for x in tb['llaves']
                            if not (x.get('huella') == h and (cred_id is None or x.get('id') == cred_id))]
            estado['n'] = antes - len(tb['llaves'])
            return tb
        if not h:
            return 0
        actualizar_con_reintento(self.p._almacen_fn(), RUTA_TABLA, filtrar)
        if estado['n']:
            self.p._anotar('passkeys_quitadas', autor, {'usuario': usuario, 'cuantas': estado['n']})
        return estado['n']
