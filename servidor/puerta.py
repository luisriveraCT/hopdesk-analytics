# -*- coding: utf-8 -*-
"""
===============================================================================
 LA PUERTA DE HDA — cuentas propias, sin la identidad de la plataforma
===============================================================================
HDA se publica como contenido PÚBLICO (Connect Cloud hoy, otro sitio mañana):
cualquiera llega a la URL. Lo único que ve sin cuenta es la página de entrada.
El tablero, los archivos de `/datos/` y el websocket de Shiny exigen una
sesión válida, y la sesión solo la da una contraseña de una cuenta del padrón.

No se usa la identidad de Posit ni de Connect, a propósito: la app se va a
mudar, y las cuentas, la llave y las sesiones se mudan con el bucket.

DÓNDE VIVE CADA COSA (todo en el almacén privado, bajo config/)
---------------------------------------------------------------
  acceso/llave.json     la llave maestra (HDA_LLAVE). La crea el script
                        alta_usuario.py la primera vez. Nunca se imprime ni va
                        al repositorio ni al entorno de la plataforma.
  acceso/usuarios.json  el padrón: una cuenta por persona, con su rol
                        (repositorio.ROLES), su contraseña con scrypt, si está
                        activa y el candado de emergencia.
  acceso/sesiones.json  las sesiones revocadas con «Salir».
La ruta `/datos/` no puede entregar nada de config/ (datos.llave_permitida).

LAS REGLAS (las mismas de HopDesk)
----------------------------------
  · Contraseña con scrypt y sal por cuenta. No se guarda, no se registra y
    nunca viaja en la URL: la entrada es un POST.
  · Tope de intentos por la huella HMAC del nombre tecleado (nunca el texto):
    5 fallas, y desde ahí cada falla espera 30 s, 2 min, 10 min y 30 min.
    Durante la espera la contraseña no se revisa. Una fila se olvida 24 h
    después de su última falla; máximo 5000 filas. Además, más de 30 fallas
    en un minuto en todo el proceso frenan a todos hasta que pase el minuto.
  · La sesión es una cookie firmada con HMAC (HttpOnly; Secure; SameSite=Lax)
    que solo lleva la identidad. Vale 12 h desde el último uso y 24 h desde
    que se tecleó la contraseña. En cada uso se vuelve a revisar la cuenta:
    activa, sin candado, sin cambio de contraseña posterior y no revocada.
  · El padrón y las revocadas se leen con una caché de TTL_PADRON segundos:
    un candado o un «Salir» hechos en otro proceso valen en ese tiempo como
    mucho (en este proceso, al instante).
  · SI UNA LECTURA FALLA, NO ENTRA. Una lectura fallida nunca es «no hay
    usuarios» ni «no hay revocadas».
  · La entrada, la salida y el websocket revisan que Origin sea el propio
    host: otra página no puede entrar, salir ni abrir la sesión por ti.

Con ANALITICA_TABLERO_LOCAL=1 (actualizar.py --ver, en tu máquina) la puerta
no actúa, igual que antes.
===============================================================================
"""
import base64
import datetime as dt
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sys
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

RUTA_LLAVE = 'acceso/llave.json'
RUTA_PADRON = 'acceso/usuarios.json'
RUTA_SESIONES = 'acceso/sesiones.json'

COOKIE = 'hda_sesion'
DESLIZANTE_S = 12 * 3600
ABSOLUTO_S = 24 * 3600
RENOVAR_S = 600            # la cookie se vuelve a emitir si su emisión tiene más de esto
FUTURO_S = 300             # tolerancia de reloj

FALLOS_N = 5
ESPERAS_S = (30, 120, 600, 1800)
FALLOS_MINUTO = 30
OLVIDO_S = 24 * 3600
MAX_FILAS = 5000

TTL_PADRON = 15.0
FALLIDAS_POR_HORA = 20
MAX_CUERPO = 4096
CONTRASENA_MIN = 10
CONTRASENA_MAX = 256
SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_LARGO = 2 ** 15, 8, 1, 32
SCRYPT_MAXMEM = 64 * 1024 * 1024

USUARIO_RE = re.compile(r'[a-z0-9][a-z0-9._-]{0,63}')
CORREO_RE = re.compile(r'[^@\s<>"\',;]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}')
_LLAVE_RE = re.compile(r'[0-9a-f]{64}')


def _registro(texto: str) -> None:
    print(f'[HDA] {texto}', file=sys.stderr, flush=True)


def normalizar_usuario(texto) -> str:
    return texto.strip().lower() if isinstance(texto, str) else ''


def usuario_valido(usuario: str) -> bool:
    return bool(USUARIO_RE.fullmatch(usuario or ''))


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode('ascii')


def _de_b64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def ahora_iso(t: Optional[float] = None) -> str:
    t = time.time() if t is None else t
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec='seconds')


# ---------------------------------------------------------------------------
# Contraseñas
# ---------------------------------------------------------------------------
def hash_contrasena(contrasena: str) -> str:
    sal = os.urandom(16)
    h = hashlib.scrypt(contrasena.encode('utf-8'), salt=sal, n=SCRYPT_N, r=SCRYPT_R,
                       p=SCRYPT_P, dklen=SCRYPT_LARGO, maxmem=SCRYPT_MAXMEM)
    return f'scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64u(sal)}${_b64u(h)}'


def revisar_contrasena(contrasena: str, guardado) -> bool:
    try:
        tipo, n, r, p, sal, h = guardado.split('$')
        if tipo != 'scrypt':
            return False
        n, r, p = int(n), int(r), int(p)
        if not (2 ** 14 <= n <= 2 ** 20 and 1 <= r <= 16 and 1 <= p <= 4):
            return False
        esperado = _de_b64u(h)
        calc = hashlib.scrypt(contrasena.encode('utf-8'), salt=_de_b64u(sal), n=n, r=r,
                              p=p, dklen=len(esperado), maxmem=SCRYPT_MAXMEM)
        return hmac.compare_digest(calc, esperado)
    except Exception:                                        # noqa: BLE001
        return False


def problema_contrasena(contrasena) -> Optional[str]:
    """Por qué una contraseña nueva no sirve, o None."""
    if not isinstance(contrasena, str) or len(contrasena) < CONTRASENA_MIN:
        return f'La contraseña debe tener al menos {CONTRASENA_MIN} caracteres.'
    if len(contrasena) > CONTRASENA_MAX:
        return f'La contraseña no puede pasar de {CONTRASENA_MAX} caracteres.'
    return None


_FICTICIO = {'h': None}


def _gastar_como_si_revisara(contrasena: str) -> None:
    """Para una cuenta que no existe: el mismo trabajo que una revisión real,
    para que el tiempo de respuesta no diga qué nombres existen."""
    if _FICTICIO['h'] is None:
        _FICTICIO['h'] = hash_contrasena(secrets.token_hex(16))
    revisar_contrasena(contrasena or '', _FICTICIO['h'])


# ---------------------------------------------------------------------------
# La llave y las subllaves
# ---------------------------------------------------------------------------
def llave_de_datos(datos) -> Optional[bytes]:
    v = (datos or {}).get('llave') if isinstance(datos, dict) else None
    return bytes.fromhex(v) if isinstance(v, str) and _LLAVE_RE.fullmatch(v) else None


def crear_llave(almacen) -> bool:
    """Crea la llave si no existe. True si la creó, False si ya había una.
    Nunca la imprime ni la devuelve."""
    from almacen import ConflictoDeEscritura
    datos, _ = almacen.leer(RUTA_LLAVE)
    if datos is not None:
        if llave_de_datos(datos) is None:
            raise RuntimeError(f'{RUTA_LLAVE} existe pero no tiene una llave válida; '
                               'no se sobrescribe.')
        return False
    try:
        almacen.escribir(RUTA_LLAVE, {'llave': secrets.token_hex(32),
                                      'creada': ahora_iso()}, None)
    except ConflictoDeEscritura:
        return False
    return True


def _subllave(maestra: bytes, proposito: bytes) -> bytes:
    return hmac.new(maestra, b'hda|' + proposito, hashlib.sha256).digest()


# ---------------------------------------------------------------------------
# La cookie
# ---------------------------------------------------------------------------
def firmar(llave: bytes, campos: Dict) -> str:
    cuerpo = _b64u(json.dumps(campos, separators=(',', ':'), sort_keys=True).encode('utf-8'))
    firma = _b64u(hmac.new(llave, cuerpo.encode('ascii'), hashlib.sha256).digest())
    return f'{cuerpo}.{firma}'


def abrir(llave: bytes, texto, ahora: float) -> Optional[Dict]:
    """Los campos de una cookie auténtica y vigente, o None."""
    try:
        if not isinstance(texto, str) or len(texto) > 1024 or texto.count('.') != 1:
            return None
        cuerpo, firma = texto.split('.')
        bueno = _b64u(hmac.new(llave, cuerpo.encode('ascii'), hashlib.sha256).digest())
        if not hmac.compare_digest(firma, bueno):
            return None
        c = json.loads(_de_b64u(cuerpo))
        u, j, p, e = c.get('u'), c.get('j'), c.get('p'), c.get('e')
        if not (isinstance(u, str) and usuario_valido(u) and isinstance(j, str)
                and re.fullmatch(r'[0-9a-f]{32}', j)
                and isinstance(p, int) and isinstance(e, int)):
            return None
        if ahora - p > ABSOLUTO_S or ahora - e > DESLIZANTE_S:
            return None
        if e > ahora + FUTURO_S or p > e + FUTURO_S:
            return None
        return {'u': u, 'j': j, 'p': p, 'e': e}
    except Exception:                                        # noqa: BLE001
        return None


def cookie_de(cabecera: str) -> str:
    for parte in (cabecera or '').split(';'):
        k, _, v = parte.strip().partition('=')
        if k == COOKIE:
            return v
    return ''


def cookie_valor(texto: str, max_age: int, seguro: bool = True) -> str:
    sec = '; Secure' if seguro else ''
    return (f'{COOKIE}={texto}; Path=/; HttpOnly{sec}; SameSite=Lax; '
            f'Max-Age={int(max(0, max_age))}')


def cookie_borrar(seguro: bool = True) -> str:
    return cookie_valor('', 0, seguro)


# ---------------------------------------------------------------------------
# El tope de intentos (en la memoria del proceso)
# ---------------------------------------------------------------------------
class Intentos:
    def __init__(self):
        self.filas: 'OrderedDict[str, dict]' = OrderedDict()
        self.minuto = []
        self._candado = threading.Lock()

    def espera(self, huella: str, ahora: float) -> float:
        with self._candado:
            recientes = [t for t in self.minuto if ahora - t < 60]
            if len(recientes) >= FALLOS_MINUTO:
                return max(1.0, 60 - (ahora - min(recientes)))
            f = self.filas.get(huella)
            if not f or f['hasta'] is None:
                return 0.0
            return max(0.0, f['hasta'] - ahora)

    def fallo(self, huella: str, ahora: float) -> None:
        with self._candado:
            self.minuto = [t for t in self.minuto if ahora - t < 60] + [ahora]
            for h in [h for h, f in self.filas.items() if ahora - f['ultimo'] > OLVIDO_S]:
                del self.filas[h]
            f = self.filas.pop(huella, None) or {'fallos': 0, 'nivel': 0, 'hasta': None}
            f['fallos'] += 1
            f['ultimo'] = ahora
            if f['fallos'] >= FALLOS_N:
                f['nivel'] = min(f['nivel'] + 1, len(ESPERAS_S))
                f['hasta'] = ahora + ESPERAS_S[f['nivel'] - 1]
            self.filas[huella] = f
            while len(self.filas) > MAX_FILAS:
                self.filas.popitem(last=False)

    def acierto(self, huella: str) -> None:
        with self._candado:
            self.filas.pop(huella, None)


# ---------------------------------------------------------------------------
# La sesión
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Sesion:
    usuario: str
    rol: str
    cliente: str
    jti: str
    contrasena_en: int
    emitida: int


@dataclass(frozen=True)
class Resultado:
    ok: bool
    motivo: str = ''           # ok | incorrecto | espera | no_disponible
    espera_s: int = 0
    cookie: str = ''
    usuario: str = ''


def _cuenta_vigente(padron, usuario: str) -> Optional[dict]:
    if not isinstance(padron, dict):
        return None
    c = (padron.get('usuarios') or {}).get(usuario)
    if not isinstance(c, dict) or c.get('activo') is not True or c.get('candado') is True:
        return None
    return c


class Puerta:
    """Todo lo que decide quién entra. `almacen_fn()` da el almacén."""

    def __init__(self, almacen_fn: Callable, reloj: Callable[[], float] = time.time,
                 ttl: float = TTL_PADRON, bitacora: Optional[Callable] = None):
        self._almacen_fn = almacen_fn
        self._reloj = reloj
        self._ttl = ttl
        self._bitacora = bitacora
        self._llave: Optional[bytes] = None
        self._cache: Dict[str, Tuple[object, float]] = {}
        self._candado = threading.Lock()
        self.intentos = Intentos()
        self._fallidas = []

    # -- lecturas -----------------------------------------------------------
    def _llaves(self) -> Optional[Tuple[bytes, bytes]]:
        """(sesión, huella), o None si no hay llave todavía. Solo se guarda en
        memoria una lectura buena; una que falla se reintenta la próxima vez."""
        if self._llave is None:
            try:
                datos, _ = self._almacen_fn().leer(RUTA_LLAVE)
            except Exception as e:                            # noqa: BLE001
                _registro(f'no se pudo leer la llave ({type(e).__name__})')
                return None
            llave = llave_de_datos(datos)
            if llave is None:
                _registro('no hay llave: corre servidor/alta_usuario.py --primer-admin')
                return None
            self._llave = llave
        return _subllave(self._llave, b'sesion'), _subllave(self._llave, b'huella')

    def _leer(self, ruta: str, forzar: bool = False):
        """El contenido de `ruta` con caché de TTL. Si falla, la excepción sube:
        quien llama niega."""
        t = self._reloj()
        with self._candado:
            ent = self._cache.get(ruta)
            if ent and not forzar and t - ent[1] < self._ttl:
                return ent[0]
        datos, _ = self._almacen_fn().leer(ruta)
        with self._candado:
            self._cache[ruta] = (datos, t)
        return datos

    def olvidar_cache(self) -> None:
        with self._candado:
            self._cache.clear()

    def cuenta_vigente(self, usuario: str) -> Optional[dict]:
        """La cuenta activa y sin candado de `usuario`, o None. Si el padrón no
        se puede leer, la excepción sube (quien llama niega)."""
        return _cuenta_vigente(self._leer(RUTA_PADRON), usuario)

    def huella(self, usuario: str) -> Optional[str]:
        ll = self._llaves()
        if ll is None:
            return None
        return hmac.new(ll[1], usuario.encode('utf-8'), hashlib.sha256).hexdigest()[:16]

    # -- la cookie de una petición -----------------------------------------
    def verificar(self, texto: str) -> Tuple[Optional[Sesion], str]:
        """(Sesion, '') o (None, motivo). Sin una firma buena no se lee S3."""
        if not texto:
            return None, 'sin_cookie'
        ll = self._llaves()
        if ll is None:
            return None, 'no_disponible'
        ahora = self._reloj()
        c = abrir(ll[0], texto, ahora)
        if c is None:
            return None, 'firma'
        try:
            padron = self._leer(RUTA_PADRON)
            revocadas = (self._leer(RUTA_SESIONES) or {}).get('revocadas') or {}
        except Exception as e:                                # noqa: BLE001
            _registro(f'sesión negada: no se pudo leer el padrón o las revocadas '
                      f'({type(e).__name__})')
            return None, 'no_disponible'
        if padron is None:
            return None, 'no_disponible'
        cuenta = _cuenta_vigente(padron, c['u'])
        if cuenta is None:
            return None, 'cuenta'
        if int(cuenta.get('contrasena_en') or 0) > c['p']:
            return None, 'contrasena_cambiada'
        if c['j'] in revocadas:
            return None, 'revocada'
        return Sesion(c['u'], str(cuenta.get('rol') or ''), str(cuenta.get('cliente') or ''),
                      c['j'], c['p'], c['e']), ''

    def renovada(self, s: Sesion) -> Optional[str]:
        """El texto de una cookie nueva si la actual ya tiene más de RENOVAR_S."""
        ahora = int(self._reloj())
        if ahora - s.emitida < RENOVAR_S:
            return None
        ll = self._llaves()
        if ll is None:
            return None
        return firmar(ll[0], {'u': s.usuario, 'j': s.jti, 'p': s.contrasena_en, 'e': ahora})

    def emitir(self, usuario: str, contrasena_en: int) -> str:
        """Una cookie nueva para `usuario` (tras una invitación o un cambio de
        contraseña: `contrasena_en` es el momento en que se puso)."""
        ll = self._llaves()
        return firmar(ll[0], {'u': usuario, 'j': secrets.token_hex(16),
                              'p': int(contrasena_en), 'e': int(self._reloj())})

    def max_age(self, s: Sesion) -> int:
        ahora = self._reloj()
        return int(min(DESLIZANTE_S, ABSOLUTO_S - (ahora - s.contrasena_en)))

    # -- entrar y salir -----------------------------------------------------
    def entrar(self, usuario_tecleado, contrasena) -> Resultado:
        usuario = normalizar_usuario(usuario_tecleado)
        contrasena = contrasena if isinstance(contrasena, str) else ''
        h = self.huella(usuario)
        if h is None:
            return Resultado(False, 'no_disponible')
        ahora = self._reloj()
        espera = self.intentos.espera(h, ahora)
        if espera > 0:
            _registro(f'entrada en espera (huella {h[:8]})')
            return Resultado(False, 'espera', int(espera + 0.999))
        try:
            padron = self._leer(RUTA_PADRON, forzar=True)
        except Exception as e:                                # noqa: BLE001
            _registro(f'entrada negada: no se pudo leer el padrón ({type(e).__name__})')
            return Resultado(False, 'no_disponible')
        if padron is None:
            _registro('entrada negada: no hay padrón (corre alta_usuario.py --primer-admin)')
            return Resultado(False, 'no_disponible')
        cuenta = None
        if usuario_valido(usuario) and len(contrasena) <= CONTRASENA_MAX:
            cuenta = (padron.get('usuarios') or {}).get(usuario) if isinstance(padron, dict) else None
        if not isinstance(cuenta, dict):
            _gastar_como_si_revisara(contrasena[:CONTRASENA_MAX])
            return self._fallo(h, ahora, 'cuenta')
        if not revisar_contrasena(contrasena, cuenta.get('hash')):
            return self._fallo(h, ahora, 'contrasena')
        if cuenta.get('activo') is not True:
            return self._fallo(h, ahora, 'inactiva')
        if cuenta.get('candado') is True:
            return self._fallo(h, ahora, 'candado')
        self.intentos.acierto(h)
        ll = self._llaves()
        t = int(ahora)
        texto = firmar(ll[0], {'u': usuario, 'j': secrets.token_hex(16), 'p': t, 'e': t})
        _registro(f'entrada: {usuario}')
        self._anotar('entrada', usuario, {'rol': cuenta.get('rol')})
        return Resultado(True, 'ok', cookie=texto, usuario=usuario)

    def _fallo(self, h: str, ahora: float, motivo: str) -> Resultado:
        self.intentos.fallo(h, ahora)
        _registro(f'entrada rechazada: {motivo} (huella {h[:8]})')
        self._anotar('entrada_fallida', f'(huella {h[:8]})', {'motivo': motivo})
        return Resultado(False, 'incorrecto')

    def salir(self, texto: str) -> bool:
        """Revoca la sesión de la cookie (si su firma es buena). True si quedó
        revocada o no había nada que revocar."""
        from almacen import actualizar_con_reintento
        ll = self._llaves()
        if ll is None or not texto:
            return True
        ahora = self._reloj()
        c = abrir(ll[0], texto, ahora)
        if c is None:
            return True

        def revocar(actual):
            rev = dict((actual or {}).get('revocadas') or {})
            rev = {j: t for j, t in rev.items() if isinstance(t, (int, float)) and t > ahora}
            rev[c['j']] = int(c['p'] + ABSOLUTO_S)
            return {'revocadas': rev}
        try:
            actualizar_con_reintento(self._almacen_fn(), RUTA_SESIONES, revocar)
        except Exception as e:                                # noqa: BLE001
            _registro(f'salida: no se pudo revocar la sesión ({type(e).__name__})')
            return False
        self.olvidar_cache()
        _registro(f'salida: {c["u"]}')
        self._anotar('salida', c['u'], {})
        return True

    def _anotar(self, acto: str, autor: str, detalle: dict) -> None:
        if self._bitacora is None:
            return
        if acto == 'entrada_fallida':
            # En el registro del servidor siempre; en la bitácora, como mucho
            # FALLIDAS_POR_HORA por hora: si no, cualquiera la llenaría.
            t = self._reloj()
            self._fallidas[:] = [x for x in self._fallidas if t - x < 3600]
            if len(self._fallidas) >= FALLIDAS_POR_HORA:
                return
            self._fallidas.append(t)
        try:
            self._bitacora(acto, autor, detalle)
        except Exception as e:                                # noqa: BLE001
            _registro(f'no se pudo anotar {acto} en la bitácora ({type(e).__name__})')


# ---------------------------------------------------------------------------
# Las cuentas (las usa alta_usuario.py; el paso 1B, la pantalla de Usuarios)
# ---------------------------------------------------------------------------
class ErrorCuenta(ValueError):
    pass


def _padron_vacio() -> dict:
    return {'version_esquema': 1, 'usuarios': {}}


def cambiar_cuenta(almacen, usuario: str, cambio: Callable[[Optional[dict]], Optional[dict]]):
    """Aplica `cambio(cuenta o None) -> cuenta` al padrón con escritura
    condicional (reintenta si alguien escribió en medio)."""
    from almacen import actualizar_con_reintento

    def transformar(actual):
        if actual is not None and not isinstance(actual, dict):
            raise ErrorCuenta(f'{RUTA_PADRON} no tiene la forma esperada; no se toca.')
        p = dict(actual or _padron_vacio())
        usuarios = dict(p.get('usuarios') or {})
        nueva = cambio(dict(usuarios[usuario]) if usuario in usuarios else None)
        usuarios[usuario] = nueva
        p['usuarios'] = usuarios
        return p
    return actualizar_con_reintento(almacen, RUTA_PADRON, transformar)


def alta(almacen, usuario: str, rol: str, contrasena: str, cliente: str,
         nombre: str = '', ahora: Optional[float] = None) -> None:
    import repositorio as repo
    usuario = normalizar_usuario(usuario)
    if not usuario_valido(usuario):
        raise ErrorCuenta('El usuario solo admite minúsculas, números, punto, guion y '
                          'guion bajo (hasta 64).')
    if rol not in repo.ROLES:
        raise ErrorCuenta(f'Rol desconocido: {rol!r}. Los válidos: {", ".join(repo.ROLES)}.')
    problema = problema_contrasena(contrasena)
    if problema:
        raise ErrorCuenta(problema)
    t = int(time.time() if ahora is None else ahora)
    h = hash_contrasena(contrasena)

    def crear(actual):
        if actual is not None:
            raise ErrorCuenta(f'La cuenta {usuario} ya existe.')
        return {'hash': h, 'rol': rol, 'activo': True, 'candado': False,
                'cliente': cliente, 'nombre': nombre, 'alta': ahora_iso(t),
                'contrasena_en': t}
    cambiar_cuenta(almacen, usuario, crear)


def correo_valido(correo) -> bool:
    return isinstance(correo, str) and bool(CORREO_RE.fullmatch(correo.strip()))


def crear_pendiente(almacen, usuario: str, rol: str, cliente: str, nombre: str = '',
                    correo: str = '', ahora: Optional[float] = None) -> str:
    """Una cuenta SIN contraseña (la pone la persona con su invitación). No
    puede entrar hasta entonces: revisar_contrasena(None) es falso."""
    import repositorio as repo
    usuario = normalizar_usuario(usuario)
    if not usuario_valido(usuario):
        raise ErrorCuenta('El usuario solo admite minúsculas, números, punto, guion y '
                          'guion bajo (hasta 64).')
    if rol not in repo.ROLES:
        raise ErrorCuenta(f'Rol desconocido: {rol!r}.')
    if correo and not correo_valido(correo):
        raise ErrorCuenta('El correo no tiene una forma válida.')
    t = int(time.time() if ahora is None else ahora)

    def crear(actual):
        if actual is not None:
            raise ErrorCuenta(f'La cuenta {usuario} ya existe.')
        return {'hash': None, 'rol': rol, 'activo': True, 'candado': False,
                'cliente': cliente, 'nombre': (nombre or '')[:120], 'correo': (correo or '').strip(),
                'alta': ahora_iso(t), 'contrasena_en': t}
    cambiar_cuenta(almacen, usuario, crear)
    return usuario


def _existente(usuario):
    def f(actual):
        if actual is None:
            raise ErrorCuenta(f'La cuenta {usuario} no existe.')
        return actual
    return f


def poner_contrasena(almacen, usuario: str, contrasena: str,
                     ahora: Optional[float] = None) -> None:
    """Contraseña nueva. Las sesiones abiertas con la anterior dejan de valer."""
    problema = problema_contrasena(contrasena)
    if problema:
        raise ErrorCuenta(problema)
    t = int(time.time() if ahora is None else ahora)
    h = hash_contrasena(contrasena)

    def f(actual):
        c = _existente(usuario)(actual)
        return dict(c, hash=h, contrasena_en=t)
    cambiar_cuenta(almacen, normalizar_usuario(usuario), f)


def poner_campo(almacen, usuario: str, campo: str, valor) -> None:
    """rol, activo o candado."""
    import repositorio as repo
    if campo == 'rol' and valor not in repo.ROLES:
        raise ErrorCuenta(f'Rol desconocido: {valor!r}.')
    if campo in ('activo', 'candado') and not isinstance(valor, bool):
        raise ErrorCuenta(f'{campo} es sí o no.')
    if campo not in ('rol', 'activo', 'candado'):
        raise ErrorCuenta(f'Campo desconocido: {campo!r}.')

    def f(actual):
        return dict(_existente(usuario)(actual), **{campo: valor})
    cambiar_cuenta(almacen, normalizar_usuario(usuario), f)


# ---------------------------------------------------------------------------
# La página de entrada (sin nada externo: ni fuentes, ni scripts)
# ---------------------------------------------------------------------------
MENSAJES = {
    'incorrecto': 'Usuario o contraseña incorrectos.',
    'espera': 'Demasiados intentos. Espera {min} y vuelve a intentar.',
    'no_disponible': 'HDA no puede revisar cuentas en este momento. Intenta en unos minutos.',
    'origen': 'La entrada tiene que hacerse desde esta misma página.',
    'salida_fallida': 'Se cerró la sesión en este navegador, pero no se pudo anotar la '
                      'salida. Si usas un equipo compartido, avisa al administrador.',
}


def _minutos(s: int) -> str:
    if s < 60:
        return f'{s} segundos'
    m = (s + 59) // 60
    return '1 minuto' if m == 1 else f'{m} minutos'


ESTILO = """
:root { --fondo:#EEECE5; --sup:#FFFFFF; --borde:#CFC8B6; --texto:#1A2233; --texto2:#5A6474;
        --marino:#13213A; --marino2:#24365A; --oro:#C9AE6E; --oro-texto:#8A6D2C; --foco:#7A5F22; }
* { box-sizing:border-box; }
body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
       background:var(--fondo); color:var(--texto);
       font-family:'Lato', system-ui, -apple-system, 'Segoe UI', sans-serif; }
main { width:min(var(--ancho, 380px), 94vw); background:var(--sup); border:1px solid var(--borde);
       border-top:4px solid var(--oro); border-radius:12px; padding:28px 28px 22px; margin:24px 0;
       box-shadow:0 1px 3px rgba(19,33,58,.10); }
h1 { margin:0 0 4px; font-family:'Fraunces', Georgia, 'Times New Roman', serif;
     color:var(--marino); font-size:26px; }
h2 { margin:26px 0 6px; font-size:16px; color:var(--marino); }
.sub { margin:0 0 20px; color:var(--texto2); font-size:14px; }
label { display:block; font-size:13px; font-weight:700; margin:14px 0 6px; }
input, select { width:100%; padding:10px 12px; font-size:15px; border:1px solid var(--borde);
        border-radius:8px; color:var(--texto); background:#fff; }
input:focus, button:focus, select:focus, a:focus { outline:2px solid var(--foco); outline-offset:2px; }
button { margin-top:20px; width:100%; padding:11px; font-size:15px; font-weight:700;
         color:#fff; background:var(--marino); border:0; border-radius:8px; cursor:pointer; }
button:hover { background:var(--marino2); }
.aviso { margin:0 0 6px; padding:10px 12px; border-radius:8px; font-size:14px;
         background:#F6EFDD; color:#5C4716; border:1px solid var(--oro); }
.bien { margin:0 0 6px; padding:10px 12px; border-radius:8px; font-size:14px;
        background:#E3E8F0; color:var(--marino); border:1px solid #8FA6CC; }
.pie { margin:18px 0 0; font-size:12px; color:var(--texto2); }
.pie a, td a, .sub a { color:var(--oro-texto); }
table { width:100%; border-collapse:collapse; font-size:13px; margin-top:8px; }
th, td { text-align:left; padding:7px 6px; border-bottom:1px solid var(--borde); vertical-align:top; }
th { color:var(--texto2); font-weight:700; }
td form { display:inline; margin:0; }
td button { width:auto; margin:0 4px 4px 0; padding:4px 9px; font-size:12px; font-weight:700;
            background:#fff; color:var(--marino); border:1px solid var(--borde); border-radius:6px; }
td button:hover { background:var(--fondo); }
td select { width:auto; padding:3px 6px; font-size:12px; }
.fila { display:flex; gap:10px; flex-wrap:wrap; }
.fila > div { flex:1 1 160px; }
.enlace { word-break:break-all; font-family:ui-monospace, Consolas, monospace; font-size:12px;
          background:var(--fondo); padding:8px; border-radius:6px; }
"""


def documento(titulo: str, cuerpo: str, ancho: int = 380, passkey: bool = False) -> str:
    """Una página propia de HDA (entrada, cuenta, invitación, Usuarios): sin
    fuentes ni nada externo. Solo con `passkey` lleva el script propio de las
    passkeys (passkeys_web.JS), y la CSP de esa página lo permite."""
    marca = ' data-passkey="si"' if passkey else ''
    return (f'<!DOCTYPE html>\n<html lang="es"{marca}><head><meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<meta name="robots" content="noindex">\n<title>HDA · {html.escape(titulo)}</title>\n'
            f'<style>{ESTILO}</style></head>\n'
            f'<body><main style="--ancho:{int(ancho)}px">\n<h1>HDA</h1>\n{cuerpo}\n</main></body></html>')


def aviso_html(msg: str, clase: str = 'aviso') -> str:
    if not msg:
        return ''
    papel = 'alert' if clase == 'aviso' else 'status'
    return f'<p class="{clase}" role="{papel}">{html.escape(msg)}</p>'


def pagina_entrada(motivo: str = '', espera_s: int = 0, usuario: str = '', passkey: bool = False) -> str:
    msg = MENSAJES.get(motivo, '')
    if motivo == 'espera':
        msg = msg.format(min=_minutos(espera_s))
    return documento('Entrar', f'''<p class="sub">Analítica financiera · HopDesk</p>
{aviso_html(msg)}
<form method="post" action="entrar" autocomplete="on">
<label for="usuario">Usuario</label>
<input id="usuario" name="usuario" autocomplete="username" autocapitalize="none"
       spellcheck="false" maxlength="64" required value="{html.escape(usuario)}">
<label for="contrasena">Contraseña</label>
<input id="contrasena" name="contrasena" type="password" autocomplete="current-password"
       maxlength="{CONTRASENA_MAX}" required>
<button type="submit">Entrar</button>
</form>
{_bloque_passkey_entrada() if passkey else ''}
<p class="pie">¿No ves el formulario completo o no puedes entrar? <a href="./" target="_blank" rel="noopener">Abre HDA en su propia pestaña</a>.</p>''', passkey=passkey)


def _bloque_passkey_entrada() -> str:
    import passkeys_web
    return passkeys_web.bloque_entrada()


# ---------------------------------------------------------------------------
# El middleware: delante de TODA la app (página, /datos, websocket, estáticos)
# ---------------------------------------------------------------------------
def _cabeceras(scope) -> Dict[str, str]:
    salida = {}
    for k, v in scope.get('headers') or []:
        try:
            salida[k.decode('latin-1').lower()] = v.decode('latin-1')
        except Exception:                                    # noqa: BLE001
            continue
    return salida


def origen_ok(cab: Dict[str, str]) -> bool:
    """Origin presente y con el mismo host al que se le habla."""
    o = cab.get('origin', '').strip()
    if not o or o == 'null':
        return False
    try:
        host_o = urlsplit(o).netloc.lower()
    except Exception:                                        # noqa: BLE001
        return False
    validos = {cab.get('host', '').strip().lower()}
    fwd = cab.get('x-forwarded-host', '')
    if fwd:
        validos.add(fwd.split(',')[0].strip().lower())
    validos.discard('')
    return bool(host_o) and host_o in validos


def _es_seguro(scope, cab) -> bool:
    proto = cab.get('x-forwarded-proto', '').split(',')[0].strip().lower()
    return proto == 'https' or scope.get('scheme') in ('https', 'wss') or proto == ''


# Las rutas que atiende la puerta (POST con Origin propio).
PAGINAS_PROPIAS = ('/entrar', '/salir', '/usuarios', '/cuenta', '/invitacion',
                   '/passkey/entrar', '/passkey/opciones_alta', '/passkey/alta')

_CAB_PAGINA = [
    (b'content-type', b'text/html; charset=utf-8'),
    (b'cache-control', b'no-store'),
    (b'x-content-type-options', b'nosniff'),
    # same-origin y NO no-referrer: con no-referrer el navegador manda
    # «Origin: null» en los POST (Fetch, «append a request Origin header»),
    # origen_ok() lo rechaza y nadie puede entrar. same-origin conserva el
    # Origin en los POST propios y no manda la URL (con el enlace de una
    # invitación) a ningún otro sitio.
    (b'referrer-policy', b'same-origin'),
    (b'content-security-policy',
     b"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'"),
]


async def _responder(send, estado: int, cuerpo: bytes, cabeceras) -> None:
    await send({'type': 'http.response.start', 'status': estado,
                'headers': list(cabeceras) + [(b'content-length', str(len(cuerpo)).encode())]})
    await send({'type': 'http.response.body', 'body': cuerpo})


async def _texto(send, estado: int, texto: str, extra=()) -> None:
    await _responder(send, estado, texto.encode('utf-8'),
                     [(b'content-type', b'text/plain; charset=utf-8'),
                      (b'cache-control', b'no-store')] + list(extra))


async def _pagina(send, estado: int, html_: str, extra=(), con_script: bool = False) -> None:
    cab = _CAB_PAGINA
    if con_script:
        import passkeys_web
        cab = [c for c in _CAB_PAGINA if c[0] != b'content-security-policy'] + \
              [(b'content-security-policy', passkeys_web.CSP_CON_SCRIPT)]
    await _responder(send, estado, html_.encode('utf-8'), cab + list(extra))


async def _cuerpo(receive, limite: int) -> Optional[bytes]:
    partes, total = [], 0
    while True:
        m = await receive()
        if m['type'] != 'http.request':
            return None
        b = m.get('body', b'')
        total += len(b)
        if total > limite:
            return None
        partes.append(b)
        if not m.get('more_body'):
            return b''.join(partes)


class Middleware:
    """Envuelve la app ASGI. `local()` dice si se está en la máquina de
    desarrollo (sin puerta)."""

    def __init__(self, app, puerta: Puerta, local: Callable[[], bool], cuentas=None):
        self.app = app
        self.puerta = puerta
        self.local = local
        self._cuentas = cuentas
        self._passkeys = None

    @property
    def passkeys(self):
        if self._passkeys is None or self._passkeys.p is not self.puerta:
            import passkeys
            self._passkeys = passkeys.Passkeys(self.puerta)
        return self._passkeys

    def _con_passkey(self, cab) -> bool:
        import passkeys_web
        return passkeys_web.encendidas_aqui(self.passkeys, cab)

    @property
    def cuentas(self):
        if self._cuentas is None or self._cuentas.p is not self.puerta:
            import usuarios_web
            self._cuentas = usuarios_web.Cuentas(self.puerta)
        return self._cuentas

    async def __call__(self, scope, receive, send):
        tipo = scope.get('type')
        if tipo not in ('http', 'websocket') or self.local():
            return await self.app(scope, receive, send)
        from starlette.concurrency import run_in_threadpool
        raiz = scope.get('root_path') or ''
        ruta = scope.get('path') or ''
        if raiz and ruta.startswith(raiz):
            ruta = ruta[len(raiz):] or '/'
        cab = _cabeceras(scope)
        seguro = _es_seguro(scope, cab)

        if tipo == 'http' and scope.get('method') in ('GET', 'HEAD') and ruta in ('/entrar', '/salir'):
            # Recargar después de un intento fallido (la URL quedó en /entrar).
            return await _responder(send, 303, b'', [(b'location', b'./'),
                                                     (b'cache-control', b'no-store')])
        if tipo == 'http' and scope.get('method') == 'POST' and ruta in PAGINAS_PROPIAS:
            if not origen_ok(cab):
                _registro(f'{ruta[1:]}: Origin rechazado')
                return await _pagina(send, 403, pagina_entrada('origen'))
            if ruta == '/entrar':
                return await self._entrar(receive, send, seguro, cab)
        if tipo == 'http' and ruta in ('/passkeys.js', '/passkey/opciones', '/passkey/entrar'):
            import passkeys_web
            return await passkeys_web.atender(ruta, scope, receive, send, cab, self.passkeys, None, seguro)
        if tipo == 'http' and ruta == '/invitacion' and scope.get('method') in ('GET', 'HEAD', 'POST'):
            import usuarios_web
            return await usuarios_web.atender(ruta, scope, receive, send, cab, self.cuentas, None, seguro)
        if tipo == 'http' and scope.get('method') == 'POST' and ruta == '/salir':
            ok = await run_in_threadpool(self.puerta.salir, cookie_de(cab.get('cookie', '')))
            borrar = [(b'set-cookie', cookie_borrar(seguro).encode())]
            if not ok:
                return await _pagina(send, 200, pagina_entrada('salida_fallida'), borrar)
            return await _responder(send, 303, b'', borrar + [(b'location', b'./'),
                                                              (b'cache-control', b'no-store')])

        sesion, motivo = await run_in_threadpool(self.puerta.verificar,
                                                 cookie_de(cab.get('cookie', '')))
        if tipo == 'websocket':
            if sesion is None or not origen_ok(cab):
                _registro(f'websocket negado: {motivo or "origen"}')
                m = await receive()
                if m.get('type') == 'websocket.connect':
                    await send({'type': 'websocket.close', 'code': 4401})
                return
            scope['hda.sesion'] = sesion
            return await self.app(scope, receive, send)

        if sesion is None:
            if ruta in ('/', '', '/usuarios', '/cuenta') and scope.get('method') in ('GET', 'HEAD'):
                aviso = 'no_disponible' if motivo == 'no_disponible' else ''
                extra = []
                if motivo not in ('sin_cookie', 'no_disponible'):
                    extra = [(b'set-cookie', cookie_borrar(seguro).encode())]
                pk = await run_in_threadpool(self._con_passkey, cab)
                return await _pagina(send, 200, pagina_entrada(aviso, passkey=pk), extra, con_script=pk)
            return await _texto(send, 401, 'Sin sesión. Entra en la página principal de HDA.')

        scope['hda.sesion'] = sesion
        if tipo == 'http' and ruta in ('/passkey/opciones_alta', '/passkey/alta'):
            import passkeys_web
            return await passkeys_web.atender(ruta, scope, receive, send, cab, self.passkeys, sesion, seguro)
        if ruta in ('/usuarios', '/cuenta') and scope.get('method') in ('GET', 'HEAD', 'POST'):
            import usuarios_web
            return await usuarios_web.atender(ruta, scope, receive, send, cab, self.cuentas,
                                              sesion, seguro)
        nueva = self.puerta.renovada(sesion)
        if nueva is None:
            return await self.app(scope, receive, send)
        valor = cookie_valor(nueva, self.puerta.max_age(sesion), seguro).encode()

        async def enviar(m):
            if m.get('type') == 'http.response.start':
                m = dict(m, headers=list(m.get('headers') or []) + [(b'set-cookie', valor)])
            await send(m)
        return await self.app(scope, receive, enviar)

    async def _entrar(self, receive, send, seguro, cab=None):
        from starlette.concurrency import run_in_threadpool
        crudo = await _cuerpo(receive, MAX_CUERPO)
        if crudo is None:
            return await _texto(send, 413, 'Petición demasiado grande.')
        try:
            campos = parse_qs(crudo.decode('utf-8'), max_num_fields=4)
        except Exception:                                    # noqa: BLE001
            campos = {}
        usuario = (campos.get('usuario') or [''])[0]
        contrasena = (campos.get('contrasena') or [''])[0]
        r = await run_in_threadpool(self.puerta.entrar, usuario, contrasena)
        if r.ok:
            valor = cookie_valor(r.cookie, DESLIZANTE_S, seguro).encode()
            return await _responder(send, 303, b'', [(b'set-cookie', valor), (b'location', b'./'),
                                                     (b'cache-control', b'no-store')])
        estado = {'espera': 429, 'no_disponible': 503}.get(r.motivo, 401)
        recordado = normalizar_usuario(usuario) if usuario_valido(normalizar_usuario(usuario)) else ''
        pk = await run_in_threadpool(self._con_passkey, cab or {})
        return await _pagina(send, estado, pagina_entrada(r.motivo, r.espera_s, recordado, passkey=pk),
                             con_script=pk)


def sesion_de_scope(scope) -> Optional[Sesion]:
    s = (scope or {}).get('hda.sesion') if isinstance(scope, dict) else None
    return s if isinstance(s, Sesion) else None
