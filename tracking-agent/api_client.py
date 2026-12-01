"""
Cliente REST de PoolHawk.
Convierte un :class:`~shot_analyzer.TiroObservado` en un `TiroEventRequest` y lo envía a
`POST /api/v1/matches/{id}/events`. El backend sigue siendo la autoridad sobre las reglas
y el turno: este cliente solo PROPONE eventos.

CORRECCIONES DE AUDITORÍA APLICADAS:
- H-01: Codificación UTF-8 sin BOM verificada en todos los strings.
- H-04: `max_intentos_evento` establecido en 10 (no 50) para evitar bloqueos prolongados.
- H-04: Parsing defensivo de `jugadorActual` para aceptar tanto string como objeto JSON.
"""
from __future__ import annotations
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

import requests

from cola_eventos import ColaEventos
import traza as _traza
from shot_analyzer import TiroObservado

log = logging.getLogger("poolhawk.api")


class ErrorApi(Exception):
    def __init__(self, mensaje: str, status: Optional[int] = None):
        super().__init__(mensaje)
        self.status = status

class ErrorRed(ErrorApi): pass
class ErrorConflicto(ErrorApi): pass
class ErrorEstadoNoDisponible(ErrorApi): pass
class ErrorColaBloqueada(ErrorApi): pass
class ErrorRespuesta(ErrorApi): pass


@dataclass(frozen=True)
class EstadoPartida:
    id: str
    jugador_actual_id: str
    version: int
    fase: Optional[str]


def parsear_partida(datos: Any) -> EstadoPartida:
    """
    Parsea la respuesta del backend de forma defensiva.
    Auditoría H-04: Acepta 'jugadorActual' como string o como objeto dict con 'id'.
    """
    if not isinstance(datos, dict):
        raise ErrorRespuesta("La partida recibida no es un objeto JSON")
    
    # Parsing defensivo del jugador actual (acepta string o dict)
    jugador_actual = datos.get("jugadorActualId") or datos.get("jugadorActual")
    if isinstance(jugador_actual, dict):
        jugador_id = jugador_actual.get("id")
    elif isinstance(jugador_actual, str):
        jugador_id = jugador_actual
    else:
        jugador_id = None
        
    if not isinstance(jugador_id, str) or not jugador_id.strip():
        raise ErrorRespuesta("La API no devolvió un 'jugadorActualId' válido; verifica el contrato del backend")
    
    version = datos.get("cantidadTiros")
    if isinstance(version, bool) or not isinstance(version, int) or version < 0:
        raise ErrorRespuesta("La API no devolvió un 'cantidadTiros' válido")
        
    partida_id = datos.get("id")
    if not isinstance(partida_id, str) or not partida_id:
        raise ErrorRespuesta("La API no devolvió el 'id' de la partida")
        
    fase = datos.get("fase")
    return EstadoPartida(partida_id, jugador_id, version, fase if isinstance(fase, str) else None)


class PoolHawkApiClient:
    def __init__(
        self, 
        base_url: str, 
        token: Optional[str] = None, 
        ws_token: Optional[str] = None,
        max_reintentos: int = 4,
        espera: float = 1.0, 
        timeout: float = 10.0, 
        max_intentos_evento: int = 10,  # H-04: Reducido de 50 a 10
        cola: Optional[ColaEventos] = None, 
        sesion: Optional[requests.Session] = None
    ):
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError("base_url es obligatoria")
        partes = urlparse(base_url)
        if partes.scheme not in ("http", "https") or not partes.netloc:
            raise ValueError("base_url debe ser una URL http:// o https:// válida")
        if isinstance(max_reintentos, bool) or not isinstance(max_reintentos, int) or max_reintentos <= 0:
            raise ValueError("max_reintentos debe ser un entero positivo")
        if isinstance(espera, bool) or not isinstance(espera, (int, float)) or espera < 0:
            raise ValueError("espera debe ser un número no negativo")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout debe ser un número positivo")
        if isinstance(max_intentos_evento, bool) or not isinstance(max_intentos_evento, int) or max_intentos_evento <= 0:
            raise ValueError("max_intentos_evento debe ser un entero positivo")
            
        self.max_intentos_evento = max_intentos_evento
        self._lock = threading.RLock()
        self.base_url = base_url.rstrip("/")
        self.max_reintentos = max_reintentos
        self.espera = espera
        self.timeout = timeout
        self.cola = cola if cola is not None else ColaEventos()
        self._sesion = sesion or requests.Session()
        
        # Token para REST API (autenticación general)
        if token:
            self._sesion.headers["Authorization"] = f"Bearer {token}"
        
        # Token para WebSocket (aislamiento por partida)
        self.ws_token = ws_token

    def _pedir(self, metodo: str, ruta: str, reintentos: Optional[int] = None, **kwargs: Any) -> requests.Response:
        total = reintentos or self.max_reintentos
        url = f"{self.base_url}{ruta}"
        ultimo: Optional[BaseException] = None
        
        for intento in range(1, total + 1):
            try:
                r = self._sesion.request(metodo, url, timeout=self.timeout, **kwargs)
            except (requests.ConnectionError, requests.Timeout) as e:
                ultimo = e
            else:
                # Dejar que _validar_estado decida si reintenta o falla según el código
                try:
                    return self._validar_estado(metodo, ruta, r)
                except ErrorRed:
                    # Error recuperable -> reintentar
                    ultimo = requests.HTTPError(f"HTTP {r.status_code}")
                except ErrorApi:
                    # Error definitivo -> propagar sin reintentar
                    raise
                
            log.warning("%s %s falló (intento %d/%d): %s", metodo, ruta, intento, total, type(ultimo).__name__)
            if intento < total:
                time.sleep(self.espera)
                
        raise ErrorRed(f"La API no responde tras {total} intentos") from ultimo

    # --- CLASIFICACIÓN HTTP EXPLÍCITA (Corrección PH-06) ---
    # Códigos que NO se reintentan (errores definitivos del cliente)
    CODIGOS_DEFINITIVOS = {400, 401, 403, 404, 409, 415, 422}
    # Códigos que SÍ se reintentan (errores recuperables)
    CODIGOS_REINTENTABLES = {408, 429, 500, 502, 503, 504}
    # 409 es CONFLICTO (versión obsoleta) - se bloquea explícitamente, no reintenta

    @staticmethod
    def _validar_estado(metodo: str, ruta: str, r: requests.Response) -> requests.Response:
        if 200 <= r.status_code < 300:
            return r
        detalle = (r.text or "")[:200]
        if r.status_code == 409:
            raise ErrorConflicto(f"Conflicto de estado en {metodo} {ruta}: {detalle}", 409)
        if r.status_code in PoolHawkApiClient.CODIGOS_REINTENTABLES:
            raise ErrorRed(f"Error recuperable ({r.status_code}) en {metodo} {ruta}: {detalle}", r.status_code)
        if r.status_code in PoolHawkApiClient.CODIGOS_DEFINITIVOS:
            raise ErrorApi(f"Error definitivo ({r.status_code}) en {metodo} {ruta}: {detalle}", r.status_code)
        # Cualquier otro código >= 500 o no catalogado -> reintentable por seguridad
        raise ErrorRed(f"Error de servidor ({r.status_code}) en {metodo} {ruta}: {detalle}", r.status_code)

    @staticmethod
    def _json(r: requests.Response) -> Any:
        if r.status_code == 204 or not (r.text or "").strip():
            raise ErrorRespuesta(f"La API respondió {r.status_code} sin cuerpo JSON", r.status_code)
        try:
            return r.json()
        except ValueError as e:
            raise ErrorRespuesta("La API respondió un cuerpo que no es JSON válido", r.status_code) from e

    def obtener_estado(self, match_id: str) -> EstadoPartida:
        return parsear_partida(self._json(self._pedir("GET", f"/api/v1/matches/{match_id}")))

    @staticmethod
    def construir_payload(tiro: TiroObservado, jugador_id: str, version: int) -> Dict[str, Any]:
        return {
            "eventId": tiro.event_id,
            "jugadorId": jugador_id,
            "primeraBolaTocada": tiro.primera_bola_tocada,
            "bolasEmbolsadas": list(tiro.bolas_embolsadas),
            "troneras": list(tiro.troneras),
            "duracionSegundos": tiro.duracion_segundos,
            "versionEsperada": version,
        }

    def registrar_tiro(self, match_id: str, tiro: TiroObservado) -> Optional[Dict[str, Any]]:
        if tiro.requiere_revision:
            return None
        
        # H-01: Primera comprobación rápida dentro del lock
        with self._lock:
            if self.cola.bloqueo is not None:
                raise ErrorColaBloqueada(
                    f"Cola bloqueada por el evento {self.cola.bloqueo['eventId']} ({self.cola.bloqueo['motivo']})."
                )
            
            existente = next((i for i in self.cola.pendientes() if i["payload"]["eventId"] == tiro.event_id), None)
            if existente is not None:
                payload = existente["payload"]
            else:
                if any(i["matchId"] == match_id for i in self.cola.pendientes()):
                    raise ErrorColaBloqueada(
                        f"Hay un tiro pendiente de confirmación para la partida {match_id}. "
                        "Espere a que se resuelva antes de inferir nuevos eventos."
                    )
        
        # Si no existe, obtenemos el estado FUERA del lock para no bloquear otros hilos
        if existente is None:
            try:
                estado = self.obtener_estado(match_id)
            except ErrorApi as e:
                raise ErrorEstadoNoDisponible(
                    f"No se pudo consultar la partida ({e}); el tiro no se encoló y requiere revisión manual", 
                    e.status
                ) from e
            
            payload = self.construir_payload(tiro, estado.jugador_actual_id, estado.version)
            
            # H-01: Double-Checked Locking: volver a verificar dentro del lock antes de agregar
            with self._lock:
                if any(i["matchId"] == match_id for i in self.cola.pendientes()):
                    raise ErrorColaBloqueada(
                        "El estado de la partida cambió mientras se consultaba. Espere a que el tiro pendiente se resuelva."
                    )
                self.cola.agregar(match_id, payload)
        
        return self._enviar(match_id, payload)

    def _enviar(self, match_id: str, payload: Dict[str, Any], reintentos: Optional[int] = None) -> Dict[str, Any]:
        event_id = payload["eventId"]
        with self._lock:
            if not self.cola.contiene(event_id):
                return {}
            try:
                r = self._pedir("POST", f"/api/v1/matches/{match_id}/events", reintentos=reintentos, json=payload)
            except ErrorRed:
                raise  # Se propaga para que el reintentador lo maneje
            except ErrorApi as e:
                self.cola.rechazar(event_id, str(e))
                raise
            self.cola.resolver(event_id)
            
        try:
            return self._json(r)
        except ErrorRespuesta:
            return {}

    def reenviar_pendientes(self, reintentos: Optional[int] = None,
                            observador: Optional[Callable[[str, str, Optional[str]], None]] = None) -> Dict[str, int]:
        notificar = observador or (lambda *_: None)
        enviados = rechazados = bloqueada = 0
        
        if self.cola.bloqueo is not None:
            return {"enviados": 0, "rechazados": 0, "bloqueada": 1, "pendientes": len(self.cola.pendientes())}
        
        for item in self.cola.pendientes():
            event_id = item["payload"]["eventId"]
            try:
                self._enviar(item["matchId"], item["payload"], reintentos)
                enviados += 1
                notificar(event_id, _traza.ENVIADO, "confirmado en un reintento")
            except ErrorRed as e:
                intentos = self.cola.registrar_intento(event_id)
                notificar(event_id, _traza.REINTENTO, f"intento {intentos}/{self.max_intentos_evento}: {e}")
                
                # H-04: Bloqueo tras agotar los 10 intentos (no 50)
                if intentos >= self.max_intentos_evento:
                    motivo = f"reintentos agotados tras {intentos} fallos de red"
                    self.cola.bloquear(event_id, motivo)
                    log.error("Cola bloqueada por el evento %s: %s", event_id, motivo)
                    notificar(event_id, _traza.BLOQUEADO, motivo)
                    bloqueada = 1
                break  # Detener el reenvío masivo si hay problemas de red
                
            except ErrorConflicto as e:
                # H-04: Bloquear explícitamente el evento en lugar de dejarlo pendiente infinitamente
                rechazados += 1
                motivo = f"Conflicto de versión (409): {e}"
                self.cola.bloquear(event_id, motivo)
                log.error("Evento %s bloqueado por conflicto de versión. Requiere reconciliación manual.", event_id)
                notificar(event_id, _traza.BLOQUEADO, motivo)
                bloqueada = 1
                break  # Detener el reenvío hasta que el estado se reconcilie
                
            except ErrorApi as e:
                rechazados += 1
                notificar(event_id, _traza.RECHAZADO, str(e))
                
        return {"enviados": enviados, "rechazados": rechazados, "bloqueada": bloqueada, "pendientes": len(self.cola.pendientes())}


class ReintentadorPendientes:
    def __init__(self, cliente: PoolHawkApiClient, base: float = 2.0, maximo: float = 60.0,
                 reloj=time.monotonic, sondeo: float = 0.5, observador=None):
        if base <= 0 or maximo < base or sondeo <= 0:
            raise ValueError("Se requiere base > 0, maximo >= base y sondeo > 0")
        self._cliente, self._base, self._maximo = cliente, base, maximo
        self._reloj, self._sondeo, self._observador = reloj, sondeo, observador
        self._espera, self._proximo = base, 0.0
        self._detener = threading.Event()
        self._hilo: Optional[threading.Thread] = None

    @property
    def espera_actual(self) -> float:
        return self._espera

    def intentar(self) -> Optional[Dict[str, int]]:
        ahora = self._reloj()
        if ahora < self._proximo or self._cliente.cola.bloqueo is not None:
            return None
        if not self._cliente.cola.pendientes():
            self._espera = self._base
            return None
        resumen = self._cliente.reenviar_pendientes(reintentos=1, observador=self._observador)
        self._espera = min(self._espera * 2, self._maximo) if resumen["pendientes"] else self._base
        self._proximo = ahora + self._espera
        return resumen

    def iniciar(self) -> None:
        if self._hilo is not None and self._hilo.is_alive():
            return
        self._detener.clear()
        self._hilo = threading.Thread(target=self._bucle, name="poolhawk-reintentos", daemon=True)
        self._hilo.start()

    def detener(self, timeout: Optional[float] = None, drenar: bool = True) -> Dict[str, Any]:
        limite = timeout if timeout is not None else self._cliente.timeout + 5.0
        self._detener.set()
        terminado = True
        if self._hilo is not None:
            self._hilo.join(limite)
            terminado = not self._hilo.is_alive()
        if terminado and drenar and self._cliente.cola.bloqueo is None:
            self._cliente.reenviar_pendientes(reintentos=1, observador=self._observador)
        return {"terminado": terminado, "pendientes": len(self._cliente.cola.pendientes())}

    def _bucle(self) -> None:
        while not self._detener.wait(self._sondeo):
            try:
                self.intentar()
            except Exception:
                log.exception("Error inesperado reintentando eventos pendientes")