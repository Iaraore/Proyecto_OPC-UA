"""T2.7: Clientes OPC UA asíncronos con suscripciones DataChange y reconexión automática."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from asyncua import Client, ua
from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256

from plant_state import PlantState, v_bool, v_double, v_str

logger = logging.getLogger("middleware.clients")


# Mapeo BrowseName -> (atributo en PlantState, conversor)
PLC_NODE_MAP: Dict[str, Tuple[str, Callable[[Any], Any]]] = {
    "EstadoLinea": ("estado_linea", str),
    "PalesCompletados": ("pales_completados", int),
    "PaleDisponible": ("pale_disponible", bool),
    "TipoCajaLote": ("tipo_caja_lote", str),
    "AlarmaActiva": ("alarma_activa", bool),
    "CodigoAlarma": ("codigo_alarma", int),
    "MensajeAlarma": ("mensaje_alarma", str),
}

CINTA_NODE_MAP: Dict[str, Tuple[str, Callable[[Any], Any]]] = {
    "VelocidadActual": ("velocidad_actual", float),
    "EstadoMarcha": ("estado_marcha", bool),
    "SensorPresenciaToma": ("sensor_presencia_toma", bool),
    "NivelAcumulacion": ("nivel_acumulacion", float),
}

ROBOT_NODE_MAP: Dict[str, Tuple[str, Callable[[Any], Any]]] = {
    "EstadoRobot": ("estado_robot", str),
    "CajasPaletizadas": ("cajas_paletizadas", int),
    "CajasEnPaleActual": ("cajas_en_pale_actual", int),
    "CapaActual": ("capa_actual", int),
    "ProgresoPale": ("progreso_pale", float),
    "TiempoCicloCaja": ("tiempo_ciclo_caja", float),
    "PosicionEjes": ("posicion_ejes", lambda v: [float(x) for x in v] if v is not None else [0.0] * 6),
    "PatronActivo": ("patron_activo", str),
}


class _DataChangeHandler:
    """Callback de suscripción DataChange que actualiza PlantState en tiempo real."""

    def __init__(
        self,
        source_name: str,
        state: PlantState,
        node_attr_map: Dict[str, Tuple[str, Callable[[Any], Any]]],
    ) -> None:
        self.source_name = source_name
        self.state = state
        self.node_attr_map = node_attr_map  # nodeid_str -> (attr, cast)

    def datachange_notification(self, node, val, data) -> None:
        key = node.nodeid.to_string()
        entry = self.node_attr_map.get(key)
        if not entry or val is None:
            return
        attr, caster = entry
        try:
            setattr(self.state, attr, caster(val))
        except Exception as exc:
            logger.debug("[%s] Error convirtiendo %s=%r: %s", self.source_name, attr, val, exc)


class ManagedSourceClient:
    """Cliente OPC UA persistente para un servidor fuente con reconexión automática."""

    def __init__(
        self,
        name: str,
        cfg: Dict[str, Any],
        pki_cfg: Dict[str, str],
        namespace_uri: str,
        state: PlantState,
        node_map: Dict[str, Tuple[str, Callable[[Any], Any]]],
        connected_attr: str,
        sub_period_ms: int = 500,
        reconnect_sec: float = 3.0,
    ) -> None:
        self.name = name
        self.cfg = cfg
        self.pki_cfg = pki_cfg
        self.namespace_uri = namespace_uri
        self.state = state
        self.node_map = node_map
        self.connected_attr = connected_attr
        self.sub_period_ms = sub_period_ms
        self.reconnect_sec = reconnect_sec

        self.client: Optional[Client] = None
        self.ns_idx: Optional[int] = None
        self.obj_node = None
        self._stop_event = asyncio.Event()
        self._call_lock = asyncio.Lock()

    def _set_connected(self, value: bool) -> None:
        setattr(self.state, self.connected_attr, value)

    async def _build_client(self) -> Client:
        client = Client(url=self.cfg["url"], timeout=4.0)
        username = self.cfg.get("username")
        password = self.cfg.get("password")
        if username:
            client.set_user(username)
            client.set_password(password or "")
        if self.cfg.get("security", False):
            await client.set_security(
                SecurityPolicyBasic256Sha256,
                certificate=self.pki_cfg["client_cert"],
                private_key=self.pki_cfg["client_key"],
                server_certificate=self.pki_cfg["server_cert"],
            )
        return client

    async def run(self) -> None:
        """Bucle principal de conexión, suscripción DataChange y reconexión."""
        if not self.cfg.get("enabled", True):
            logger.info("[%s] Cliente deshabilitado en config.json", self.name)
            return

        logged_offline = False
        while not self._stop_event.is_set():
            client: Optional[Client] = None
            sub = None
            try:
                client = await self._build_client()
                await client.connect()
                self.client = client
                self.ns_idx = await client.get_namespace_index(self.namespace_uri)
                obj_name = self.cfg["object_name"]
                self.obj_node = await client.nodes.objects.get_child([f"{self.ns_idx}:{obj_name}"])

                # Resolver nodos hijos y hacer lectura inicial
                nodes_to_subscribe = []
                node_attr_map: Dict[str, Tuple[str, Callable[[Any], Any]]] = {}
                for browse_name, (attr, caster) in self.node_map.items():
                    try:
                        child = await self.obj_node.get_child([f"{self.ns_idx}:{browse_name}"])
                        val = await child.read_value()
                        if val is not None:
                            setattr(self.state, attr, caster(val))
                        nodes_to_subscribe.append(child)
                        node_attr_map[child.nodeid.to_string()] = (attr, caster)
                    except Exception as exc:
                        logger.debug("[%s] Nodo opcional %s no disponible: %s", self.name, browse_name, exc)

                handler = _DataChangeHandler(self.name, self.state, node_attr_map)
                sub = await client.create_subscription(self.sub_period_ms, handler)
                if nodes_to_subscribe:
                    await sub.subscribe_data_change(nodes_to_subscribe)

                self._set_connected(True)
                logged_offline = False
                logger.info(
                    "[%s] Conectado a %s (%d variables suscritas DataChange)",
                    self.name,
                    self.cfg["url"],
                    len(nodes_to_subscribe),
                )

                # Watchdog de conexión
                while not self._stop_event.is_set():
                    await asyncio.sleep(2.0)
                    await client.check_connection()

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if not logged_offline:
                    logger.warning(
                        "[%s] Sin conexión con %s (%s). Reintentando cada %.1fs...",
                        self.name,
                        self.cfg["url"],
                        type(exc).__name__,
                        self.reconnect_sec,
                    )
                    logged_offline = True
            finally:
                self._set_connected(False)
                self.obj_node = None
                self.client = None
                if sub is not None:
                    try:
                        await sub.delete()
                    except Exception:
                        pass
                if client is not None:
                    try:
                        await client.disconnect()
                    except Exception:
                        pass

            if not self._stop_event.is_set():
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=self.reconnect_sec)
                except asyncio.TimeoutError:
                    pass

    def stop(self) -> None:
        self._stop_event.set()

    async def call_method(self, method_name: str, *args: ua.Variant) -> Tuple[bool, Any]:
        """Invoca un método OPC UA en el objeto remoto con exclusión mutua."""
        if not getattr(self.state, self.connected_attr) or self.obj_node is None or self.ns_idx is None:
            return False, f"Cliente {self.name} desconectado"
        async with self._call_lock:
            try:
                res = await self.obj_node.call_method(f"{self.ns_idx}:{method_name}", *args)
                return True, res
            except Exception as exc:
                logger.warning("[%s] Error llamando a %s(): %s", self.name, method_name, exc)
                return False, str(exc)


class SourceClientManager:
    """Orquesta los clientes simultáneos de PLC, Cinta/Sensores y Robot."""

    def __init__(self, config: Dict[str, Any], state: PlantState) -> None:
        self.state = state
        ns_uri = config["namespace_uri"]
        pki_cfg = config["pki"]
        sim_cfg = config["simulation"]
        sources = config["sources"]
        sub_ms = int(sim_cfg.get("subscription_period_ms", 500))
        reconnect_s = float(sim_cfg.get("reconnect_interval_sec", 3.0))

        self.plc = ManagedSourceClient(
            "PLC",
            sources["plc"],
            pki_cfg,
            ns_uri,
            state,
            PLC_NODE_MAP,
            "plc_connected",
            sub_ms,
            reconnect_s,
        )
        self.cinta = ManagedSourceClient(
            "CINTA",
            sources["cinta"],
            pki_cfg,
            ns_uri,
            state,
            CINTA_NODE_MAP,
            "cinta_connected",
            sub_ms,
            reconnect_s,
        )
        self.robot = ManagedSourceClient(
            "ROBOT",
            sources["robot"],
            pki_cfg,
            ns_uri,
            state,
            ROBOT_NODE_MAP,
            "robot_connected",
            sub_ms,
            reconnect_s,
        )
        self._tasks: List[asyncio.Task] = []

    def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self.plc.run(), name="client_plc"),
            asyncio.create_task(self.cinta.run(), name="client_cinta"),
            asyncio.create_task(self.robot.run(), name="client_robot"),
        ]

    async def stop(self) -> None:
        for cli in (self.plc, self.cinta, self.robot):
            cli.stop()
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    # --- Acciones bidireccionales hacia servidores fuente ---

    async def ajustar_velocidad(self, nueva_velocidad: float) -> Tuple[bool, str]:
        vel = max(0.1, min(2.0, round(float(nueva_velocidad), 2)))
        ok, res = await self.cinta.call_method("AjustarVelocidad", v_double(vel))
        if ok:
            logger.info("[CONTROL] Cinta1.AjustarVelocidad(%.2f) -> %s", vel, res)
            return True, f"AjustarVelocidad({vel:.2f} m/s)"
        return False, f"Error AjustarVelocidad({vel:.2f}): {res}"

    async def parar_linea(self, motivo: str, parada_emergencia: bool = False) -> Tuple[bool, str]:
        ok, res = await self.plc.call_method(
            "PararLinea",
            v_str(motivo),
            v_bool(parada_emergencia),
        )
        if ok:
            logger.info("[CONTROL] Linea1.PararLinea(%r, %s) -> %s", motivo, parada_emergencia, res)
            return True, f"PararLinea(emergencia={parada_emergencia}): {motivo}"
        return False, f"Error PararLinea: {res}"

    async def cambiar_programa_robot(self, nombre_patron: str) -> Tuple[bool, str]:
        ok, res = await self.robot.call_method("CambiarProgramaRobot", v_str(nombre_patron))
        if ok:
            logger.info("[CONTROL] Robot1.CambiarProgramaRobot(%r) -> %s", nombre_patron, res)
            return True, f"CambiarProgramaRobot({nombre_patron})"
        return False, f"Error CambiarProgramaRobot({nombre_patron}): {res}"
