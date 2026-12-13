"""T2.9 / T3.0b: Servidor OPC UA de supervisión (4850) con Companion Specs, A&C e Histórico nativo."""

from __future__ import annotations

import logging
import os
import sys
from typing import Any, Dict, List

from asyncua import Server, ua, uamethod

# Permitir importar CustomUserManager, OperadorSoloLecturaRuleset y alarms_history desde servers/
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SERVERS_DIR = os.path.join(_REPO_ROOT, "servers")
if _SERVERS_DIR not in sys.path:
    sys.path.insert(0, _SERVERS_DIR)

from alarms_history import (  # noqa: E402
    activar_historico,
    configurar_storage_historico,
    crear_emisor_alarma_ac,
    emitir_alarma_ac,
)
from server_seguro import CustomUserManager, OperadorSoloLecturaRuleset  # noqa: E402

from analytics_control import AlertTransition  # noqa: E402
from opcua_clients import SourceClientManager  # noqa: E402
from plant_state import (  # noqa: E402
    PlantState,
    v_bool,
    v_double,
    v_double_array,
    v_localized_text,
    v_str,
    v_uint16,
    v_uint32,
)

logger = logging.getLogger("middleware.server")

COMPANION_SPECS = [
    "models/companion_specs/Opc.Ua.Di.NodeSet2.xml",
    "models/companion_specs/Opc.Ua.IA.NodeSet2.xml",
    "models/companion_specs/Opc.Ua.Machinery.NodeSet2.xml",
    "models/companion_specs/Opc.Ua.Robotics.NodeSet2.xml",
    "models/companion_specs/Opc.Ua.PackML.NodeSet2.xml",
]
MODEL_XML = "models/ProyectoOPCUA/proyectoopcua.xml"


class SupervisionServer:
    """Servidor OPC UA consolidado en opc.tcp://localhost:4850/middleware/supervision."""

    def __init__(
        self,
        config: Dict[str, Any],
        state: PlantState,
        clients: SourceClientManager,
    ) -> None:
        self.config = config
        self.state = state
        self.clients = clients

        self.server: Server = Server(user_manager=CustomUserManager())
        self.idx: int = 1
        self.nodes: Dict[str, Any] = {}
        self.sup_node = None
        self.evgen = None

    async def init(self) -> None:
        srv_cfg = self.config["middleware_server"]
        pki_cfg = self.config["pki"]

        await self.server.init()

        # Almacenamiento de Histórico nativo OPC UA (datos + eventos OffNormalAlarmType)
        configurar_storage_historico(self.server)

        self.server.set_endpoint(srv_cfg["endpoint"])
        await self.server.set_application_uri(srv_cfg.get("application_uri", "urn:upv:opcua:server"))

        policies = []
        if srv_cfg.get("require_security", True):
            await self.server.load_certificate(pki_cfg["server_cert"])
            await self.server.load_private_key(pki_cfg["server_key"])
            policies.append(ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt)
        if srv_cfg.get("allow_no_security_fallback", False) or not policies:
            policies.append(ua.SecurityPolicyType.NoSecurity)

        self.server.set_security_policy(
            policies,
            permission_ruleset=OperadorSoloLecturaRuleset(),
        )
        self.server.set_identity_tokens([ua.UserNameIdentityToken])

        # Importar Companion Specs + modelo común del proyecto
        for spec in COMPANION_SPECS:
            await self.server.import_xml(spec, strict_mode=False)
        await self.server.import_xml(MODEL_XML, strict_mode=False)

        self.idx = await self.server.get_namespace_index(self.config["namespace_uri"])
        idx_di = await self.server.get_namespace_index("http://opcfoundation.org/UA/DI/")
        idx_mach = await self.server.get_namespace_index("http://opcfoundation.org/UA/Machinery/")
        idx_packml = await self.server.get_namespace_index("http://opcfoundation.org/UA/PackML/")
        idx_robotics = await self.server.get_namespace_index("http://opcfoundation.org/UA/Robotics/")

        # --- Supervision1 (SupervisionType + DI) ---
        sup = await self.server.nodes.objects.get_child([f"{self.idx}:Supervision1"])
        self.sup_node = sup
        self.nodes["sup_estado_global"] = await sup.get_child([f"{self.idx}:EstadoGlobalProduccion"])
        self.nodes["sup_cajas_hora"] = await sup.get_child([f"{self.idx}:RendimientoCajasHora"])
        self.nodes["sup_pales_hora"] = await sup.get_child([f"{self.idx}:RendimientoPalesHora"])
        self.nodes["sup_eficiencia"] = await sup.get_child([f"{self.idx}:EficienciaLinea"])

        # Nodos adicionales de supervisión para alertas, hora simulada y estado de conexiones
        self.nodes["sup_alerta_activa"] = await sup.add_variable(self.idx, "AlertaActiva", False)
        self.nodes["sup_nivel_alerta"] = await sup.add_variable(self.idx, "NivelAlerta", "NONE")
        self.nodes["sup_causa_alerta"] = await sup.add_variable(self.idx, "CausaAlerta", "Sin alertas")
        self.nodes["sup_hora_simulada"] = await sup.add_variable(self.idx, "HoraSimulada", "")
        self.nodes["sup_ultima_accion"] = await sup.add_variable(self.idx, "UltimaAccionControl", "Ninguna")
        self.nodes["sup_conn_plc"] = await sup.add_variable(self.idx, "ConexionPLC", False)
        self.nodes["sup_conn_cinta"] = await sup.add_variable(self.idx, "ConexionCinta", False)
        self.nodes["sup_conn_robot"] = await sup.add_variable(self.idx, "ConexionRobot", False)

        # Metadatos DI en Supervision1
        await sup.add_property(idx_di, "Manufacturer", ua.LocalizedText("UPV - Entornos Operativos"))
        await sup.add_property(idx_di, "Model", ua.LocalizedText("Middleware-Supervision-OPCUA"))
        await sup.add_property(idx_di, "SerialNumber", "UPV-MW-4850")
        self.nodes["sup_device_health"] = await sup.add_variable(idx_di, "DeviceHealth", "NORMAL")

        # --- Espejo consolidado de Linea1 (PackML + DI + Machinery + proyecto) ---
        linea = await self.server.nodes.objects.get_child([f"{self.idx}:Linea1"])
        self.nodes["plc_pale_disponible"] = await linea.get_child([f"{self.idx}:PaleDisponible"])
        self.nodes["plc_tipo_caja_lote"] = await linea.get_child([f"{self.idx}:TipoCajaLote"])

        ident = await linea.add_object(idx_di, "Identification")
        await ident.add_property(idx_di, "Manufacturer", ua.LocalizedText("UPV - Entornos Operativos"))
        await ident.add_property(idx_di, "Model", ua.LocalizedText("PLC-Linea-Paletizacion"))
        await ident.add_property(idx_di, "SerialNumber", "UPV-PLC-001")
        await ident.add_property(idx_mach, "Location", "Celda Paletizacion - Linea 1")

        self.nodes["plc_device_health"] = await linea.add_variable(idx_di, "DeviceHealth", "NORMAL")
        await linea.add_property(idx_packml, "PackMLVersion", "1.01")
        await linea.add_variable(idx_packml, "UnitModeCurrent", ua.LocalizedText("Production"))
        self.nodes["plc_current_state"] = await linea.add_variable(
            idx_packml, "CurrentState", ua.LocalizedText("Stopped")
        )
        self.nodes["plc_prod_processed_count"] = await linea.add_variable(
            idx_packml, "ProdProcessedCount", v_uint32(0)
        )
        self.nodes["plc_stop_reason"] = await linea.add_variable(idx_packml, "StopReason", "")

        # --- Espejo consolidado de Cinta1 (DI + proyecto) ---
        cinta = await self.server.nodes.objects.get_child([f"{self.idx}:Cinta1"])
        self.nodes["cinta_velocidad"] = await cinta.get_child([f"{self.idx}:VelocidadActual"])
        self.nodes["cinta_marcha"] = await cinta.get_child([f"{self.idx}:EstadoMarcha"])
        self.nodes["cinta_acumulacion"] = await cinta.get_child([f"{self.idx}:NivelAcumulacion"])
        self.nodes["cinta_device_health"] = await cinta.add_variable(idx_di, "DeviceHealth", "NORMAL")

        # --- Espejo consolidado de Robot1 (Robotics + DI + proyecto) ---
        robot = await self.server.nodes.objects.get_child([f"{self.idx}:Robot1"])
        self.nodes["robot_estado"] = await robot.get_child([f"{self.idx}:EstadoRobot"])
        self.nodes["robot_cajas_tot"] = await robot.get_child([f"{self.idx}:CajasPaletizadas"])
        self.nodes["robot_cajas_pale"] = await robot.get_child([f"{self.idx}:CajasEnPaleActual"])
        self.nodes["robot_capa"] = await robot.get_child([f"{self.idx}:CapaActual"])
        self.nodes["robot_progreso"] = await robot.get_child([f"{self.idx}:ProgresoPale"])
        self.nodes["robot_ciclo"] = await robot.get_child([f"{self.idx}:TiempoCicloCaja"])
        self.nodes["robot_patron"] = await robot.get_child([f"{self.idx}:PatronActivo"])
        self.nodes["robot_actual_position"] = await robot.add_variable(
            idx_robotics, "ActualPosition", v_double_array([0.0] * 6, 6)
        )
        self.nodes["robot_motion_category"] = await robot.add_variable(
            idx_robotics, "MotionDeviceCategory", "Articulated"
        )
        self.nodes["robot_in_control"] = await robot.add_variable(idx_robotics, "InControl", True)
        self.nodes["robot_device_health"] = await robot.add_variable(idx_di, "DeviceHealth", "NORMAL")

        # --- Puente de métodos OPC UA desde el servidor 4850 hacia los servidores fuente ---
        await self._link_proxy_methods(linea, cinta, robot)

        # --- Emisor estándar Alarms & Conditions (Part 9: OffNormalAlarmType) ---
        self.evgen = await crear_emisor_alarma_ac(self.server, sup)

        # Escritura inicial de todos los nodos
        await self.publish_state()
        logger.info("Servidor OPC UA de supervisión inicializado en %s", srv_cfg["endpoint"])

    async def enable_history(self) -> None:
        """Activa el Histórico nativo OPC UA de datos y eventos A&C (llamar dentro de async with)."""
        if self.sup_node is None:
            return
        max_samples = int(self.config.get("history", {}).get("memory_max_samples", 1000))
        historized_nodes: List[Any] = [
            self.nodes["sup_estado_global"],
            self.nodes["sup_cajas_hora"],
            self.nodes["sup_pales_hora"],
            self.nodes["sup_eficiencia"],
            self.nodes["cinta_velocidad"],
            self.nodes["cinta_acumulacion"],
            self.nodes["plc_prod_processed_count"],
            self.nodes["robot_cajas_tot"],
        ]
        await activar_historico(self.server, self.sup_node, historized_nodes, count=max_samples)
        logger.info(
            "Histórico nativo OPC UA activado en 4850 (%d variables + eventos OffNormalAlarmType)",
            len(historized_nodes),
        )

    async def _link_proxy_methods(self, linea, cinta, robot) -> None:
        metodo_parar = await linea.get_child([f"{self.idx}:PararLinea"])
        metodo_vel = await cinta.get_child([f"{self.idx}:AjustarVelocidad"])
        metodo_prog = await robot.get_child([f"{self.idx}:CambiarProgramaRobot"])

        @uamethod
        async def proxy_parar_linea(parent, motivo, parada_emergencia):
            ok, msg = await self.clients.parar_linea(str(motivo), bool(parada_emergencia))
            return [v_bool(ok), v_str(msg)]

        @uamethod
        async def proxy_ajustar_velocidad(parent, nueva_velocidad):
            vel = float(nueva_velocidad)
            ok, msg = await self.clients.ajustar_velocidad(vel)
            aplicada = vel if ok else self.state.velocidad_actual
            return [v_bool(ok), v_double(aplicada), v_str(msg)]

        @uamethod
        async def proxy_cambiar_programa(parent, nombre_patron):
            anterior = self.state.patron_activo
            ok, msg = await self.clients.cambiar_programa_robot(str(nombre_patron))
            return [v_bool(ok), v_str(anterior), v_str(msg)]

        self.server.link_method(metodo_parar, proxy_parar_linea)
        self.server.link_method(metodo_vel, proxy_ajustar_velocidad)
        self.server.link_method(metodo_prog, proxy_cambiar_programa)

    async def publish_state(self) -> None:
        """Actualiza todos los nodos del servidor 4850 a partir de PlantState."""
        st = self.state
        n = self.nodes

        # Salud DI consolidada de Supervision1
        if st.estado_global in ("STOPPED", "BOTTLENECK"):
            sup_health = "FAILURE"
        elif st.estado_global == "DEGRADED":
            sup_health = "CHECK_FUNCTION"
        else:
            sup_health = "NORMAL"

        # Supervision1
        await n["sup_estado_global"].write_value(v_str(st.estado_global))
        await n["sup_cajas_hora"].write_value(v_double(st.rendimiento_cajas_hora))
        await n["sup_pales_hora"].write_value(v_double(st.rendimiento_pales_hora))
        await n["sup_eficiencia"].write_value(v_double(st.eficiencia_linea))
        await n["sup_alerta_activa"].write_value(v_bool(st.alerta_activa))
        await n["sup_nivel_alerta"].write_value(v_str(st.nivel_alerta))
        await n["sup_causa_alerta"].write_value(v_str(st.causa_alerta))
        await n["sup_hora_simulada"].write_value(v_str(st.hora_simulada))
        await n["sup_ultima_accion"].write_value(v_str(st.ultima_accion_control))
        await n["sup_conn_plc"].write_value(v_bool(st.plc_connected))
        await n["sup_conn_cinta"].write_value(v_bool(st.cinta_connected))
        await n["sup_conn_robot"].write_value(v_bool(st.robot_connected))
        await n["sup_device_health"].write_value(v_str(sup_health))

        # Linea1 (PackML + DI + proyecto)
        await n["plc_current_state"].write_value(v_localized_text(st.current_state))
        await n["plc_prod_processed_count"].write_value(v_uint32(st.prod_processed_count))
        await n["plc_stop_reason"].write_value(v_str(st.stop_reason))
        await n["plc_pale_disponible"].write_value(v_bool(st.pale_disponible))
        await n["plc_tipo_caja_lote"].write_value(v_str(st.tipo_caja_lote))
        await n["plc_device_health"].write_value(v_str(st.plc_device_health))

        # Cinta1 (DI + proyecto)
        await n["cinta_velocidad"].write_value(v_double(st.velocidad_actual))
        await n["cinta_marcha"].write_value(v_bool(st.estado_marcha))
        await n["cinta_acumulacion"].write_value(v_double(st.nivel_acumulacion))
        await n["cinta_device_health"].write_value(v_str(st.cinta_device_health))

        # Robot1 (Robotics + DI + proyecto)
        await n["robot_estado"].write_value(v_str(st.estado_robot))
        await n["robot_cajas_tot"].write_value(v_uint32(st.cajas_paletizadas))
        await n["robot_cajas_pale"].write_value(v_uint16(st.cajas_en_pale_actual))
        await n["robot_capa"].write_value(v_uint16(st.capa_actual))
        await n["robot_progreso"].write_value(v_double(st.progreso_pale))
        await n["robot_ciclo"].write_value(v_double(st.tiempo_ciclo_caja))
        await n["robot_actual_position"].write_value(v_double_array(st.actual_position, 6))
        await n["robot_motion_category"].write_value(v_str(st.motion_device_category))
        await n["robot_in_control"].write_value(v_bool(st.in_control))
        await n["robot_device_health"].write_value(v_str(st.robot_device_health))
        await n["robot_patron"].write_value(v_str(st.patron_activo))

    async def emit_alarm(self, transition: AlertTransition) -> None:
        """Emite un evento estándar OPC UA Alarms & Conditions (OffNormalAlarmType)."""
        if self.evgen is None:
            return
        await emitir_alarma_ac(
            self.evgen,
            source_name=transition.source_name,
            condition_name=transition.condition_name,
            message=transition.message,
            severity=transition.severity,
            active=transition.active,
            acked=not transition.active,
        )
        logger.info(
            "[ALARMA A&C] Active=%s | Severity=%d | Source=%s | Cond=%s | %s",
            transition.active,
            transition.severity,
            transition.source_name,
            transition.condition_name,
            transition.message,
        )
