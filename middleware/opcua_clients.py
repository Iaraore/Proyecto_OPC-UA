"""T2.7 / T3.0b: Clientes OPC UA asíncronos con Companion Specs, suscripciones DataChange y eventos A&C."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from asyncua import Client, ua
from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256

from plant_state import PlantState, v_bool, v_double, v_str

logger = logging.getLogger("middleware.clients")

PACKML_NS = "http://opcfoundation.org/UA/PackML/"
DI_NS = "http://opcfoundation.org/UA/DI/"
ROBOTICS_NS = "http://opcfoundation.org/UA/Robotics/"


def _text(val: Any) -> str:
    """Extrae el texto de un LocalizedText de OPC UA o lo convierte a str."""
    if val is None:
        return ""
    if hasattr(val, "Text"):
        return "" if val.Text is None else str(val.Text)
    return str(val)


DEVICE_HEALTH_NAMES: Dict[int, str] = {
    0: "NORMAL",
    1: "FAILURE",
    2: "CHECK_FUNCTION",
    3: "OFF_SPEC",
    4: "MAINTENANCE_REQUIRED",
}


def _device_health(val: Any) -> str:
    """Convierte DeviceHealthEnumeration (Int32) o str/LocalizedText a texto estándar."""
    if isinstance(val, int) and not isinstance(val, bool):
        return DEVICE_HEALTH_NAMES.get(val, str(val))
    return _text(val)


def _float_list6(val: Any) -> List[float]:
    if val is None:
        return [0.0] * 6
    arr = [float(x) for x in val][:6]
    while len(arr) < 6:
        arr.append(0.0)
    return arr


# Mapeo (BrowseName, NamespaceURI | None) -> (atributo en PlantState, conversor)
# NamespaceURI == None indica el namespace propio del proyecto (http://upv.es/paletizacion).
NodeSpec = Tuple[str, Optional[str]]
NodeTarget = Tuple[str, Callable[[Any], Any]]

PLC_NODE_MAP: Dict[NodeSpec, NodeTarget] = {
    ("CurrentState", PACKML_NS): ("current_state", _text),
    ("ProdProcessedCount", PACKML_NS): ("prod_processed_count", int),
    ("StopReason", PACKML_NS): ("stop_reason", _text),
    ("DeviceHealth", DI_NS): ("plc_device_health", _device_health),
    ("PaleDisponible", None): ("pale_disponible", bool),
    ("TipoCajaLote", None): ("tipo_caja_lote", _text),
}

CINTA_NODE_MAP: Dict[NodeSpec, NodeTarget] = {
    ("VelocidadActual", None): ("velocidad_actual", float),
    ("EstadoMarcha", None): ("estado_marcha", bool),
    ("NivelAcumulacion", None): ("nivel_acumulacion", float),
    ("DeviceHealth", DI_NS): ("cinta_device_health", _device_health),
}

ROBOT_NODE_MAP: Dict[NodeSpec, NodeTarget] = {
    ("EstadoRobot", None): ("estado_robot", _text),
    ("CajasPaletizadas", None): ("cajas_paletizadas", int),
    ("CajasEnPaleActual", None): ("cajas_en_pale_actual", int),
    ("CapaActual", None): ("capa_actual", int),
    ("ProgresoPale", None): ("progreso_pale", float),
    ("TiempoCicloCaja", None): ("tiempo_ciclo_caja", float),
    ("ActualPosition", ROBOTICS_NS): ("actual_position", _float_list6),
    ("MotionDeviceCategory", ROBOTICS_NS): ("motion_device_category", _text),
    ("InControl", ROBOTICS_NS): ("in_control", bool),
    ("DeviceHealth", DI_NS): ("robot_device_health", _device_health),
    ("PatronActivo", None): ("patron_activo", _text),
}


class _SubscriptionHandler:
    """Callback de suscripción DataChange y eventos Alarms & Conditions (Part 9)."""

    def __init__(
        self,
        source_name: str,
        state: PlantState,
        node_attr_map: Dict[str, NodeTarget],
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

    def event_notification(self, event) -> None:
        try:
            src = _text(getattr(event, "SourceName", self.source_name)) or self.source_name
            cond = _text(getattr(event, "ConditionName", "Alarm")) or "Alarm"
            msg = _text(getattr(event, "Message", ""))
            sev = int(getattr(event, "Severity", 100) or 100)
            active_text = _text(getattr(event, "ActiveState", ""))
            acked_text = _text(getattr(event, "AckedState", ""))
            retain = getattr(event, "Retain", None)

            is_active = (
                active_text.lower() == "active"
                if active_text
                else bool(retain) if retain is not None else sev >= 500
            )

            key = (src, cond)
            if is_active:
                self.state.source_alarms[key] = {
                    "source_name": src,
                    "condition_name": cond,
                    "message": msg,
                    "severity": sev,
                    "active": True,
                    "acked": acked_text.lower() == "acknowledged",
                    "retain": bool(retain) if retain is not None else True,
                }
            else:
                self.state.source_alarms.pop(key, None)

            logger.info(
                "[%s][A&C] Source=%s | Cond=%s | Active=%s | Sev=%d | %s",
                self.source_name,
                src,
                cond,
                is_active,
                sev,
                msg,
            )
        except Exception as exc:
            logger.debug("[%s] Error procesando evento A&C: %s", self.source_name, exc)


class ManagedSourceClient:
    """Cliente OPC UA persistente para un servidor fuente con reconexión automática."""

    def __init__(
        self,
        name: str,
        cfg: Dict[str, Any],
        pki_cfg: Dict[str, str],
        namespace_uri: str,
        state: PlantState,
        node_map: Dict[NodeSpec, NodeTarget],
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

    async def _resolve_ns_indices(self, client: Client) -> Dict[Optional[str], int]:
        indices: Dict[Optional[str], int] = {None: await client.get_namespace_index(self.namespace_uri)}
        for _, ns_uri in self.node_map:
            if ns_uri is not None and ns_uri not in indices:
                try:
                    indices[ns_uri] = await client.get_namespace_index(ns_uri)
                except Exception as exc:
                    logger.debug("[%s] Namespace %s no disponible: %s", self.name, ns_uri, exc)
        return indices

    async def run(self) -> None:
        """Bucle principal de conexión, suscripción DataChange + eventos A&C y reconexión."""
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
                ns_indices = await self._resolve_ns_indices(client)
                self.ns_idx = ns_indices[None]
                obj_name = self.cfg["object_name"]
                self.obj_node = await client.nodes.objects.get_child([f"{self.ns_idx}:{obj_name}"])

                # Resolver nodos hijos (proyecto + Companion Specs) y hacer lectura inicial
                nodes_to_subscribe = []
                node_attr_map: Dict[str, NodeTarget] = {}
                for (browse_name, ns_uri), (attr, caster) in self.node_map.items():
                    target_ns = ns_indices.get(ns_uri)
                    if target_ns is None:
                        continue
                    try:
                        child = await self.obj_node.get_child([f"{target_ns}:{browse_name}"])
                        val = await child.read_value()
                        if val is not None:
                            setattr(self.state, attr, caster(val))
                        nodes_to_subscribe.append(child)
                        node_attr_map[child.nodeid.to_string()] = (attr, caster)
                    except Exception as exc:
                        logger.debug("[%s] Nodo opcional %s no disponible: %s", self.name, browse_name, exc)

                handler = _SubscriptionHandler(self.name, self.state, node_attr_map)
                sub = await client.create_subscription(self.sub_period_ms, handler)
                if nodes_to_subscribe:
                    await sub.subscribe_data_change(nodes_to_subscribe)

                # Suscripción a eventos Alarms & Conditions (OffNormalAlarmType)
                ac_subscribed = False
                try:
                    alarm_type = client.get_node(ua.ObjectIds.OffNormalAlarmType)
                    await sub.subscribe_events(self.obj_node, alarm_type)
                    ac_subscribed = True
                except Exception as exc:
                    logger.debug(
                        "[%s] No se pudo suscribir a OffNormalAlarmType (%s); intentando BaseEventType",
                        self.name,
                        exc,
                    )
                    try:
                        await sub.subscribe_events(self.obj_node)
                        ac_subscribed = True
                    except Exception as exc2:
                        logger.debug("[%s] Sin suscripción de eventos: %s", self.name, exc2)

                self._set_connected(True)
                logged_offline = False
                logger.info(
                    "[%s] Conectado a %s (%d variables DataChange, eventos A&C=%s)",
                    self.name,
                    self.cfg["url"],
                    len(nodes_to_subscribe),
                    "OK" if ac_subscribed else "OFF",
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
                # Limpiar alarmas activas de este origen si se desconecta
                obj_name = self.cfg.get("object_name", "")
                for k in [key for key in self.state.source_alarms if key[0] in (self.name, obj_name)]:
                    self.state.source_alarms.pop(k, None)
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
